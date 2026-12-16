import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import parse_qs

import boto3
import meteorjson as orjson
import pytest
import responses
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from cryptography.fernet import Fernet
from django.test import override_settings
from google.auth.exceptions import TransportError
from requests.exceptions import ConnectionError

from sentry.integrations.aws import client as aws_client
from sentry.integrations.aws.client import (
    AWS_EXTERNAL_ID_MESSAGE,
    AWS_MCP_TOKEN_MESSAGE,
    AWS_ROLE_ACCESS_MESSAGE,
    AWS_SEER_PRINCIPAL_PATTERN,
    AWS_SEER_TEMPLATE_VERSION,
    AWS_STATUS_CONNECTED,
    AWS_STATUS_ERROR,
    AWS_WORKLOAD_TOKEN_AUDIENCE,
    SEER_SESSION_POLICY,
    AwsMcpTokenAccessError,
    AwsRoleAccessError,
    AwsVerifyConnectionResult,
    _sts_client,
    _workload_credentials,
    build_cloudformation_template,
    build_quick_create_url,
    get_mcp_url,
    get_role_arn,
    issue_seer_token,
    parse_role_arn,
    verify_aws_connection,
)
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.utils import json

AWS_TEST_ENCRYPT_KEY = Fernet.generate_key().decode()
AWS_TEST_ROLE_ARN = "arn:aws:iam::123456789012:role/sentry-seer/SentrySeer"
AWS_TEST_PRINCIPAL_ARN = "arn:aws:iam::987654321098:role/SeerWorkload"
AWS_TEST_EXTERNAL_ID = "11111111-1111-4111-8111-111111111111"
AWS_TEST_TOKEN_URL = "https://us-east-1.oauth.signin.aws/v1/token?x-amz-client-auth-method=iam"


@pytest.fixture(autouse=True)
def clear_workload_credentials_cache() -> Iterator[None]:
    aws_client._workload_credentials_cache.clear()
    yield
    aws_client._workload_credentials_cache.clear()


@pytest.mark.parametrize(
    "role_arn",
    [
        "arn:aws:iam::123456789012:user/service-account",
        "arn:aws:iam::123456789012:root",
        "arn:aws-cn:iam::123456789012:role/Seer",
        "arn:aws:iam::123:role/Seer",
        "arn:aws:iam::123456789012:role/Seer\ntrailing",
        "https://example.com/role/Seer",
        # Outside the path Seer's workload role may assume, including the AWS Lambda
        # integration's role, which trusts Sentry's whole AWS account.
        "arn:aws:iam::123456789012:role/Seer",
        "arn:aws:iam::123456789012:role/SentryRole",
        "arn:aws:iam::123456789012:role/service-role/Seer",
        "arn:aws:iam::123456789012:role/sentry-seer",
        "arn:aws:iam::123456789012:role/sentry-seer-other/Seer",
        "arn:aws:iam::123456789012:role/other/sentry-seer/Seer",
        None,
    ],
)
def test_aws_role_arn_rejects_roles_seer_may_not_assume(role_arn: str | None) -> None:
    with pytest.raises(IntegrationConfigurationError, match="IAM role"):
        parse_role_arn(role_arn)


@pytest.mark.parametrize(
    "role_arn",
    [
        "arn:aws:iam::123456789012:role/sentry-seer/Seer",
        "arn:aws:iam::123456789012:role/sentry-seer/nested/Seer",
    ],
)
def test_aws_role_arn_requires_the_seer_path(role_arn: str) -> None:
    assert parse_role_arn(f" {role_arn} ") == role_arn


def test_aws_cloudformation_template_creates_the_role_under_the_seer_path() -> None:
    properties = build_cloudformation_template()["Resources"]["SeerRole"]["Properties"]
    assert properties["Path"] == "/sentry-seer/"
    assert properties["RoleName"] == {"Ref": "ExternalId"}


def test_role_arn_is_derived_from_the_account_id() -> None:
    assert (
        get_role_arn("123456789012", 42)
        == "arn:aws:iam::123456789012:role/sentry-seer/sentry-org-42"
    )


@pytest.mark.parametrize("account_id", ["12345678901", "1234567890123", "12345678901a", ""])
def test_role_arn_rejects_malformed_account_ids(account_id: str) -> None:
    with pytest.raises(IntegrationConfigurationError):
        get_role_arn(account_id, 42)


@pytest.mark.parametrize("region", ["us-gov-west-1", "cn-north-1", "us-east-1.example.com", ""])
def test_aws_mcp_url_rejects_unsupported_regions(region: str) -> None:
    with pytest.raises(IntegrationConfigurationError, match="supported AWS MCP region"):
        get_mcp_url(region)


@pytest.fixture
def aws_sts() -> Iterator[Stubber]:
    client = boto3.client(
        "sts",
        region_name="us-east-1",
        aws_access_key_id="source",
        aws_secret_access_key="source-secret",
    )
    with (
        Stubber(client) as stubber,
        mock.patch("sentry.integrations.aws.client.boto3.client", return_value=client),
        mock.patch(
            "sentry.integrations.aws.client._workload_credentials",
            return_value={
                "aws_access_key_id": "source",
                "aws_secret_access_key": "source-secret",
                "aws_session_token": "source-session",
            },
        ),
        override_settings(
            AWS_SEER_PRINCIPAL_ARN=AWS_TEST_PRINCIPAL_ARN, SEER_GHE_ENCRYPT_KEY=AWS_TEST_ENCRYPT_KEY
        ),
    ):
        yield stubber
        stubber.assert_no_pending_responses()


@pytest.fixture
def aws_signin() -> Iterator[responses.RequestsMock]:
    """AWS Sign-In, exchanging the customer-role session for an AWS MCP token."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as signin:
        signin.post(
            AWS_TEST_TOKEN_URL,
            json={"access_token": "synthetic-mcp-token", "token_type": "Bearer", "expires_in": 880},
        )
        yield signin


def _aws_caller(
    sts: Stubber, arn: str = "arn:aws:sts::987654321098:assumed-role/SeerWorkload/runtime"
) -> None:
    sts.add_response(
        "get_caller_identity", {"Arn": arn, "Account": "987654321098", "UserId": "source"}, {}
    )


def _aws_assume(sts: Stubber) -> None:
    """The only assumption that may succeed: the stored external ID under the session policy."""
    sts.add_response(
        "assume_role",
        {
            "Credentials": {
                "AccessKeyId": "ASIATEMPORARYEXAMPLE1",
                "SecretAccessKey": "synthetic-secret-key",
                "SessionToken": "synthetic-session-token",
                "Expiration": datetime.now(UTC) + timedelta(minutes=15),
            }
        },
        {
            "RoleArn": AWS_TEST_ROLE_ARN,
            "RoleSessionName": "SentrySeerTelemetry",
            "DurationSeconds": 900,
            "ExternalId": AWS_TEST_EXTERNAL_ID,
            "Policy": SEER_SESSION_POLICY,
        },
    )


def _aws_decrypt(encrypted_authorization: str) -> str:
    return Fernet(AWS_TEST_ENCRYPT_KEY.encode()).decrypt(encrypted_authorization.encode()).decode()


def _aws_verify() -> AwsVerifyConnectionResult:
    return verify_aws_connection(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


def _aws_error(message: str) -> AwsVerifyConnectionResult:
    return {
        "connection_status": AWS_STATUS_ERROR,
        "error_detail": message,
        "verified_principal_arn": AWS_TEST_PRINCIPAL_ARN,
    }


def test_aws_session_policy_is_the_template_policy_and_nothing_else() -> None:
    template = build_cloudformation_template(AWS_TEST_PRINCIPAL_ARN, AWS_TEST_EXTERNAL_ID)
    telemetry, mcp_token = template["Resources"]["SeerRole"]["Properties"]["Policies"][0][
        "PolicyDocument"
    ]["Statement"]
    assert mcp_token == {
        "Effect": "Allow",
        "Action": "signin:CreateOAuth2Token",
        "Resource": "arn:aws:signin:*:*:service-principal/aws-mcp.amazonaws.com",
    }
    assert orjson.loads(SEER_SESSION_POLICY)["Statement"] == [
        telemetry,
        mcp_token,
        {
            "Effect": "Deny",
            "NotAction": [*telemetry["Action"], "signin:CreateOAuth2Token"],
            "Resource": "*",
        },
    ]
    # STS rejects a longer inline session policy.
    assert len(SEER_SESSION_POLICY) <= 2048


def test_aws_connection_verifies_trust_and_mcp_token_issuance(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_client_error("assume_role", "AccessDenied")

    assert _aws_verify() == {
        "connection_status": AWS_STATUS_CONNECTED,
        "error_detail": None,
        "verified_principal_arn": AWS_TEST_PRINCIPAL_ARN,
    }
    assert len(aws_signin.calls) == 1


def test_aws_mcp_token_is_requested_by_the_customer_role_session(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")

    (call,) = aws_signin.calls
    assert orjson.loads(call.request.body) == {
        "grant_type": "client_credentials",
        "resource": "aws-mcp.amazonaws.com",
    }
    assert call.request.headers["X-Amz-Security-Token"] == "synthetic-session-token"
    assert call.request.headers["Authorization"].startswith(
        "AWS4-HMAC-SHA256 Credential=ASIATEMPORARYEXAMPLE1/"
    )
    assert "/us-east-1/signin/aws4_request" in call.request.headers["Authorization"]


def test_aws_connection_reports_a_role_that_cannot_be_assumed(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied", "private diagnostic")
    assert _aws_verify() == _aws_error(AWS_ROLE_ACCESS_MESSAGE)
    assert len(aws_signin.calls) == 0


def _aws_refuse_token(signin: responses.RequestsMock) -> None:
    signin.replace(
        responses.POST,
        AWS_TEST_TOKEN_URL,
        status=403,
        headers={"x-amzn-errortype": "AccessDeniedException"},
        json={"error": "INSUFFICIENT_PERMISSIONS", "message": "private diagnostic"},
    )


def test_aws_connection_reports_a_role_that_may_not_request_an_mcp_token(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_client_error("assume_role", "AccessDenied")
    _aws_refuse_token(aws_signin)
    assert _aws_verify() == _aws_error(AWS_MCP_TOKEN_MESSAGE)


@pytest.mark.parametrize(
    "response",
    [
        {"status": 500, "json": {"error": "server_error", "message": "private diagnostic"}},
        {"status": 429, "json": {"error": "rate_exceeded", "message": "private diagnostic"}},
        {"status": 200, "body": "not json"},
        {"status": 200, "json": {"token_type": "Bearer", "expires_in": 880}},
        {"status": 200, "json": {"access_token": "", "token_type": "Bearer", "expires_in": 880}},
        {"body": ConnectionError("private diagnostic")},
    ],
)
def test_aws_issues_no_token_when_sign_in_fails(
    aws_sts: Stubber, aws_signin: responses.RequestsMock, response: dict[str, Any]
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_signin.replace(responses.POST, AWS_TEST_TOKEN_URL, **response)
    with pytest.raises(IntegrationError) as excinfo:
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    assert not isinstance(excinfo.value, AwsMcpTokenAccessError)
    assert "private diagnostic" not in str(excinfo.value.message)


@pytest.mark.parametrize("accepts_missing_external_id", [True, False])
def test_aws_connection_requires_the_role_to_enforce_the_external_id(
    aws_sts: Stubber,
    aws_signin: responses.RequestsMock,
    accepts_missing_external_id: bool,
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    if not accepts_missing_external_id:
        aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_response("assume_role", {})
    assert _aws_verify() == _aws_error(AWS_EXTERNAL_ID_MESSAGE)
    assert len(aws_signin.calls) == 0


def test_aws_connection_rejects_a_role_that_accepts_any_sentry_external_id(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    # A `sentry-org-*` trust condition lets another organization's ID through.
    aws_sts.add_response(
        "assume_role",
        {},
        {
            "RoleArn": AWS_TEST_ROLE_ARN,
            "RoleSessionName": "SentrySeerTelemetry",
            "DurationSeconds": 900,
            "ExternalId": f"{AWS_TEST_EXTERNAL_ID}0",
            "Policy": SEER_SESSION_POLICY,
        },
    )
    assert _aws_verify() == _aws_error(AWS_EXTERNAL_ID_MESSAGE)
    assert len(aws_signin.calls) == 0


@pytest.mark.parametrize("failed_call", ["get_caller_identity", "assume_role", "negative_check"])
def test_aws_throttling_proves_nothing_about_the_role(aws_sts: Stubber, failed_call: str) -> None:
    if failed_call == "get_caller_identity":
        aws_sts.add_client_error("get_caller_identity", "Throttling")
    else:
        _aws_caller(aws_sts)
        if failed_call == "negative_check":
            _aws_assume(aws_sts)
        aws_sts.add_client_error("assume_role", "Throttling", "private diagnostic")
    with pytest.raises(IntegrationError) as excinfo:
        _aws_verify()
    assert "private diagnostic" not in str(excinfo.value.message)


@pytest.mark.parametrize(
    "caller",
    [
        "arn:aws:iam::987654321098:user/SeerWorkload",
        "arn:aws:sts::111111111111:assumed-role/SeerWorkload/runtime",
        "arn:aws:sts::987654321098:assumed-role/WrongRole/runtime",
    ],
)
def test_aws_rejects_ambient_credentials_for_another_principal(
    aws_sts: Stubber, caller: str
) -> None:
    _aws_caller(aws_sts, caller)
    with pytest.raises(IntegrationConfigurationError, match="not configured"):
        _aws_verify()
    with pytest.raises(IntegrationConfigurationError, match="not configured"):
        _aws_caller(aws_sts, caller)
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


@pytest.mark.parametrize(
    "missing",
    [{"AWS_SEER_PRINCIPAL_ARN": ""}, {"SEER_GHE_ENCRYPT_KEY": ""}],
)
def test_aws_requires_sentry_workload_configuration(
    aws_sts: Stubber, missing: dict[str, str]
) -> None:
    # An empty setting falls back to the option, so leave that empty too.
    with override_settings(**missing), override_options({"aws-seer.principal-arn": ""}):
        with pytest.raises(IntegrationConfigurationError, match="not configured"):
            _aws_verify()
        with pytest.raises(IntegrationConfigurationError, match="not configured"):
            issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


@freeze_time()
def test_aws_issues_seer_an_encrypted_mcp_token(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    token = issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    assert token["expires"] == int(datetime.now(UTC).timestamp()) + 880
    assert _aws_decrypt(token["encrypted_authorization"]) == "Bearer synthetic-mcp-token"


def test_aws_issues_no_token_once_the_role_refuses_sentry(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    with pytest.raises(AwsRoleAccessError):
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    assert len(aws_signin.calls) == 0

    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    _aws_refuse_token(aws_signin)
    with pytest.raises(AwsMcpTokenAccessError):
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


def test_aws_issues_no_token_when_aws_is_unavailable(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    aws_sts.add_client_error("assume_role", "Throttling", "private diagnostic")
    with pytest.raises(IntegrationError) as excinfo:
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    # Throttling says nothing about the role, so it must not read as a refusal.
    assert not isinstance(excinfo.value, AwsRoleAccessError)
    assert "private diagnostic" not in str(excinfo.value.message)
    assert len(aws_signin.calls) == 0


def test_aws_issues_no_token_when_it_cannot_be_encrypted(
    aws_sts: Stubber, aws_signin: responses.RequestsMock
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    with (
        mock.patch(
            "sentry.integrations.aws.client.encrypt_access_token_for_seer", return_value=None
        ),
        pytest.raises(IntegrationConfigurationError, match="not configured"),
    ):
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


def test_aws_cloudformation_provisions_scoped_machine_identity() -> None:
    template = build_cloudformation_template()
    role = template["Resources"]["SeerRole"]
    assert role["Type"] == "AWS::IAM::Role"
    properties = role["Properties"]
    assert properties["AssumeRolePolicyDocument"]["Statement"] == [
        {
            "Effect": "Allow",
            "Principal": {"AWS": {"Ref": "SentryPrincipalArn"}},
            "Action": "sts:AssumeRole",
            "Condition": {"StringEquals": {"sts:ExternalId": {"Ref": "ExternalId"}}},
        }
    ]
    actions = properties["Policies"][0]["PolicyDocument"]["Statement"][0]["Action"]
    assert "logs:StartQuery" in actions
    assert "cloudwatch:GetMetricData" in actions
    assert not set(actions) & {"iam:*", "secretsmanager:GetSecretValue", "ssm:GetParameter", "*"}
    assert template["Outputs"]["RoleArn"]["Value"] == {"Fn::GetAtt": ["SeerRole", "Arn"]}


@pytest.fixture
def aws_web_identity() -> Iterator[Stubber]:
    client = boto3.client(
        "sts", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    with (
        Stubber(client) as stubber,
        mock.patch("sentry.integrations.aws.client.boto3.client", return_value=client),
    ):
        yield stubber
        stubber.assert_no_pending_responses()


def test_aws_workload_credentials_exchange_the_google_id_token(aws_web_identity: Stubber) -> None:
    aws_web_identity.add_response(
        "assume_role_with_web_identity",
        {
            "Credentials": {
                "AccessKeyId": "ASIAWORKLOADEXAMPLE1",
                "SecretAccessKey": "workload-secret",
                "SessionToken": "workload-session",
                "Expiration": datetime.now(UTC) + timedelta(minutes=15),
            }
        },
        {
            "RoleArn": AWS_TEST_PRINCIPAL_ARN,
            "RoleSessionName": "SentryCellWorkload",
            "WebIdentityToken": "google-id-token",
            "DurationSeconds": 900,
        },
    )
    with mock.patch(
        "sentry.integrations.aws.client.google_id_token.fetch_id_token",
        return_value="google-id-token",
    ) as fetch_id_token:
        credentials = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert fetch_id_token.call_args.args[1] == AWS_WORKLOAD_TOKEN_AUDIENCE
    assert credentials == {
        "aws_access_key_id": "ASIAWORKLOADEXAMPLE1",
        "aws_secret_access_key": "workload-secret",
        "aws_session_token": "workload-session",
    }


@pytest.mark.parametrize("failure", ["google", "aws"])
def test_aws_workload_identity_failures_are_not_configured(
    aws_web_identity: Stubber, failure: str
) -> None:
    if failure == "aws":
        aws_web_identity.add_client_error(
            "assume_role_with_web_identity", "InvalidIdentityToken", "private diagnostic"
        )
        fetch_id_token = mock.Mock(return_value="google-id-token")
    else:
        fetch_id_token = mock.Mock(side_effect=TransportError("private diagnostic"))
    with mock.patch(
        "sentry.integrations.aws.client.google_id_token.fetch_id_token", fetch_id_token
    ):
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert "private diagnostic" not in str(excinfo.value.message)
    assert "not configured" in str(excinfo.value.message)


def _add_workload_exchange(stubber: Stubber, key_id: str, lifetime: timedelta) -> None:
    stubber.add_response(
        "assume_role_with_web_identity",
        {
            "Credentials": {
                "AccessKeyId": key_id,
                "SecretAccessKey": "workload-secret",
                "SessionToken": "workload-session",
                "Expiration": datetime.now(UTC) + lifetime,
            }
        },
    )


@pytest.fixture
def google_id_token_mock() -> Iterator[mock.MagicMock]:
    with mock.patch(
        "sentry.integrations.aws.client.google_id_token.fetch_id_token",
        return_value="google-id-token",
    ) as fetch_id_token:
        yield fetch_id_token


def test_aws_workload_credentials_are_cached_within_lifetime(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock
) -> None:
    _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
    first = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    second = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert first == second
    assert first["aws_access_key_id"] == "ASIAFIRSTEXAMPLE000"
    assert google_id_token_mock.call_count == 1


def test_aws_workload_credentials_refresh_inside_the_margin(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock
) -> None:
    margin = timedelta(seconds=aws_client.AWS_WORKLOAD_CREDENTIALS_REFRESH_MARGIN_SECONDS)
    with freeze_time("2026-01-01 00:00:00") as frozen:
        _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
        _add_workload_exchange(aws_web_identity, "ASIASECONDEXAMPLE000", timedelta(minutes=15))
        assert _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)["aws_access_key_id"] == (
            "ASIAFIRSTEXAMPLE000"
        )
        frozen.shift(timedelta(minutes=15) - margin - timedelta(seconds=1))
        assert _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)["aws_access_key_id"] == (
            "ASIAFIRSTEXAMPLE000"
        )
        frozen.shift(timedelta(seconds=2))
        assert _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)["aws_access_key_id"] == (
            "ASIASECONDEXAMPLE000"
        )
    assert google_id_token_mock.call_count == 2


def test_aws_workload_credentials_are_keyed_by_region_and_principal(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock
) -> None:
    other_principal = "arn:aws:iam::123456789012:role/other-cell"
    for key_id in ("ASIAONEEXAMPLE000", "ASIATWOEXAMPLE000", "ASIATHREEEXAMPLE000"):
        _add_workload_exchange(aws_web_identity, key_id, timedelta(minutes=15))
    keys = {
        _workload_credentials(region, principal)["aws_access_key_id"]
        for region, principal in (
            ("us-east-1", AWS_TEST_PRINCIPAL_ARN),
            ("us-west-2", AWS_TEST_PRINCIPAL_ARN),
            ("us-east-1", other_principal),
        )
    }
    assert keys == {"ASIAONEEXAMPLE000", "ASIATWOEXAMPLE000", "ASIATHREEEXAMPLE000"}


def test_aws_workload_credentials_failure_is_not_cached(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock
) -> None:
    google_id_token_mock.side_effect = [TransportError("private diagnostic"), "google-id-token"]
    with pytest.raises(IntegrationConfigurationError):
        _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    _add_workload_exchange(aws_web_identity, "ASIARETRYEXAMPLE000", timedelta(minutes=15))
    credentials = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert credentials["aws_access_key_id"] == "ASIARETRYEXAMPLE000"


@pytest.mark.parametrize("code", ["ExpiredToken", "InvalidClientTokenId"])
def test_aws_workload_credentials_are_evicted_when_aws_rejects_them(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock, code: str
) -> None:
    _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
    _aws_caller(aws_web_identity)
    with pytest.raises(ClientError):
        with _sts_client("us-east-1", AWS_TEST_PRINCIPAL_ARN):
            raise ClientError({"Error": {"Code": code, "Message": "x"}}, "AssumeRole")
    assert ("us-east-1", AWS_TEST_PRINCIPAL_ARN) not in aws_client._workload_credentials_cache

    _add_workload_exchange(aws_web_identity, "ASIASECONDEXAMPLE000", timedelta(minutes=15))
    credentials = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert credentials["aws_access_key_id"] == "ASIASECONDEXAMPLE000"
    assert google_id_token_mock.call_count == 2


@pytest.mark.parametrize("code", ["ExpiredToken", "InvalidClientTokenId"])
def test_aws_workload_credentials_rejected_at_the_identity_check_are_evicted(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock, code: str
) -> None:
    _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
    aws_web_identity.add_client_error("get_caller_identity", code)
    with pytest.raises(IntegrationConfigurationError, match="not configured"):
        with _sts_client("us-east-1", AWS_TEST_PRINCIPAL_ARN):
            pass
    assert ("us-east-1", AWS_TEST_PRINCIPAL_ARN) not in aws_client._workload_credentials_cache


def test_aws_workload_credentials_are_kept_for_other_client_errors(
    aws_web_identity: Stubber, google_id_token_mock: mock.MagicMock
) -> None:
    _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
    _aws_caller(aws_web_identity)
    with pytest.raises(ClientError):
        with _sts_client("us-east-1", AWS_TEST_PRINCIPAL_ARN):
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "x"}}, "AssumeRole")
    credentials = _workload_credentials("us-east-1", AWS_TEST_PRINCIPAL_ARN)
    assert credentials["aws_access_key_id"] == "ASIAFIRSTEXAMPLE000"
    assert google_id_token_mock.call_count == 1


def test_aws_operations_share_one_workload_exchange(
    aws_web_identity: Stubber,
    aws_signin: responses.RequestsMock,
    google_id_token_mock: mock.MagicMock,
) -> None:
    _add_workload_exchange(aws_web_identity, "ASIAFIRSTEXAMPLE000", timedelta(minutes=15))
    _aws_caller(aws_web_identity)
    _aws_assume(aws_web_identity)
    _aws_caller(aws_web_identity)
    _aws_assume(aws_web_identity)
    with (
        override_settings(
            AWS_SEER_PRINCIPAL_ARN=AWS_TEST_PRINCIPAL_ARN, SEER_GHE_ENCRYPT_KEY=AWS_TEST_ENCRYPT_KEY
        ),
    ):
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
        issue_seer_token(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    assert google_id_token_mock.call_count == 1


def test_published_seer_role_template_matches_the_source() -> None:
    path = (
        Path(aws_client.__file__).parent
        / "cloudformation"
        / f"seer-role-v{AWS_SEER_TEMPLATE_VERSION}.json"
    )
    # A failure means the policy changed: bump AWS_SEER_TEMPLATE_VERSION, write the new
    # file, and publish it to S3 before the URL change deploys. Never edit a published file.
    assert json.loads(path.read_text()) == build_cloudformation_template()


def test_downloaded_template_is_the_published_one_with_defaults() -> None:
    principal_arn = "arn:aws:iam::943013980633:role/seer-aws-mcp-us"
    downloaded = build_cloudformation_template(principal_arn, "sentry-org-42")
    parameters = downloaded.pop("Parameters")
    published = build_cloudformation_template()
    published_parameters = published.pop("Parameters")
    assert downloaded == published
    published_principal = dict(published_parameters["SentryPrincipalArn"])
    assert published_principal.pop("AllowedPattern") == AWS_SEER_PRINCIPAL_PATTERN
    published_principal.pop("ConstraintDescription")
    assert parameters == {
        "SentryPrincipalArn": {**published_principal, "Default": principal_arn},
        "ExternalId": {**published_parameters["ExternalId"], "Default": "sentry-org-42"},
    }


def test_template_needs_both_defaults_or_neither() -> None:
    with pytest.raises(ValueError):
        build_cloudformation_template(AWS_TEST_PRINCIPAL_ARN, None)


AWS_SEER_TEST_TEMPLATE_URL = (
    "https://templates.example.s3.us-east-2.amazonaws.com/aws-seer/v1/seer-role.json"
)


@pytest.mark.parametrize(
    "principal_arn",
    [
        "arn:aws:iam::943013980633:role/seer-aws-mcp-us",
        "arn:aws:iam::943013980633:role/seer-aws-mcp-s4s2",
    ],
)
@override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL=AWS_SEER_TEST_TEMPLATE_URL)
def test_quick_create_url_for_sentry_principals(principal_arn: str) -> None:
    url = build_quick_create_url(principal_arn, "sentry-org-42", "eu-west-1")
    assert url is not None
    base, fragment = url.split("#", 1)
    assert base == "https://eu-west-1.console.aws.amazon.com/cloudformation/home?region=eu-west-1"
    path, query = fragment.split("?", 1)
    assert path == "/stacks/create/review"
    assert parse_qs(query) == {
        "templateURL": [AWS_SEER_TEST_TEMPLATE_URL],
        "stackName": ["Sentry-Seer-sentry-org-42"],
        "param_SentryPrincipalArn": [principal_arn],
        "param_ExternalId": ["sentry-org-42"],
    }


@pytest.mark.parametrize(
    "principal_arn",
    [
        "arn:aws:iam::943013980633:root",
        "arn:aws:iam::943013980633:role/SentryRole",
        "arn:aws:iam::123456789012:role/seer-aws-mcp-us",
        AWS_TEST_PRINCIPAL_ARN,
    ],
)
@override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL=AWS_SEER_TEST_TEMPLATE_URL)
def test_quick_create_url_rejects_other_principals(
    principal_arn: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=aws_client.__name__):
        assert build_quick_create_url(principal_arn, "sentry-org-42", "eu-west-1") is None
    assert [record.message for record in caplog.records] == [
        "aws.quick_create.principal_not_accepted"
    ]
    assert vars(caplog.records[0])["principal_arn"] == principal_arn


@override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL="")
def test_quick_create_url_needs_published_template(caplog: pytest.LogCaptureFixture) -> None:
    principal_arn = "arn:aws:iam::943013980633:role/seer-aws-mcp-us"
    with caplog.at_level(logging.INFO, logger=aws_client.__name__):
        assert build_quick_create_url(principal_arn, "sentry-org-42", "eu-west-1") is None
    assert [record.message for record in caplog.records] == ["aws.quick_create.template_url_unset"]


@pytest.mark.parametrize("region", ["us-gov-west-1", "us-east-1.example.com", ""])
@override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL=AWS_SEER_TEST_TEMPLATE_URL)
def test_quick_create_url_rejects_unsupported_regions(
    region: str, caplog: pytest.LogCaptureFixture
) -> None:
    principal_arn = "arn:aws:iam::943013980633:role/seer-aws-mcp-us"
    with caplog.at_level(logging.WARNING, logger=aws_client.__name__):
        assert build_quick_create_url(principal_arn, "sentry-org-42", region) is None
    assert [record.message for record in caplog.records] == ["aws.quick_create.unsupported_region"]
    assert vars(caplog.records[0])["region"] == region


@override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL=AWS_SEER_TEST_TEMPLATE_URL)
def test_quick_create_url_rejects_malformed_external_ids(caplog: pytest.LogCaptureFixture) -> None:
    principal_arn = "arn:aws:iam::943013980633:role/seer-aws-mcp-us"
    with caplog.at_level(logging.WARNING, logger=aws_client.__name__):
        assert build_quick_create_url(principal_arn, "org-42", "eu-west-1") is None
    assert [record.message for record in caplog.records] == [
        "aws.quick_create.external_id_not_accepted"
    ]
