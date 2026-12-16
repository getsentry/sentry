from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, TypedDict
from urllib.parse import urlencode

import boto3
import meteorjson as orjson
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.client import Config
from botocore.credentials import Credentials
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from django.conf import settings
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from requests.exceptions import RequestException

from sentry import options
from sentry.http import safe_urlopen
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# Regions hosting the managed AWS MCP server, not the regions it can query.
AWS_MCP_REGIONS = (
    "us-east-1",
    "us-west-2",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-northeast-1",
    "eu-central-1",
    "eu-west-1",
    "eu-west-2",
)
AWS_ROLE_ARN_RE = re.compile(
    r"arn:aws:iam::[0-9]{12}:role/(?:[A-Za-z0-9_+=,.@-]+/)*[A-Za-z0-9_+=,.@-]{1,64}"
)
# Sentry's workload role may assume only roles under this IAM path (see the role policy
# in getsentry/ops). Other roles that trust Sentry's AWS account, such as the AWS Lambda
# integration's SentryRole, are outside it and so are unreachable for Seer.
AWS_CUSTOMER_ROLE_PATH = "/sentry-seer/"
AWS_ROLE_ARN_MESSAGE = (
    f"Enter the ARN of an AWS IAM role created under the {AWS_CUSTOMER_ROLE_PATH} path."
)
AWS_ACCOUNT_ID_RE = re.compile(r"[0-9]{12}")
AWS_ACCOUNT_ID_MESSAGE = "Enter your 12-digit AWS account ID."
AWS_ROLE_ACCESS_MESSAGE = (
    "Could not assume the AWS role. Check the role ARN and trust policy, then try again."
)
AWS_EXTERNAL_ID_MESSAGE = (
    "The AWS role must require the Sentry external ID in its trust policy. "
    "Update the trust policy and try again."
)
AWS_MCP_TOKEN_MESSAGE = (
    "The AWS role must allow signin:CreateOAuth2Token for the AWS MCP server. "
    "Update the role policy and try again."
)
AWS_VERIFICATION_MESSAGE = "Could not verify the AWS connection. Try again."
AWS_NOT_CONFIGURED_MESSAGE = "AWS for Seer is not configured. Contact support to enable it."

# Verification statuses stored in the org integration config.
AWS_STATUS_UNVERIFIED = "unverified"
AWS_STATUS_CONNECTED = "connected"
AWS_STATUS_ERROR = "error"

SEER_TELEMETRY_ACTIONS = [
    "cloudwatch:DescribeAlarms",
    "cloudwatch:GetMetricData",
    "cloudwatch:GetMetricStatistics",
    "cloudwatch:ListMetrics",
    "logs:DescribeLogGroups",
    "logs:DescribeLogStreams",
    "logs:FilterLogEvents",
    "logs:GetLogEvents",
    "logs:GetQueryResults",
    "logs:StartQuery",
    "logs:StopQuery",
    "xray:BatchGetTraces",
    "xray:GetServiceGraph",
    "xray:GetTraceSummaries",
    "ec2:DescribeInstances",
    "ec2:DescribeInstanceStatus",
    "ecs:DescribeClusters",
    "ecs:DescribeServices",
    "ecs:DescribeTasks",
    "ecs:ListClusters",
    "ecs:ListServices",
    "ecs:ListTasks",
]
# The AWS MCP server accepts a bearer token that AWS Sign-In issues to a session
# holding this permission. Seer authenticates with that token, never the session.
AWS_MCP_TOKEN_RESOURCE = "aws-mcp.amazonaws.com"
SEER_MCP_TOKEN_ACTION = "signin:CreateOAuth2Token"
SEER_MCP_TOKEN_STATEMENT = {
    "Effect": "Allow",
    "Action": SEER_MCP_TOKEN_ACTION,
    "Resource": f"arn:aws:signin:*:*:service-principal/{AWS_MCP_TOKEN_RESOURCE}",
}
# Supplied on every customer-role assumption, so the customer's role policy cannot
# widen a session beyond the template's actions. The explicit denial also forbids role
# chaining. It does not limit a resource policy that names the session ARN; only the
# customer can write one, and only on their own resources.
SEER_SESSION_POLICY = orjson.dumps(
    {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": SEER_TELEMETRY_ACTIONS, "Resource": "*"},
            SEER_MCP_TOKEN_STATEMENT,
            {
                "Effect": "Deny",
                "NotAction": [*SEER_TELEMETRY_ACTIONS, SEER_MCP_TOKEN_ACTION],
                "Resource": "*",
            },
        ],
    }
).decode()
SEER_SESSION_SECONDS = 900
# The audience of the Google ID token that proves a cell's identity to AWS. It must match
# the `oaud` condition on the cell roles' trust policy in getsentry/ops.
AWS_WORKLOAD_TOKEN_AUDIENCE = "sts.amazonaws.com"
# The workload session only has to outlast one operation; 900 is STS's minimum.
AWS_WORKLOAD_SESSION_SECONDS = 900


def _parse_iam_role_arn(value: Any) -> str:
    if not isinstance(value, str) or len(value.strip()) > 2048:
        raise IntegrationConfigurationError(AWS_ROLE_ARN_MESSAGE)
    value = value.strip()
    if not AWS_ROLE_ARN_RE.fullmatch(value):
        raise IntegrationConfigurationError(AWS_ROLE_ARN_MESSAGE)
    return value


def parse_role_arn(value: Any) -> str:
    """Validate a customer role ARN, which must sit under `AWS_CUSTOMER_ROLE_PATH`."""
    value = _parse_iam_role_arn(value)
    if not value.split(":role", 1)[1].startswith(AWS_CUSTOMER_ROLE_PATH):
        raise IntegrationConfigurationError(AWS_ROLE_ARN_MESSAGE)
    return value


def get_sentry_principal_arn() -> str:
    # The `aws-seer.principal-arn` option is the fallback until every cell sets the
    # setting; then the option is removed.
    principal_arn = settings.AWS_SEER_PRINCIPAL_ARN or options.get("aws-seer.principal-arn")
    if not principal_arn:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    return _parse_iam_role_arn(principal_arn)


def get_external_id(organization_id: int) -> str:
    # AWS requires an external ID that is unique per customer and chosen by Sentry, not
    # a secret. Organization IDs are allocated in control, so they are unique across
    # cells, and deriving the ID keeps it stable without storing it.
    return f"sentry-org-{organization_id}"


def get_role_arn(account_id: str, organization_id: int) -> str:
    """The ARN of the role the CloudFormation template creates in `account_id`.

    The template names the role after the organization's external ID, so Sentry can
    derive its ARN from the account ID alone. Naming it per organization, not with one
    fixed name, lets several Sentry organizations connect the same AWS account.
    """
    if not AWS_ACCOUNT_ID_RE.fullmatch(account_id):
        raise IntegrationConfigurationError(AWS_ACCOUNT_ID_MESSAGE)
    return parse_role_arn(
        f"arn:aws:iam::{account_id}:role{AWS_CUSTOMER_ROLE_PATH}{get_external_id(organization_id)}"
    )


def get_mcp_url(region: str) -> str:
    if region not in AWS_MCP_REGIONS:
        raise IntegrationConfigurationError("Select a supported AWS MCP region.")
    return f"https://aws-mcp.{region}.api.aws/mcp"


# One static template for every organization and cell, published at an immutable,
# versioned S3 key (settings.SENTRY_AWS_SEER_CLOUDFORMATION_URL) and launched with a
# CloudFormation Quick Create link. Bump the version, publish a new key, and point the
# setting at it whenever the template changes; never overwrite a published version.
AWS_SEER_TEMPLATE_VERSION = 1
# Stack names are unique per AWS account and region, so each organization's stack is
# named after its external ID, like its role: several organizations can share an account.
AWS_SEER_STACK_NAME = "Sentry-Seer"
# The template trusts only Sentry's own cell workload roles (getsentry/ops,
# role_seer_aws_mcp.tf). A link that names any other principal fails the parameter
# constraint before CloudFormation creates anything.
AWS_SEER_PRINCIPAL_PATTERN = r"arn:aws:iam::943013980633:role/seer-aws-mcp-[a-z0-9-]{1,32}"
AWS_SEER_EXTERNAL_ID_PATTERN = r"sentry-org-[0-9]{1,20}"


def build_cloudformation_template(
    principal_arn: str | None = None, external_id: str | None = None
) -> dict[str, Any]:
    """The template that creates the customer's AWS for Seer role, without access keys.

    With no arguments, the published template, which the Quick Create link opens with
    Sentry's values passed as parameters. With an organization's values, the same
    template with those values as the parameters' defaults and no principal constraint,
    for setup to offer as a download that deploys without typing anything.
    """
    if (principal_arn is None) != (external_id is None):
        raise ValueError("Pass both the principal ARN and the external ID, or neither.")
    sentry_principal: dict[str, str] = {
        "Type": "String",
        "Description": "The Sentry role that may assume this role. Copy it from Sentry.",
        "AllowedPattern": AWS_SEER_PRINCIPAL_PATTERN,
        "ConstraintDescription": "Must be a Sentry workload role shown in Sentry's setup.",
    }
    external_id_parameter: dict[str, str] = {
        "Type": "String",
        "Description": "Your Sentry organization's external ID. Copy it from Sentry.",
        "AllowedPattern": AWS_SEER_EXTERNAL_ID_PATTERN,
        "ConstraintDescription": "Must look like sentry-org-123.",
    }
    if principal_arn is not None and external_id is not None:
        # Sentry generates the download with its own principal, so the principal constraint
        # only guards the published template against a link naming another principal.
        # Dropping it lets the download deploy wherever the principal is not a Sentry cell
        # role, such as development.
        del sentry_principal["AllowedPattern"], sentry_principal["ConstraintDescription"]
        sentry_principal["Default"] = principal_arn
        external_id_parameter["Default"] = external_id
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": (
            f"Read infrastructure telemetry for Sentry Seer investigations "
            f"(template v{AWS_SEER_TEMPLATE_VERSION}). Do not change the parameters."
        ),
        "Metadata": {
            "AWS::CloudFormation::Interface": {
                "ParameterLabels": {
                    "SentryPrincipalArn": {"default": "Sentry workload role (set by Sentry)"},
                    "ExternalId": {"default": "External ID (set by Sentry)"},
                }
            }
        },
        "Parameters": {
            "SentryPrincipalArn": sentry_principal,
            "ExternalId": external_id_parameter,
        },
        "Resources": {
            "SeerRole": {
                "Type": "AWS::IAM::Role",
                "Properties": {
                    # Named after the external ID so Sentry can derive the ARN from the
                    # account ID (`get_role_arn`). A custom name needs CAPABILITY_NAMED_IAM.
                    "RoleName": {"Ref": "ExternalId"},
                    "Path": AWS_CUSTOMER_ROLE_PATH,
                    "MaxSessionDuration": 3600,
                    "AssumeRolePolicyDocument": {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Principal": {"AWS": {"Ref": "SentryPrincipalArn"}},
                                "Action": "sts:AssumeRole",
                                "Condition": {
                                    "StringEquals": {"sts:ExternalId": {"Ref": "ExternalId"}}
                                },
                            }
                        ],
                    },
                    "Policies": [
                        {
                            "PolicyName": "SeerTelemetry",
                            "PolicyDocument": {
                                "Version": "2012-10-17",
                                "Statement": [
                                    {
                                        "Effect": "Allow",
                                        "Action": SEER_TELEMETRY_ACTIONS,
                                        "Resource": "*",
                                    },
                                    SEER_MCP_TOKEN_STATEMENT,
                                ],
                            },
                        }
                    ],
                },
            }
        },
        "Outputs": {
            "RoleArn": {"Value": {"Fn::GetAtt": ["SeerRole", "Arn"]}},
            "TemplateVersion": {"Value": str(AWS_SEER_TEMPLATE_VERSION)},
        },
    }


def build_quick_create_url(principal_arn: str, external_id: str, region: str) -> str | None:
    """A console link that opens the published template with Sentry's values prefilled.

    None when no published template is configured, when the region is not a supported
    AWS MCP region, or when the cell's principal is not one the published template
    accepts (for example in development); setup then offers only the template download.
    """
    template_url = settings.SENTRY_AWS_SEER_CLOUDFORMATION_URL
    if not template_url:
        # Expected where the template is not published, such as development.
        logger.info("aws.quick_create.template_url_unset")
        return None
    if not re.fullmatch(AWS_SEER_PRINCIPAL_PATTERN, principal_arn):
        # The published template would reject this principal: the cell's
        # `aws-seer.principal-arn` and AWS_SEER_PRINCIPAL_PATTERN disagree.
        logger.warning(
            "aws.quick_create.principal_not_accepted",
            extra={"principal_arn": principal_arn, "pattern": AWS_SEER_PRINCIPAL_PATTERN},
        )
        return None
    if not re.fullmatch(AWS_SEER_EXTERNAL_ID_PATTERN, external_id):
        logger.warning(
            "aws.quick_create.external_id_not_accepted",
            extra={"external_id": external_id, "pattern": AWS_SEER_EXTERNAL_ID_PATTERN},
        )
        return None
    if region not in AWS_MCP_REGIONS:
        logger.warning(
            "aws.quick_create.unsupported_region",
            extra={"region": region, "supported_regions": AWS_MCP_REGIONS},
        )
        return None
    query = urlencode(
        {
            "templateURL": template_url,
            "stackName": f"{AWS_SEER_STACK_NAME}-{external_id}",
            "param_SentryPrincipalArn": principal_arn,
            "param_ExternalId": external_id,
        }
    )
    return (
        f"https://{region}.console.aws.amazon.com/cloudformation/home?region={region}"
        f"#/stacks/create/review?{query}"
    )


class AwsRoleAccessError(IntegrationError):
    """AWS refused to let Sentry's workload role assume the customer's role."""


class AwsMcpTokenAccessError(IntegrationError):
    """AWS refused to issue the customer role's session an AWS MCP token."""


def _new_sts_client(region: str, **credentials: str) -> Any:
    return boto3.client(
        "sts",
        region_name=region,
        endpoint_url=f"https://sts.{region}.amazonaws.com",
        config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 0}),
        **credentials,
    )


# STS credentials are reusable until they expire, so each process keeps them per
# (region, principal) instead of exchanging a Google ID token on every operation.
AWS_WORKLOAD_CREDENTIALS_REFRESH_MARGIN_SECONDS = 120
_WORKLOAD_REJECTED_CODES = frozenset({"ExpiredToken", "InvalidClientTokenId"})
_workload_credentials_cache: dict[tuple[str, str], tuple[float, dict[str, str]]] = {}


def _workload_credentials(region: str, principal_arn: str) -> dict[str, str]:
    key = (region, principal_arn)
    cached = _workload_credentials_cache.get(key)
    if cached:
        cached_expires_at, cached_credentials = cached
        if cached_expires_at - time.time() > AWS_WORKLOAD_CREDENTIALS_REFRESH_MARGIN_SECONDS:
            metrics.incr("aws.workload_credentials", tags={"outcome": "hit"})
            return cached_credentials
    metrics.incr("aws.workload_credentials", tags={"outcome": "miss"})
    expires_at, credentials = _fetch_workload_credentials(region, principal_arn)
    _workload_credentials_cache[key] = (expires_at, credentials)
    return credentials


def _fetch_workload_credentials(region: str, principal_arn: str) -> tuple[float, dict[str, str]]:
    """Exchange this cell's Google ID token for its AWS workload role.

    Cells run on GKE, so the workload's identity is its Google service account. Unlike a
    Kubernetes service account token, a Google ID token is not a file the pod can mount,
    so the AWS SDK credential chain cannot find it; fetch it from the metadata server.
    Returns the expiry (epoch seconds) and keyword arguments for `_new_sts_client`.
    """
    try:
        token = google_id_token.fetch_id_token(GoogleAuthRequest(), AWS_WORKLOAD_TOKEN_AUDIENCE)
        client = _new_sts_client(region)
        try:
            credentials = client.assume_role_with_web_identity(
                RoleArn=principal_arn,
                RoleSessionName="SentryCellWorkload",
                WebIdentityToken=token,
                DurationSeconds=AWS_WORKLOAD_SESSION_SECONDS,
            )["Credentials"]
        finally:
            client.close()
    except (GoogleAuthError, BotoCoreError, ClientError):
        logger.exception("aws.workload_identity_unavailable")
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE) from None
    expiration: datetime = credentials["Expiration"]
    return expiration.timestamp(), {
        "aws_access_key_id": credentials["AccessKeyId"],
        "aws_secret_access_key": credentials["SecretAccessKey"],
        "aws_session_token": credentials["SessionToken"],
    }


@contextmanager
def _sts_client(region: str, principal_arn: str) -> Iterator[Any]:
    """An STS client that acts as the configured workload role, verified by its identity.

    The principal ARN is the role the cell's Google identity assumes. The identity
    check guards against a credential that resolves to anything else.
    """
    client = _new_sts_client(region, **_workload_credentials(region, principal_arn))
    try:
        try:
            caller_arn = client.get_caller_identity()["Arn"]
        except (NoCredentialsError, ClientError) as error:
            if isinstance(error, ClientError):
                _evict_rejected_workload_credentials(error, region, principal_arn)
            logger.exception("aws.workload_identity_unavailable")
            raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE) from None
        account_id = principal_arn.split(":")[4]
        role_name = principal_arn.rsplit("/", 1)[1]
        if not caller_arn.startswith(f"arn:aws:sts::{account_id}:assumed-role/{role_name}/"):
            logger.error("aws.workload_identity_mismatch")
            raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
        yield client
    except ClientError as error:
        _evict_rejected_workload_credentials(error, region, principal_arn)
        raise
    finally:
        client.close()


def _evict_rejected_workload_credentials(
    error: ClientError, region: str, principal_arn: str
) -> None:
    # Cached credentials AWS no longer accepts would otherwise fail every operation
    # until they expire. The identity check is usually the first call to see that.
    if error.response.get("Error", {}).get("Code") in _WORKLOAD_REJECTED_CODES:
        metrics.incr("aws.workload_credentials", tags={"outcome": "evicted"})
        _workload_credentials_cache.pop((region, principal_arn), None)


def _assume_role(client: Any, role_arn: str, external_id: str | None) -> dict[str, Any]:
    kwargs = {"ExternalId": external_id} if external_id is not None else {}
    return client.assume_role(
        RoleArn=role_arn,
        RoleSessionName="SentrySeerTelemetry",
        DurationSeconds=SEER_SESSION_SECONDS,
        Policy=SEER_SESSION_POLICY,
        **kwargs,
    )


def _is_access_denied(error: ClientError) -> bool:
    return error.response.get("Error", {}).get("Code") == "AccessDenied"


def _assume_customer_role(client: Any, role_arn: str, external_id: str) -> dict[str, Any]:
    try:
        return _assume_role(client, role_arn, external_id)["Credentials"]
    except ClientError as error:
        if _is_access_denied(error):
            raise AwsRoleAccessError(AWS_ROLE_ACCESS_MESSAGE) from None
        raise


def _requires_external_id(client: Any, role_arn: str, external_id: str) -> bool:
    """Whether the role refuses assumption without this organization's external ID."""
    # The wrong ID is shaped like another organization's, so a trust policy that accepts
    # any Sentry ID (`sentry-org-*`) does not pass.
    for wrong_external_id in (None, f"{external_id}0"):
        try:
            _assume_role(client, role_arn, wrong_external_id)
        except ClientError as error:
            # Only an explicit refusal proves the condition; throttling does not.
            if not _is_access_denied(error):
                raise
        else:
            return False
    return True


def _check_inputs(role_arn: str, region: str) -> tuple[str, str]:
    """Return this cell's workload principal and the validated customer role ARN."""
    principal_arn = get_sentry_principal_arn()
    role_arn = parse_role_arn(role_arn)
    get_mcp_url(region)
    if not settings.SEER_GHE_ENCRYPT_KEY:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    return principal_arn, role_arn


class AwsSeerToken(TypedDict):
    # The `Authorization` header for the AWS MCP server, readable only by Seer.
    encrypted_authorization: str
    expires: int


def _create_mcp_token(credentials: dict[str, Any], region: str) -> AwsSeerToken:
    """Exchange the customer-role session for a bearer token the AWS MCP server accepts.

    AWS Sign-In's `CreateOAuth2TokenWithIAM`, signed by hand: the pinned botocore
    predates the `signin` service model. The token is bound to the session, so it
    carries the session's lifetime (at most `SEER_SESSION_SECONDS`).
    """
    body = orjson.dumps({"grant_type": "client_credentials", "resource": AWS_MCP_TOKEN_RESOURCE})
    request = AWSRequest(
        method="POST",
        url=f"https://{region}.oauth.signin.aws/v1/token?x-amz-client-auth-method=iam",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    SigV4Auth(
        Credentials(
            credentials["AccessKeyId"], credentials["SecretAccessKey"], credentials["SessionToken"]
        ),
        "signin",
        region,
    ).add_auth(request)
    try:
        response = safe_urlopen(
            request.url, method="POST", data=body, headers=dict(request.headers), timeout=10
        )
    except RequestException:
        logger.exception("aws.mcp_token_request_error")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    if response.status_code != 200:
        error_type = response.headers.get("x-amzn-errortype", "")
        logger.error(
            "aws.mcp_token_failed",
            extra={"status_code": response.status_code, "error_type": error_type},
        )
        if response.status_code == 403 or error_type.startswith("AccessDenied"):
            raise AwsMcpTokenAccessError(AWS_MCP_TOKEN_MESSAGE)
        raise IntegrationError(AWS_VERIFICATION_MESSAGE)
    try:
        token = orjson.loads(response.content)
        access_token, expires_in = token["access_token"], token["expires_in"]
    except (orjson.JSONDecodeError, KeyError, TypeError):
        logger.error("aws.mcp_token_invalid_response")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    if not isinstance(access_token, str) or not access_token or not isinstance(expires_in, int):
        logger.error("aws.mcp_token_invalid_response")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE)
    encrypted_authorization = encrypt_access_token_for_seer(f"Bearer {access_token}")
    if encrypted_authorization is None:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    return {
        "encrypted_authorization": encrypted_authorization,
        "expires": int(time.time()) + expires_in,
    }


def issue_seer_token(role_arn: str, external_id: str, region: str) -> AwsSeerToken:
    """Assume the customer's role and issue Seer a short-lived AWS MCP token for it.

    Cell silo only, like `verify_aws_connection`. Neither the session nor the token
    is stored.

    Raises `IntegrationConfigurationError` when this cell's workload identity is not
    configured, `AwsRoleAccessError` when AWS refuses the assumption,
    `AwsMcpTokenAccessError` when it refuses the token, and `IntegrationError` when
    AWS cannot be reached.
    """
    principal_arn, role_arn = _check_inputs(role_arn, region)
    try:
        with _sts_client(region, principal_arn) as client:
            credentials = _assume_customer_role(client, role_arn, external_id)
    except (BotoCoreError, ClientError):
        logger.exception("aws.assume_role_failed")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    return _create_mcp_token(credentials, region)


class AwsVerifyConnectionResult(TypedDict):
    verified_principal_arn: str
    connection_status: str  # AWS_STATUS_CONNECTED or AWS_STATUS_ERROR
    # A fixed, user-facing message from this module; never AWS's text.
    error_detail: str | None


def verify_aws_connection(
    role_arn: str, external_id: str, region: str
) -> AwsVerifyConnectionResult:
    """Verify the role enforces the external ID and can issue an AWS MCP token in this cell."""
    principal_arn, role_arn = _check_inputs(role_arn, region)

    def result(error_detail: str | None) -> AwsVerifyConnectionResult:
        return {
            "verified_principal_arn": principal_arn,
            "connection_status": AWS_STATUS_ERROR if error_detail else AWS_STATUS_CONNECTED,
            "error_detail": error_detail,
        }

    try:
        with _sts_client(region, principal_arn) as client:
            credentials = _assume_customer_role(client, role_arn, external_id)
            if not _requires_external_id(client, role_arn, external_id):
                return result(AWS_EXTERNAL_ID_MESSAGE)
    except AwsRoleAccessError:
        return result(AWS_ROLE_ACCESS_MESSAGE)
    except (BotoCoreError, ClientError):
        logger.exception("aws.verify_role_failed")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None

    try:
        _create_mcp_token(credentials, region)
    except AwsMcpTokenAccessError:
        return result(AWS_MCP_TOKEN_MESSAGE)

    return result(None)
