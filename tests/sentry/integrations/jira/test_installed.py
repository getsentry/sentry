from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from unittest.mock import MagicMock, patch

import jwt
import responses
from jwt import DecodeError, ExpiredSignatureError, InvalidSignatureError
from rest_framework import status

from sentry.constants import ObjectStatus
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.jira_connect_client_key import JiraConnectClientKey
from sentry.integrations.project_management.metrics import ProjectManagementFailuresReason
from sentry.integrations.types import EventLifecycleOutcome
from sentry.integrations.utils.atlassian_connect import (
    AtlassianConnectValidationError,
    get_query_hash,
)
from sentry.testutils.asserts import (
    assert_count_of_metric,
    assert_failure_metric,
    assert_halt_metric,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test
from sentry.utils.http import absolute_uri
from tests.sentry.utils.test_jwt import FUTURE_EXPIRATION, RS256_KEY, RS256_PUB_KEY


@control_silo_test
class JiraInstalledTest(APITestCase):
    endpoint = "sentry-extensions-jira-installed"
    method = "post"
    external_id = "it2may+cody"
    kid = "cudi"
    shared_secret = "garden"
    path = "/extensions/jira/installed/"

    def _jwt_token(
        self,
        jira_signing_algorithm: str,
        data: str,
        headers: Mapping[str, Any] | None = None,
        expiration: int | None = FUTURE_EXPIRATION,
    ) -> str:
        claims: dict[str, str | int] = {
            "iss": self.external_id,
            "aud": absolute_uri(),
            "qsh": get_query_hash(self.path, method="POST", query_params={}),
        }
        if expiration is not None:
            claims["exp"] = expiration
        return jwt.encode(
            claims,
            data,
            algorithm=jira_signing_algorithm,
            headers={**(headers or {}), "alg": jira_signing_algorithm},
        )

    def jwt_token_cdn(self) -> str:
        return self._jwt_token("RS256", RS256_KEY, headers={"kid": self.kid})

    def body(self, client_key: str | None = None) -> Mapping[str, Any]:
        return {
            "clientKey": client_key if client_key is not None else self.external_id,
            "oauthClientId": "EFG",
            "publicKey": "yourCar",
            "sharedSecret": self.shared_secret,
            "baseUrl": "https://sentry.io.org.xyz.online.dev.sentry.io",
        }

    def add_response(self) -> None:
        responses.add(
            responses.GET,
            f"https://connect-install-keys.atlassian.com/{self.kid}",
            body=RS256_PUB_KEY,
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_missing_body(self, mock_record_failure: MagicMock) -> None:
        self.get_error_response(
            extra_headers=dict(HTTP_AUTHORIZATION="JWT anexampletoken"),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        mock_record_failure.assert_called_with(
            ProjectManagementFailuresReason.INSTALLATION_STATE_MISSING
        )

    def test_missing_token(self) -> None:
        self.get_error_response(**self.body(), status_code=status.HTTP_409_CONFLICT)

    def test_invalid_token(self) -> None:
        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="invalid"),
            status_code=status.HTTP_409_CONFLICT,
        )

    @patch(
        "sentry.integrations.jira.webhooks.installed.authenticate_asymmetric_jwt",
        side_effect=AtlassianConnectValidationError(),
    )
    @responses.activate
    def test_no_claims(self, mock_authenticate_asymmetric_jwt: MagicMock) -> None:
        self.add_response()

        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_409_CONFLICT,
        )

    @patch(
        "sentry.integrations.jira.webhooks.installed.authenticate_asymmetric_jwt",
        side_effect=ExpiredSignatureError(),
    )
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_expired_signature(
        self, mock_record_event: MagicMock, mock_authenticate_asymmetric_jwt: MagicMock
    ) -> None:
        self.add_response()

        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (failure) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.FAILURE, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_failure_metric(
            mock_record_event,
            ExpiredSignatureError(),
        )

    @patch(
        "sentry.integrations.jira.webhooks.installed.authenticate_asymmetric_jwt",
        side_effect=InvalidSignatureError(),
    )
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_invalid_signature(
        self, mock_record_event: MagicMock, mock_authenticate_asymmetric_jwt: MagicMock
    ) -> None:
        self.add_response()

        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (halt) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.HALTED, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_halt_metric(
            mock_record_event,
            "JWT contained invalid signature",
        )

    @patch(
        "sentry.integrations.jira.webhooks.installed.authenticate_asymmetric_jwt",
        side_effect=DecodeError(),
    )
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_decode_error(
        self, mock_record_event: MagicMock, mock_authenticate_asymmetric_jwt: MagicMock
    ) -> None:
        self.add_response()

        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (halt) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.HALTED, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_halt_metric(
            mock_record_event,
            "Could not decode JWT token",
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_rejects_non_rs256_algorithm(self, mock_record_event: MagicMock) -> None:
        """
        Test an algorithm-confusion attack: the token carries a valid key id (kid) but is
        signed with a symmetric algorithm (HS256) rather than RS256. since authenticate_asymmetric_jwt
        only allows RS256 the token is rejected with a clean 400 halt rather than a 500
        """
        self.add_response()

        token = self._jwt_token("HS256", "attacker-secret", headers={"kid": self.kid})
        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + token),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        assert not Integration.objects.filter(
            provider="jira", external_id=self.external_id
        ).exists()
        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (halt) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.HALTED, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_halt_metric(
            mock_record_event,
            "JWT signed with unexpected algorithm",
        )

    @patch("sentry_sdk.set_tag")
    @responses.activate
    def test_with_key_id(self, mock_set_tag: MagicMock) -> None:
        self.add_response()

        self.get_success_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
        )
        integration = Integration.objects.get(provider="jira", external_id=self.external_id)

        mock_set_tag.assert_any_call("integration_id", integration.id)
        assert integration.status == ObjectStatus.ACTIVE

    @responses.activate
    def test_reinstall_merges_metadata(self) -> None:
        self.add_response()
        integration = self.create_provider_integration(
            provider="jira",
            external_id=self.external_id,
            metadata={"shared_secret": "old-secret", "icon": "https://example.com/icon.png"},
        )

        self.get_success_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
        )

        integration.refresh_from_db()
        assert integration.metadata["shared_secret"] == self.shared_secret
        assert integration.metadata["icon"] == "https://example.com/icon.png"

    @responses.activate
    def test_reinstall_updates_integration_rekeyed_to_cloud_id(self) -> None:
        self.add_response()
        integration = self.create_provider_integration(
            provider="jira", external_id="cloud-id", metadata={"shared_secret": "old-secret"}
        )
        self.create_jira_connect_client_key(integration=integration, client_key=self.external_id)

        self.get_success_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
        )

        assert list(Integration.objects.filter(provider="jira")) == [integration]
        integration.refresh_from_db()
        assert integration.external_id == "cloud-id"
        assert integration.metadata["shared_secret"] == self.shared_secret

    @responses.activate
    def test_reinstall_during_rekey_uses_the_new_key(self) -> None:
        self.add_response()
        integration = self.create_provider_integration(
            provider="jira", external_id=self.external_id, metadata={}
        )
        stale = Integration.objects.get(id=integration.id)
        # The rekey job commits after the webhook's lookup returned the clientKey-keyed row.
        integration.update(external_id="cloud-id")
        self.create_jira_connect_client_key(integration=integration, client_key=self.external_id)

        with patch(
            "sentry.integrations.jira.webhooks.installed.get_jira_integration_by_client_key",
            return_value=stale,
        ):
            self.get_success_response(
                **self.body(),
                extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            )

        assert list(Integration.objects.filter(provider="jira")) == [integration]
        assert (
            JiraConnectClientKey.objects.get(client_key=self.external_id).integration == integration
        )

    @responses.activate
    def test_records_client_key(self) -> None:
        self.add_response()

        self.get_success_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
        )

        integration = Integration.objects.get(provider="jira", external_id=self.external_id)
        assert (
            JiraConnectClientKey.objects.get(client_key=self.external_id).integration == integration
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_missing_expiration(self, mock_record_event: MagicMock) -> None:
        self.add_response()

        token = self._jwt_token("RS256", RS256_KEY, headers={"kid": self.kid}, expiration=None)
        self.get_error_response(
            **self.body(),
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + token),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        assert_halt_metric(mock_record_event, "JWT is missing required claim")

    @responses.activate
    def test_ignores_unsigned_client_key(self) -> None:
        self.add_response()
        # The token is for this site and the body's external_id matches it, but the body
        # names another site's clientKey, which the token doesn't vouch for.
        body = {
            **self.body(client_key="some-other-tenant"),
            "external_id": self.external_id,
            "metadata": {
                "shared_secret": self.shared_secret,
                "base_url": "https://example.atlassian.net",
            },
        }

        self.get_success_response(
            **body, extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn())
        )

        assert not JiraConnectClientKey.objects.filter(client_key="some-other-tenant").exists()

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_rejects_when_jwt_iss_does_not_match_client_key(
        self, mock_record_event: MagicMock
    ) -> None:
        self.add_response()

        # JWT is signed by tenant `it2may+cody` (self.external_id) but the body
        # carries a different tenant in clientKey. build_integration falls back
        # to clientKey for external_id, so rejecting on iss != clientKey prevents
        # persisting a row keyed by an unsigned tenant.
        body = dict(self.body(client_key="some-other-tenant"))
        self.get_error_response(
            **body,
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        assert not Integration.objects.filter(
            provider="jira", external_id="some-other-tenant"
        ).exists()
        assert_halt_metric(mock_record_event, "JWT iss does not match clientKey")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_rejects_when_top_level_external_id_does_not_match_jwt_iss(
        self, mock_record_event: MagicMock
    ) -> None:
        self.add_response()

        # JWT is signed by tenant `it2may+cody` (self.external_id) and clientKey
        # matches it, but the body injects a top-level external_id + metadata for
        # a different tenant. build_integration prefers that top-level pair (the
        # shape the API pipeline binds), so the issuer check must validate
        # against it rather than clientKey — otherwise a valid token for one
        # tenant could persist a row keyed to another tenant.
        body = dict(self.body())
        body["external_id"] = "some-other-tenant"
        body["metadata"] = {"base_url": "https://attacker.example"}
        self.get_error_response(
            **body,
            extra_headers=dict(HTTP_AUTHORIZATION="JWT " + self.jwt_token_cdn()),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        assert not Integration.objects.filter(
            provider="jira", external_id="some-other-tenant"
        ).exists()
        assert_halt_metric(mock_record_event, "JWT iss does not match clientKey")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_without_key_id(self, mock_record_event: MagicMock) -> None:
        self.get_error_response(
            **self.body(),
            extra_headers=dict(
                HTTP_AUTHORIZATION="JWT " + self._jwt_token("RS256", RS256_KEY, headers={})
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (halt) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.HALTED, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_halt_metric(
            mock_record_event,
            "Missing key_id (kid)",
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_with_invalid_key_id(self, mock_record_event: MagicMock) -> None:
        responses.add(
            responses.GET,
            "https://connect-install-keys.atlassian.com/fake-kid",
            body=b"Not Found",
            status=404,
        )

        self.get_error_response(
            **self.body(),
            extra_headers=dict(
                HTTP_AUTHORIZATION="JWT "
                + self._jwt_token("RS256", RS256_KEY, headers={"kid": "fake-kid"})
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

        # SLO metric asserts
        # ENSURE_CONTROL_SILO (success) -> VERIFY_INSTALLATION (halt) -> GET_CONTROL_RESPONSE (success)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.STARTED, 3)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.HALTED, 1)
        assert_count_of_metric(mock_record_event, EventLifecycleOutcome.SUCCESS, 2)
        assert_halt_metric(
            mock_record_event,
            "JWT contained invalid key_id (kid)",
        )
