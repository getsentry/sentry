import errno
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest import TestCase, mock

import boto3
import orjson
import pytest
import responses
from botocore.stub import Stubber
from cryptography.fernet import Fernet
from django.test import override_settings
from requests import Response
from requests.exceptions import ConnectionError, HTTPError, Timeout
from requests.sessions import Session
from urllib3.exceptions import InvalidChunkLength
from urllib3.response import HTTPResponse

from sentry.integrations.aws.client import (
    AWS_EXTERNAL_ID_MESSAGE,
    AWS_ROLE_ACCESS_MESSAGE,
    AWS_STATUS_CONNECTED,
    AWS_STATUS_ERROR,
    AWS_VERIFICATION_MESSAGE,
    SEER_SESSION_POLICY,
    AwsRoleAccessError,
    AwsVerifyConnectionResult,
    build_cloudformation_template,
    get_mcp_url,
    issue_seer_session,
    parse_role_arn,
    verify_aws_connection,
)
from sentry.integrations.client import ApiClient
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    ApiError,
    ApiHostError,
    ApiTimeoutError,
    IntegrationConfigurationError,
    IntegrationError,
)
from sentry.shared_integrations.response.base import BaseApiResponse
from sentry.testutils.helpers.options import override_options


class ApiClientTest(TestCase):
    def setUp(self) -> None:
        self.enterContext(override_options({"integrations.client.disable_retries": False}))

    @responses.activate
    def test_get(self) -> None:
        responses.add(responses.GET, "http://example.com", json={})

        resp = ApiClient().get("http://example.com")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @responses.activate
    def test_post(self) -> None:
        responses.add(responses.POST, "http://example.com", json={})

        resp = ApiClient().post("http://example.com")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @responses.activate
    def test_delete(self) -> None:
        responses.add(responses.DELETE, "http://example.com", json={})

        resp = ApiClient().delete("http://example.com")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @responses.activate
    def test_put(self) -> None:
        responses.add(responses.PUT, "http://example.com", json={})

        resp = ApiClient().put("http://example.com")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @responses.activate
    def test_patch(self) -> None:
        responses.add(responses.PATCH, "http://example.com", json={})

        resp = ApiClient().patch("http://example.com")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @mock.patch("sentry.shared_integrations.client.base.cache")
    @responses.activate
    def test_cache_mocked(self, cache: mock.MagicMock) -> None:
        cache.get.return_value = None
        responses.add(responses.GET, "http://example.com", json={"key": "value1"})
        resp = ApiClient().get_cached_mapping("http://example.com")
        assert resp == {"key": "value1"}

        key = "integration.undefined.client:41c2952996340270af611f0d7fad7286"
        cache.get.assert_called_with(key)
        cache.set.assert_called_with(key, {"key": "value1"}, 900)

    @responses.activate
    def test_get_cached_basic(self) -> None:
        responses.add(responses.GET, "http://example.com", json={"key": "value1"})

        resp = ApiClient().get_cached_mapping("http://example.com")
        assert resp == {"key": "value1"}
        assert len(responses.calls) == 1

        # should still return old value
        responses.replace(responses.GET, "http://example.com", json={"key": "value2"})
        resp = ApiClient().get_cached_mapping("http://example.com")
        assert resp == {"key": "value1"}
        assert len(responses.calls) == 1

        # make sure normal get isn't impacted
        resp = ApiClient().get_mapping("http://example.com")
        assert resp == {"key": "value2"}
        assert len(responses.calls) == 2

    @responses.activate
    def test_get_cached_query_param(self) -> None:
        responses.add(responses.GET, "http://example.com?param=val", json={})
        responses.add(responses.GET, "http://example.com?param=different", json={})

        ApiClient().get_cached("http://example.com", params={"param": "val"})
        assert len(responses.calls) == 1

        ApiClient().get_cached("http://example.com", params={"param": "val"})
        assert len(responses.calls) == 1

        ApiClient().get_cached("http://example.com", params={"param": "different"})
        assert len(responses.calls) == 2

    @responses.activate
    def test_head_cached_query_param(self) -> None:
        responses.add(responses.HEAD, "http://example.com?param=val", json={})
        responses.add(responses.HEAD, "http://example.com?param=different", json={})

        ApiClient().head_cached("http://example.com", params={"param": "val"})
        assert len(responses.calls) == 1

        ApiClient().head_cached("http://example.com", params={"param": "val"})
        assert len(responses.calls) == 1

        ApiClient().head_cached("http://example.com", params={"param": "different"})
        assert len(responses.calls) == 2

    @responses.activate
    def test_get_and_head_cached(self) -> None:
        # Same URL, different HTTP method
        url = "http://example.com"
        responses.add(
            responses.GET,
            url,
            json={"key": "response-for-get"},
            adding_headers={"x-method": "GET"},
        )
        responses.add(
            responses.HEAD,
            url,
            json={},
            adding_headers={"x-method": "HEAD"},
        )

        resp = ApiClient().head_cached(url)
        assert resp.headers is not None
        assert resp.headers["x-method"] == "HEAD"
        assert len(responses.calls) == 1

        resp = ApiClient().head_cached(url)
        assert resp.headers is not None
        assert resp.headers["x-method"] == "HEAD"
        assert len(responses.calls) == 1

        raw_resp = ApiClient().get_cached(url, raw_response=True)
        assert raw_resp.headers is not None
        assert raw_resp.headers["x-method"] == "GET"
        assert raw_resp.json() == {"key": "response-for-get"}
        assert len(responses.calls) == 2

        raw_resp = ApiClient().get_cached(url, raw_response=True)
        assert raw_resp.headers is not None
        assert raw_resp.headers["x-method"] == "GET"
        assert raw_resp.json() == {"key": "response-for-get"}
        assert len(responses.calls) == 2

    @responses.activate
    def test_default_redirect_behaviour(self) -> None:
        destination_url = "http://example.com/destination"
        destination_status = 202
        destination_headers = {"Location": destination_url}

        responses.add(responses.GET, destination_url, status=destination_status, json={})
        responses.add(responses.DELETE, destination_url, status=destination_status, json={})

        responses.add(
            responses.GET, "http://example.com/1", status=301, headers=destination_headers
        )
        resp = ApiClient().get("http://example.com/1")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == destination_status

        # By default, non GET requests are not allowed to redirect
        responses.add(
            responses.DELETE,
            "http://example.com/2",
            status=301,
            headers=destination_headers,
            json={},
        )
        resp = ApiClient().delete("http://example.com/2")
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 301

        responses.add(
            responses.DELETE,
            "http://example.com/3",
            status=301,
            headers=destination_headers,
            json={},
        )
        resp = ApiClient().delete("http://example.com/3", allow_redirects=True)
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == destination_status

    def test_connection_error_handling(self) -> None:
        """
        Test handling of `ConnectionError`s raised by the `requests` library. (It's worth specifying
        because we also handle built-in `ConnectionError`s (specifically, `ConnectionResetError`s`).)
        """
        client = ApiClient()

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=ConnectionError("foo"),
            ):
                with pytest.raises(ApiHostError):
                    client.get("http://example.com")
                    assert track_response_data_spy.call_args.args[0] == "connection_error"

    def test_timeout_handling(self) -> None:
        """Test handling of `Timeout` errors"""
        client = ApiClient()

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=Timeout("foo"),
            ):
                with pytest.raises(ApiTimeoutError):
                    client.get("http://example.com")
                    assert track_response_data_spy.call_args.args[0] == "timeout"

    def test_http_error_handling_with_response(self) -> None:
        """
        Test handling of `HTTPError`s raised by the `requests` library. (It's worth specifying
        because we also handle `HTTPError`s (specifically, `InvalidChunkLength` errors) from `urllib3`.)
        """
        client = ApiClient()
        mock_error_response = Response()
        mock_error_response.status_code = 500

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=HTTPError("foo", response=mock_error_response),
            ):
                with pytest.raises(ApiError):
                    client.get("http://example.com")
                    assert track_response_data_spy.call_args.args[0] == 500

    def test_http_error_handling_without_response(self) -> None:
        """
        Test handling of `HTTPError`s raised by the `requests` library. (It's worth specifying
        because we also handle `HTTPError`s (specifically, `InvalidChunkLength` errors) from `urllib3`.)
        """
        client = ApiClient()

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=HTTPError("foo", response=None),
            ):
                with pytest.raises(ApiError):
                    client.get("http://example.com")
                    assert track_response_data_spy.call_args.args[0] == "unknown"

    def test_chained_connection_reset_error_handling(self) -> None:
        """Test handling of errors caused by `ConnectionResetError` errors"""
        client = ApiClient()

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            chained_error = ConnectionResetError(errno.ECONNRESET, "Connection reset by peer")
            caught_error = Exception(
                errno.ECONNRESET, 'ConnectionResetError(104, "Connection reset by peer")'
            )
            caught_error.__cause__ = chained_error

            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=caught_error,
            ):
                with pytest.raises(ApiConnectionResetError):
                    client.get("http://example.com")
                    assert track_response_data_spy.call_args.args[0] == "connection_reset_error"

    def test_chained_invalid_chunk_length_error_handling(self) -> None:
        """Test handling of errors caused by `InvalidChunkLength` errors"""
        client = ApiClient()
        mock_error_response = HTTPResponse()

        with mock.patch.object(
            client, "track_response_data", wraps=client.track_response_data
        ) as track_response_data_spy:
            chained_error = InvalidChunkLength(mock_error_response, b"")
            caught_error = Exception(
                "Connection broken: InvalidChunkLength(got length b'', 0 bytes read)"
            )
            caught_error.__cause__ = chained_error

            with mock.patch(
                "requests.sessions.Session.send",
                side_effect=caught_error,
            ):
                with pytest.raises(ApiError):
                    client.get("http://example.com")
                    assert (
                        track_response_data_spy.call_args.args[0]
                        == "Connection broken: invalid chunk length"
                    )

    @responses.activate
    def test_verify_ssl_handling(self) -> None:
        """
        Test handling of `verify_ssl` parameter when setting REQUESTS_CA_BUNDLE.
        """
        responses.add(responses.GET, "https://example.com", json={})

        requests_ca_bundle = "/some/path/to/certs"

        with mock.patch.dict(os.environ, {"REQUESTS_CA_BUNDLE": requests_ca_bundle}):
            client = ApiClient()
            with mock.patch(
                "requests.sessions.Session.send", wraps=Session().send
            ) as session_send_mock:
                client.get("https://example.com")
                session_send_mock.assert_called_once_with(
                    mock.ANY,
                    timeout=30,
                    allow_redirects=True,
                    proxies={},
                    stream=False,
                    verify=requests_ca_bundle,
                    cert=None,
                )

    @responses.activate
    def test_track_response_data_logs_github_request_id(self) -> None:
        responses.add(
            responses.GET,
            "http://example.com",
            json={},
            headers={"X-GitHub-Request-Id": "abc-123"},
        )

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            mock_logger.info.assert_called_once()
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert extra["github_request_id"] == "abc-123"

    @responses.activate
    def test_track_response_data_logs_organization_id_from_logging_context(self) -> None:
        responses.add(responses.GET, "http://example.com", json={})

        client = ApiClient(logging_context={"organization_id": 123})
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert extra["organization_id"] == "123"

    @responses.activate
    def test_track_response_data_logs_organization_id_from_org_id_logging_context(self) -> None:
        responses.add(responses.GET, "http://example.com", json={})

        client = ApiClient(logging_context={"org_id": 456})
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert extra["organization_id"] == "456"

    @responses.activate
    def test_track_response_data_logs_rate_limit_remaining(self) -> None:
        responses.add(
            responses.GET,
            "http://example.com",
            json={},
            headers={"X-RateLimit-Remaining": "42"},
        )

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert extra["rate_limit_remaining"] == "42"

    @responses.activate
    def test_track_response_data_logs_retry_after(self) -> None:
        responses.add(
            responses.GET,
            "http://example.com",
            json={},
            status=429,
            headers={"Retry-After": "60"},
        )

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            with pytest.raises(ApiError):
                client.get("http://example.com")
            extra = mock_logger.warning.call_args.kwargs["extra"]
            assert extra["retry_after"] == "60"

    @responses.activate
    def test_track_response_data_logs_all_response_headers(self) -> None:
        responses.add(
            responses.GET,
            "http://example.com",
            json={},
            headers={
                "X-GitHub-Request-Id": "req-456",
                "X-RateLimit-Remaining": "10",
                "Retry-After": "30",
            },
        )

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert extra["github_request_id"] == "req-456"
            assert extra["rate_limit_remaining"] == "10"
            assert extra["retry_after"] == "30"

    @responses.activate
    def test_track_response_data_omits_missing_headers(self) -> None:
        responses.add(responses.GET, "http://example.com", json={})

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            client.get("http://example.com")
            extra = mock_logger.info.call_args.kwargs["extra"]
            assert "github_request_id" not in extra
            assert "rate_limit_remaining" not in extra
            assert "retry_after" not in extra

    @responses.activate
    def test_track_response_data_logs_headers_on_error_response(self) -> None:
        responses.add(
            responses.GET,
            "http://example.com",
            json={},
            status=403,
            headers={"X-GitHub-Request-Id": "err-789"},
        )

        client = ApiClient()
        with mock.patch.object(client, "logger") as mock_logger:
            with pytest.raises(ApiError):
                client.get("http://example.com")
            extra = mock_logger.warning.call_args.kwargs["extra"]
            assert extra["github_request_id"] == "err-789"

    @responses.activate
    def test_parameters_passed_correctly(self) -> None:
        responses.add(responses.GET, "https://example.com", json={})
        client = ApiClient(verify_ssl=False)
        with mock.patch(
            "requests.sessions.Session.send", wraps=Session().send
        ) as session_send_mock:
            client.get("https://example.com", timeout=50, allow_redirects=False)
            session_send_mock.assert_called_once_with(
                mock.ANY,
                timeout=50,
                allow_redirects=False,
                proxies={},
                stream=False,
                verify=False,
                cert=None,
            )


AWS_TEST_ENCRYPT_KEY = Fernet.generate_key().decode()
AWS_TEST_EXPIRATION = datetime(2030, 1, 1, tzinfo=UTC)
AWS_TEST_ROLE_ARN = "arn:aws:iam::123456789012:role/sentry-seer/SentrySeer"
AWS_TEST_PRINCIPAL_ARN = "arn:aws:iam::987654321098:role/SeerWorkload"
AWS_TEST_EXTERNAL_ID = "11111111-1111-4111-8111-111111111111"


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
    template = build_cloudformation_template(AWS_TEST_PRINCIPAL_ARN, AWS_TEST_EXTERNAL_ID)
    assert template["Resources"]["SeerRole"]["Properties"]["Path"] == "/sentry-seer/"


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
        override_options({"aws-seer.principal-arn": AWS_TEST_PRINCIPAL_ARN}),
        override_settings(SEER_GHE_ENCRYPT_KEY=AWS_TEST_ENCRYPT_KEY),
    ):
        yield stubber
        stubber.assert_no_pending_responses()


@pytest.fixture
def aws_seer() -> Iterator[mock.Mock]:
    with mock.patch("sentry.integrations.aws.client.make_signed_seer_api_request") as seer:
        seer.return_value = mock.Mock(status=200, data=b'{"connection_status":"connected"}')
        yield seer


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
                "Expiration": AWS_TEST_EXPIRATION,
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


def _aws_decrypt(encrypted_session: str) -> dict[str, str]:
    return orjson.loads(Fernet(AWS_TEST_ENCRYPT_KEY.encode()).decrypt(encrypted_session.encode()))


def _aws_verify() -> AwsVerifyConnectionResult:
    return verify_aws_connection(
        AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1", organization_id=42
    )


def _aws_error(message: str) -> AwsVerifyConnectionResult:
    return {
        "connection_status": AWS_STATUS_ERROR,
        "error_detail": message,
        "verified_principal_arn": AWS_TEST_PRINCIPAL_ARN,
    }


def test_aws_session_policy_is_the_template_policy_and_nothing_else() -> None:
    template = build_cloudformation_template(AWS_TEST_PRINCIPAL_ARN, AWS_TEST_EXTERNAL_ID)
    actions = template["Resources"]["SeerRole"]["Properties"]["Policies"][0]["PolicyDocument"][
        "Statement"
    ][0]["Action"]
    assert orjson.loads(SEER_SESSION_POLICY)["Statement"] == [
        {"Effect": "Allow", "Action": actions, "Resource": "*"},
        {"Effect": "Deny", "NotAction": actions, "Resource": "*"},
    ]
    # STS rejects a longer inline session policy.
    assert len(SEER_SESSION_POLICY) <= 2048


def test_aws_connection_verifies_trust_here_and_telemetry_through_seer(
    aws_sts: Stubber, aws_seer: mock.Mock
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
    assert aws_seer.call_args.args[1] == "/v1/monitoring-providers/aws/verify-connection"
    assert aws_seer.call_args.kwargs["retries"] == 0
    assert aws_seer.call_args.kwargs["viewer_context"] == {"organization_id": 42}
    body = orjson.loads(aws_seer.call_args.kwargs["body"])
    assert body.keys() == {"region", "encrypted_session"}
    assert body["region"] == "us-east-1"
    # Seer receives a session, never the role or its external ID.
    assert _aws_decrypt(body["encrypted_session"]) == {
        "access_key_id": "ASIATEMPORARYEXAMPLE1",
        "secret_access_key": "synthetic-secret-key",
        "session_token": "synthetic-session-token",
        "expiration": AWS_TEST_EXPIRATION.isoformat(),
    }


def test_aws_connection_reports_a_role_that_cannot_be_assumed(
    aws_sts: Stubber, aws_seer: mock.Mock
) -> None:
    _aws_caller(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied", "private diagnostic")
    assert _aws_verify() == _aws_error(AWS_ROLE_ACCESS_MESSAGE)
    aws_seer.assert_not_called()


@pytest.mark.parametrize("accepts_missing_external_id", [True, False])
def test_aws_connection_requires_the_role_to_enforce_the_external_id(
    aws_sts: Stubber, aws_seer: mock.Mock, accepts_missing_external_id: bool
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    if not accepts_missing_external_id:
        aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_response("assume_role", {})
    assert _aws_verify() == _aws_error(AWS_EXTERNAL_ID_MESSAGE)
    aws_seer.assert_not_called()


@pytest.mark.parametrize("failed_call", ["get_caller_identity", "assume_role", "negative_check"])
def test_aws_throttling_proves_nothing_about_the_role(
    aws_sts: Stubber, aws_seer: mock.Mock, failed_call: str
) -> None:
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
    aws_seer.assert_not_called()


@pytest.mark.parametrize(
    "caller",
    [
        "arn:aws:iam::987654321098:user/SeerWorkload",
        "arn:aws:sts::111111111111:assumed-role/SeerWorkload/runtime",
        "arn:aws:sts::987654321098:assumed-role/WrongRole/runtime",
    ],
)
def test_aws_rejects_ambient_credentials_for_another_principal(
    aws_sts: Stubber, aws_seer: mock.Mock, caller: str
) -> None:
    _aws_caller(aws_sts, caller)
    with pytest.raises(IntegrationConfigurationError, match="not configured"):
        _aws_verify()
    with pytest.raises(IntegrationConfigurationError, match="not configured"):
        _aws_caller(aws_sts, caller)
        issue_seer_session(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    aws_seer.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"connection_status": "error"},
        {"connection_status": "error", "error_detail": "private diagnostic"},
        # A reachable Seer answering nonsense is a failed verification with the
        # generic fixed message; Seer's text never reaches the result.
        {},
    ],
)
def test_aws_connection_reports_failed_telemetry_read(
    aws_sts: Stubber, aws_seer: mock.Mock, payload: dict[str, str]
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_seer.return_value = mock.Mock(status=200, data=orjson.dumps(payload))
    assert _aws_verify() == _aws_error(AWS_VERIFICATION_MESSAGE)


@pytest.mark.parametrize("status,data", [(404, b""), (503, b""), (200, b"not json"), (200, b"[]")])
def test_aws_connection_fails_closed_for_unavailable_seer(
    aws_sts: Stubber, aws_seer: mock.Mock, status: int, data: bytes
) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_sts.add_client_error("assume_role", "AccessDenied")
    aws_seer.return_value = mock.Mock(status=status, data=data)
    with pytest.raises(IntegrationError, match=AWS_VERIFICATION_MESSAGE):
        _aws_verify()


@pytest.mark.parametrize(
    "missing",
    [{"aws-seer.principal-arn": ""}, {"SEER_GHE_ENCRYPT_KEY": ""}],
)
def test_aws_requires_sentry_workload_configuration(
    aws_sts: Stubber, aws_seer: mock.Mock, missing: dict[str, str]
) -> None:
    unset = (
        override_settings(**missing)
        if "SEER_GHE_ENCRYPT_KEY" in missing
        else (override_options(missing))
    )
    with unset:
        with pytest.raises(IntegrationConfigurationError, match="not configured"):
            _aws_verify()
        with pytest.raises(IntegrationConfigurationError, match="not configured"):
            issue_seer_session(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    aws_seer.assert_not_called()


def test_aws_issues_seer_an_encrypted_session(aws_sts: Stubber) -> None:
    _aws_caller(aws_sts)
    _aws_assume(aws_sts)
    session = issue_seer_session(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")
    assert session["expires"] == int(AWS_TEST_EXPIRATION.timestamp())
    assert _aws_decrypt(session["encrypted_session"])["session_token"] == "synthetic-session-token"


def test_aws_issues_no_session_once_the_role_refuses_sentry(aws_sts: Stubber) -> None:
    _aws_caller(aws_sts)
    aws_sts.add_client_error("assume_role", "AccessDenied")
    with pytest.raises(AwsRoleAccessError):
        issue_seer_session(AWS_TEST_ROLE_ARN, AWS_TEST_EXTERNAL_ID, "us-east-1")


def test_aws_cloudformation_provisions_scoped_machine_identity() -> None:
    template = build_cloudformation_template(AWS_TEST_PRINCIPAL_ARN, AWS_TEST_EXTERNAL_ID)
    role = template["Resources"]["SeerRole"]
    assert role["Type"] == "AWS::IAM::Role"
    properties = role["Properties"]
    assert properties["AssumeRolePolicyDocument"]["Statement"] == [
        {
            "Effect": "Allow",
            "Principal": {"AWS": AWS_TEST_PRINCIPAL_ARN},
            "Action": "sts:AssumeRole",
            "Condition": {"StringEquals": {"sts:ExternalId": AWS_TEST_EXTERNAL_ID}},
        }
    ]
    actions = properties["Policies"][0]["PolicyDocument"]["Statement"][0]["Action"]
    assert "logs:StartQuery" in actions
    assert "cloudwatch:GetMetricData" in actions
    assert not set(actions) & {"iam:*", "secretsmanager:GetSecretValue", "ssm:GetParameter", "*"}
    assert template["Outputs"]["RoleArn"]["Value"] == {"Fn::GetAtt": ["SeerRole", "Arn"]}
