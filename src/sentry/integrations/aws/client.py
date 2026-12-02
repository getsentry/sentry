from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, TypedDict

import boto3
import orjson
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from django.conf import settings
from urllib3.exceptions import HTTPError

from sentry import options
from sentry.seer.signed_seer_api import (
    make_signed_seer_api_request,
    seer_autofix_default_connection_pool,
)
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError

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
AWS_ROLE_ACCESS_MESSAGE = (
    "Could not assume the AWS role. Check the role ARN and trust policy, then try again."
)
AWS_EXTERNAL_ID_MESSAGE = (
    "The AWS role must require the Sentry external ID in its trust policy. "
    "Update the trust policy and try again."
)
AWS_VERIFICATION_MESSAGE = (
    "Could not verify AWS telemetry access. Check the role permissions and try again."
)
AWS_NOT_CONFIGURED_MESSAGE = "AWS for Seer is not configured. Contact support to enable it."
# The browser holds this request open against the cell-silo verify-connection
# endpoint; verification never runs inside an inter-silo RPC (see README).
AWS_VERIFY_CONNECTION_TIMEOUT = 90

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
# Supplied on every customer-role assumption, so the customer's role policy cannot
# widen a session beyond the template's actions. The explicit denial also constrains
# resource policies that grant directly to a session, and forbids role chaining.
SEER_SESSION_POLICY = orjson.dumps(
    {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": SEER_TELEMETRY_ACTIONS, "Resource": "*"},
            {"Effect": "Deny", "NotAction": SEER_TELEMETRY_ACTIONS, "Resource": "*"},
        ],
    }
).decode()
SEER_SESSION_SECONDS = 900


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
    principal_arn = options.get("aws-seer.principal-arn")
    if not principal_arn:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    return _parse_iam_role_arn(principal_arn)


def get_mcp_url(region: str) -> str:
    if region not in AWS_MCP_REGIONS:
        raise IntegrationConfigurationError("Select a supported AWS MCP region.")
    return f"https://aws-mcp.{region}.api.aws/mcp"


def build_cloudformation_template(principal_arn: str, external_id: str) -> dict[str, Any]:
    """Provision a customer-owned machine identity without creating access keys."""
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Read infrastructure telemetry for Sentry Seer investigations",
        "Resources": {
            "SeerRole": {
                "Type": "AWS::IAM::Role",
                "Properties": {
                    "Path": AWS_CUSTOMER_ROLE_PATH,
                    "MaxSessionDuration": 3600,
                    "AssumeRolePolicyDocument": {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Principal": {"AWS": principal_arn},
                                "Action": "sts:AssumeRole",
                                "Condition": {"StringEquals": {"sts:ExternalId": external_id}},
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
                                    }
                                ],
                            },
                        }
                    ],
                },
            }
        },
        "Outputs": {"RoleArn": {"Value": {"Fn::GetAtt": ["SeerRole", "Arn"]}}},
    }


class AwsRoleAccessError(IntegrationError):
    """AWS refused to let Sentry's workload role assume the customer's role."""


@contextmanager
def _sts_client(region: str, principal_arn: str) -> Iterator[Any]:
    """An STS client that is known to act as the configured workload role.

    `aws-seer.principal-arn` asserts an identity; it is not a credential source. The
    SDK credential chain must already resolve to that role.
    """
    client = boto3.client(
        "sts",
        region_name=region,
        endpoint_url=f"https://sts.{region}.amazonaws.com",
        config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 0}),
    )
    try:
        try:
            caller_arn = client.get_caller_identity()["Arn"]
        except (NoCredentialsError, ClientError):
            logger.exception("aws.workload_identity_unavailable")
            raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE) from None
        account_id = principal_arn.split(":")[4]
        role_name = principal_arn.rsplit("/", 1)[1]
        if not caller_arn.startswith(f"arn:aws:sts::{account_id}:assumed-role/{role_name}/"):
            logger.error("aws.workload_identity_mismatch")
            raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
        yield client
    finally:
        client.close()


def _assume_role(client: Any, role_arn: str, **external_id: str) -> dict[str, Any]:
    return client.assume_role(
        RoleArn=role_arn,
        RoleSessionName="SentrySeerTelemetry",
        DurationSeconds=SEER_SESSION_SECONDS,
        Policy=SEER_SESSION_POLICY,
        **external_id,
    )


def _is_access_denied(error: ClientError) -> bool:
    return error.response.get("Error", {}).get("Code") == "AccessDenied"


def _assume_customer_role(client: Any, role_arn: str, external_id: str) -> dict[str, Any]:
    try:
        return _assume_role(client, role_arn, ExternalId=external_id)["Credentials"]
    except ClientError as error:
        if _is_access_denied(error):
            raise AwsRoleAccessError(AWS_ROLE_ACCESS_MESSAGE) from None
        raise


def _requires_external_id(client: Any, role_arn: str) -> bool:
    """Whether the role refuses assumption without this organization's external ID."""
    for wrong_external_id in ({}, {"ExternalId": str(uuid.uuid4())}):
        try:
            _assume_role(client, role_arn, **wrong_external_id)
        except ClientError as error:
            # Only an explicit refusal proves the condition; throttling does not.
            if not _is_access_denied(error):
                raise
        else:
            return False
    return True


def _encrypt_session_for_seer(credentials: dict[str, Any]) -> str:
    encrypted_session = encrypt_access_token_for_seer(
        orjson.dumps(
            {
                "access_key_id": credentials["AccessKeyId"],
                "secret_access_key": credentials["SecretAccessKey"],
                "session_token": credentials["SessionToken"],
                "expiration": credentials["Expiration"].isoformat(),
            }
        ).decode()
    )
    if encrypted_session is None:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    return encrypted_session


class AwsSeerSession(TypedDict):
    # Readable only by Seer, which signs AWS MCP requests with it.
    encrypted_session: str
    expires: int


def issue_seer_session(role_arn: str, external_id: str, region: str) -> AwsSeerSession:
    """Assume the customer's role and encrypt the short-lived session for Seer.

    Cell silo only, like `verify_aws_connection`. The session is never stored.

    Raises `IntegrationConfigurationError` when this cell's workload identity is not
    configured, `AwsRoleAccessError` when AWS refuses the assumption, and
    `IntegrationError` when STS cannot be reached.
    """
    principal_arn = get_sentry_principal_arn()
    role_arn = parse_role_arn(role_arn)
    get_mcp_url(region)
    if not settings.SEER_GHE_ENCRYPT_KEY:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)
    try:
        with _sts_client(region, principal_arn) as client:
            credentials = _assume_customer_role(client, role_arn, external_id)
    except (BotoCoreError, ClientError):
        logger.exception("aws.assume_role_failed")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    return {
        "encrypted_session": _encrypt_session_for_seer(credentials),
        "expires": int(credentials["Expiration"].timestamp()),
    }


class AwsVerifyConnectionResult(TypedDict):
    verified_principal_arn: str
    connection_status: str  # AWS_STATUS_CONNECTED or AWS_STATUS_ERROR
    # A fixed, user-facing message from this module; never AWS's or Seer's text.
    error_detail: str | None


def _read_telemetry_through_seer(
    encrypted_session: str, region: str, *, organization_id: int
) -> bool:
    """Whether the session reads telemetry over the MCP transport investigations use."""
    try:
        response = make_signed_seer_api_request(
            seer_autofix_default_connection_pool,
            "/v1/monitoring-providers/aws/verify-connection",
            body=orjson.dumps({"region": region, "encrypted_session": encrypted_session}),
            viewer_context={"organization_id": organization_id},
            timeout=AWS_VERIFY_CONNECTION_TIMEOUT,
            # Verification is slow and not idempotent on Seer's side; never retry it.
            retries=0,
        )
    except HTTPError:
        logger.exception("aws.verify_connection_request_error")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    if response.status != 200:
        logger.error("aws.verify_connection_failed", extra={"status_code": response.status})
        raise IntegrationError(AWS_VERIFICATION_MESSAGE)
    try:
        result = orjson.loads(response.data)
    except orjson.JSONDecodeError:
        logger.error("aws.verify_connection_invalid_response")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None
    if not isinstance(result, dict):
        logger.error("aws.verify_connection_invalid_response")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE)
    return result.get("connection_status") == AWS_STATUS_CONNECTED


def verify_aws_connection(
    role_arn: str, external_id: str, region: str, *, organization_id: int
) -> AwsVerifyConnectionResult:
    """Verify the role's trust policy here, then its telemetry access through Seer.

    Cell silo only: `aws-seer.principal-arn` holds this cell's value and the telemetry
    read goes through this cell's Seer. The control silo never verifies; the setup
    pipeline records the result the frontend obtained from the cell-silo
    verify-connection endpoint.

    Raises `IntegrationConfigurationError` when this cell's workload identity is not
    configured and `IntegrationError` when STS or Seer cannot be reached; otherwise
    produces a result, which may carry a fixed user-facing error.
    """
    principal_arn = get_sentry_principal_arn()
    role_arn = parse_role_arn(role_arn)
    get_mcp_url(region)
    if not settings.SEER_GHE_ENCRYPT_KEY:
        raise IntegrationConfigurationError(AWS_NOT_CONFIGURED_MESSAGE)

    def result(error_detail: str | None) -> AwsVerifyConnectionResult:
        return {
            "verified_principal_arn": principal_arn,
            "connection_status": AWS_STATUS_ERROR if error_detail else AWS_STATUS_CONNECTED,
            "error_detail": error_detail,
        }

    try:
        with _sts_client(region, principal_arn) as client:
            credentials = _assume_customer_role(client, role_arn, external_id)
            if not _requires_external_id(client, role_arn):
                return result(AWS_EXTERNAL_ID_MESSAGE)
    except AwsRoleAccessError:
        return result(AWS_ROLE_ACCESS_MESSAGE)
    except (BotoCoreError, ClientError):
        logger.exception("aws.verify_role_failed")
        raise IntegrationError(AWS_VERIFICATION_MESSAGE) from None

    if _read_telemetry_through_seer(
        _encrypt_session_for_seer(credentials), region, organization_id=organization_id
    ):
        return result(None)
    return result(AWS_VERIFICATION_MESSAGE)
