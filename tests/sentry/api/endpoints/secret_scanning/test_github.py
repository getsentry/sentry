from unittest.mock import MagicMock, PropertyMock, patch

import pytest
import responses
import sentry_sdk
from django.core import mail
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpResponse
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from sentry_sdk.types import Event

from sentry.api.endpoints.secret_scanning.github import GITHUB_KEYS_URL, MAX_BODY_BYTES
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingStatus,
)
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.security.secret_scanning.findings import GITHUB_PARTNER
from sentry.service_accounts.models import ServiceAccount, ServiceAccountToken
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.service_accounts.tokens import stored_token_fields
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.helpers.secret_scanning import publish_keys
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.types.token import AuthTokenType
from sentry.utils import json
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

LIVE = {"secret-scanning.github.pipeline-enabled": True, "secret-scanning.github.dry-run": False}

# GitHub's sample delivery and the key list that verifies it, from
# https://docs.github.com/en/code-security/secret-scanning/secret-scanning-partner-program
GITHUB_KEY_ID = "bcb53661c06b4728e59d897fb6165d5c9cda0fd9cdf9d09ead458168deb7518c"
GITHUB_KEYS: list[dict[str, object]] = [
    {
        "key_identifier": "90a421169f0a406205f1563a953312f0be898d3c7b6c06b681aa86a874555f4a",
        "key": "-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE9MJJHnMfn2+H4xL4YaPDA4RpJqUq\nkCmRCBnYERxZanmcpzQSXs1X/AljlKkbJ8qpVIW4clayyef9gWhFbNHWAA==\n-----END PUBLIC KEY-----\n",
        "is_current": False,
    },
    {
        "key_identifier": GITHUB_KEY_ID,
        "key": "-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEYAGMWO8XgCamYKMJS6jc/qgvSlAd\nAjPuDPRcXU22YxgBrz+zoN19MzuRyW87qEt9/AmtoNP5GrobzUvQSyJFVw==\n-----END PUBLIC KEY-----\n",
        "is_current": True,
    },
]
SIGNED_PAYLOAD = b"""[{"source":"commit","token":"some_token","type":"some_type","url":"https://example.com/base-repo-url/"}]"""
SIGNATURE = "MEQCIQDaMKqrGnE27S0kgMrEK0eYBmyG0LeZismAEz/BgZyt7AIfXt9fErtRS4XaeSt/AO1RtBY66YcAdjxji410VQV4xg=="


@control_silo_test
class SecretScanningGitHubTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-github")

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def test_invalid_content_type(self) -> None:
        response = self.client.post(self.path, content_type="application/x-www-form-urlencoded")
        assert response.status_code == 400
        assert response.content == b'{"details":"invalid content type specified"}'

    def test_invalid_signature(self) -> None:
        response = self.client.post(self.path, content_type="application/json")
        assert response.status_code == 400
        assert response.content == b'{"details":"invalid signature"}'

    def post_signed(
        self,
        payload: bytes = SIGNED_PAYLOAD,
        key_id: str = GITHUB_KEY_ID,
        signature: str = SIGNATURE,
    ) -> HttpResponse:
        return self.client.post(
            self.path,
            data=payload,
            content_type="application/json",
            HTTP_GITHUB_PUBLIC_KEY_IDENTIFIER=key_id,
            HTTP_GITHUB_PUBLIC_KEY_SIGNATURE=signature,
        )

    @responses.activate
    def test_signed_delivery_is_accepted_and_the_key_list_is_fetched_once(self) -> None:
        publish_keys(GITHUB_KEYS_URL, *GITHUB_KEYS)

        with override_settings(
            SENTRY_GITHUB_LOGIN_CLIENT_ID="login-client-id", GITHUB_API_SECRET="client-secret"
        ):
            for _ in range(2):
                response = self.post_signed()
                assert response.status_code == 200
                assert json.loads(response.content)[0]["label"] == "false_positive"

        assert len(responses.calls) == 1
        assert responses.calls[0].request.headers["Authorization"] == (
            self.create_basic_auth_header("login-client-id", "client-secret").decode()
        )

    @responses.activate
    def test_signature_over_another_payload_is_a_400(self) -> None:
        publish_keys(GITHUB_KEYS_URL, *GITHUB_KEYS)

        response = self.post_signed(payload=b"[]")

        assert response.status_code == 400
        assert response.content == b'{"details":"invalid signature"}'

    @responses.activate
    def test_unknown_key_ids_share_one_key_list_fetch(self) -> None:
        publish_keys(GITHUB_KEYS_URL, *GITHUB_KEYS)

        statuses = [self.post_signed(key_id=f"unknown-{i}").status_code for i in range(5)]

        # The first is checked against a fresh key list. The rest can't be
        # checked until the key list may be fetched again.
        assert statuses == [400, 503, 503, 503, 503]
        assert len(responses.calls) == 1
        # A delivery signed with a listed key is still accepted meanwhile.
        assert self.post_signed().status_code == 200
        assert len(responses.calls) == 1

    @responses.activate
    def test_key_list_fetch_failure_is_a_503(self) -> None:
        responses.add(
            responses.GET, GITHUB_KEYS_URL, json={"message": "API rate limit exceeded"}, status=403
        )

        response = self.post_signed()

        assert response.status_code == 503
        assert response.content == b'{"details":"signature keys unavailable"}'

    @responses.activate
    def test_missing_signature_header_is_a_400_without_reading_the_body(self) -> None:
        with patch("django.http.request.HttpRequest.body", new_callable=PropertyMock) as body:
            assert self.post_signed(key_id="").status_code == 400
            assert self.post_signed(signature="").status_code == 400
        assert not body.called
        assert not responses.calls

    def test_body_over_the_size_limit_is_a_413(self) -> None:
        too_big = b"[" + b" " * MAX_BODY_BYTES + b"]"
        for verify in (True, False):
            with (
                override_options({"secret-scanning.github.enable-signature-verification": verify}),
                patch("django.http.request.HttpRequest.body", new_callable=PropertyMock) as body,
            ):
                assert self.post_signed(payload=too_big).status_code == 413
            assert not body.called

    @override_options({"secret-scanning.github.enable-signature-verification": False})
    def test_false_positive(self) -> None:
        payload = [
            {
                "source": "commit",
                "token": "some_token",
                "type": "some_type",
                "url": "https://example.com/base-repo-url/",
            }
        ]
        response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        assert (
            response.content
            == b'[{"token_hash":"9a45520a1213f15016d2d768b5fb3d904492a44ee274b44d4de8803e00fb536a","token_type":"some_type","label":"false_positive"}]'
        )

    @override_options({"secret-scanning.github.enable-signature-verification": False})
    def test_false_positive_deactivated_personal_token(self) -> None:
        user = self.create_user()
        token = ApiToken.objects.create(user=user, name="test personal token", scope_list=[])

        # revoke token
        token.delete()

        payload = [
            {
                "source": "commit",
                "token": str(token),
                "type": "sentry_personal_token",
                "url": "https://example.com/base-repo-url/",
            }
        ]

        with self.tasks():
            response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        expected = [
            {
                "token_hash": hash_token(str(token)),
                "token_type": "sentry_personal_token",
                "label": "false_positive",
            }
        ]
        assert json.loads(response.content.decode("utf-8")) == expected

        assert len(mail.outbox) == 0

    @override_options({"secret-scanning.github.enable-signature-verification": False})
    def test_false_positive_deactivated_org_token(self) -> None:
        token_str = generate_token("test-org", "https://test-region.sentry.io")
        hash_digest = hash_token(token_str)
        token = OrgAuthToken.objects.create(
            organization_id=self.organization.id,
            name="test org token",
            scope_list=["org:ci"],
            token_hashed=hash_digest,
        )

        # revoke token
        token.update(date_deactivated=timezone.now())

        payload = [
            {
                "source": "commit",
                "token": token_str,
                "type": "sentry_organization_token",
                "url": "https://example.com/base-repo-url/",
            }
        ]

        with self.tasks():
            response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        expected = [
            {
                "token_hash": hash_digest,
                "token_type": "sentry_organization_token",
                "label": "false_positive",
            }
        ]
        assert json.loads(response.content.decode("utf-8")) == expected

        assert len(mail.outbox) == 0

    @override_options(
        {
            "secret-scanning.github.enable-signature-verification": False,
        }
    )
    @patch("sentry.api.endpoints.secret_scanning.github.logger")
    def test_true_positive_personal_token(self, mock_logger: MagicMock) -> None:
        user = self.create_user(email="test@example.com")
        token = ApiToken.objects.create(user=user, name="test personal token", scope_list=[])
        hash_digest = hash_token(token.token)

        payload = [
            {
                "source": "commit",
                "token": str(token.token),
                "type": "sentry_personal_token",
                "url": "https://example.com/base-repo-url/",
            }
        ]

        with self.tasks():
            response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        expected = [
            {
                "token_hash": hash_digest,
                "token_type": "sentry_personal_token",
                "label": "true_positive",
            }
        ]
        assert json.loads(response.content.decode("utf-8")) == expected

        extra = {
            "exposed_source": "commit",
            "exposed_url": "https://example.com/base-repo-url/",
            "token_type": AuthTokenType.USER,
        }
        mock_logger.info.assert_called_with("found an exposed auth token", extra=extra)

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]
        assert mail.outbox[0].subject == "[Sentry]Action Required: Personal Token Exposed"
        assert (
            "Your Sentry Personal Token was found publicly on the internet" in mail.outbox[0].body
        )
        assert "http://testserver/settings/account/api/auth-tokens" in mail.outbox[0].body
        assert "test personal token" in mail.outbox[0].body
        assert str(token.hashed_token) in mail.outbox[0].body

    @override_options(
        {
            "secret-scanning.github.enable-signature-verification": False,
        }
    )
    @patch("sentry.api.endpoints.secret_scanning.github.logger")
    def test_true_positive_org_token(self, mock_logger: MagicMock) -> None:
        self.user.email = "org-owner@example.com"
        self.user.save()

        token_str = generate_token("test-org", "https://test-region.sentry.io")
        hash_digest = hash_token(token_str)
        token = OrgAuthToken.objects.create(
            organization_id=self.organization.id,
            name="test org token",
            scope_list=["org:ci"],
            token_hashed=hash_digest,
        )

        payload = [
            {
                "source": "commit",
                "token": token_str,
                "type": "sentry_organization_token",
                "url": "https://example.com/base-repo-url/",
            }
        ]

        with self.tasks():
            response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        expected = [
            {
                "token_hash": hash_digest,
                "token_type": "sentry_organization_token",
                "label": "true_positive",
            }
        ]
        assert json.loads(response.content.decode("utf-8")) == expected

        extra = {
            "exposed_source": "commit",
            "exposed_url": "https://example.com/base-repo-url/",
            "token_type": AuthTokenType.ORG,
        }
        mock_logger.info.assert_called_with("found an exposed auth token", extra=extra)

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [self.user.email]
        assert mail.outbox[0].subject == "[Sentry]Action Required: Organization Token Exposed"
        assert (
            "Your Sentry Organization Token was found publicly on the internet"
            in mail.outbox[0].body
        )
        assert "http://baz.testserver/settings/auth-tokens/" in mail.outbox[0].body
        assert "test org token" in mail.outbox[0].body
        assert token.token_hashed in mail.outbox[0].body


@control_silo_test
class SecretScanningGitHubServiceAccountTokenTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-github")

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(
            override_options({"secret-scanning.github.enable-signature-verification": False})
        )
        self.user.email = "org-owner@example.com"
        self.user.save()
        self.token_str = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        self.stored = stored_token_fields(self.token_str)
        service_account = ServiceAccount.objects.create(
            organization_id=self.organization.id, name="ci", scope_list=["project:read"]
        )
        self.token = ServiceAccountToken.objects.create(
            service_account=service_account,
            organization_id=self.organization.id,
            name="deploys",
            token_hashed=self.stored.token_hashed,
            token_last_characters=self.stored.token_last_characters,
            scope_list=["project:read"],
        )

    def post_alert(self, token_str: str) -> list[dict[str, str]]:
        payload = [
            {
                "source": "commit",
                "token": token_str,
                "type": "sentry_service_account_token",
                "url": "https://example.com/base-repo-url/",
            }
        ]
        with self.tasks():
            response = self.client.post(self.path, content_type="application/json", data=payload)
        assert response.status_code == 200
        return json.loads(response.content.decode("utf-8"))

    @patch("sentry.api.endpoints.secret_scanning.github.logger")
    def test_true_positive_notifies_org_owners(self, mock_logger: MagicMock) -> None:
        assert self.post_alert(self.token_str) == [
            {
                "token_hash": self.stored.token_hashed,
                "token_type": "sentry_service_account_token",
                "label": "true_positive",
            }
        ]
        mock_logger.info.assert_called_with(
            "found an exposed auth token",
            extra={
                "exposed_source": "commit",
                "exposed_url": "https://example.com/base-repo-url/",
                "token_type": AuthTokenType.SERVICE_ACCOUNT,
            },
        )

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [self.user.email]
        assert mail.outbox[0].subject == "[Sentry]Action Required: Service Account Token Exposed"
        assert "deploys" in mail.outbox[0].body
        assert f"sntrym_...{self.stored.token_last_characters}" in mail.outbox[0].body
        assert (
            f"http://{self.organization.slug}.testserver/settings/service-accounts/"
            in mail.outbox[0].body
        )
        assert self.token_str not in mail.outbox[0].body

        self.token.refresh_from_db()
        assert self.token.date_deactivated is None

    def test_true_positive_oauth_refresh_token(self) -> None:
        refresh_token = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        self.token.update(
            application=self.create_api_application(),
            refresh_token_hashed=hash_token(refresh_token),
        )

        assert self.post_alert(refresh_token) == [
            {
                "token_hash": hash_token(refresh_token),
                "token_type": "sentry_service_account_token",
                "label": "true_positive",
            }
        ]
        assert len(mail.outbox) == 1

    @override_options(LIVE)
    def test_live_pipeline_revokes_from_an_oauth_refresh_token(self) -> None:
        refresh_token = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        self.token.update(
            application=self.create_api_application(),
            refresh_token_hashed=hash_token(refresh_token),
        )

        with self.tasks(), outbox_runner():
            response = self.post_alert(refresh_token)

        assert response == [
            {
                "token_hash": hash_token(refresh_token),
                "token_type": "sentry_service_account_token",
                "label": "true_positive",
            }
        ]
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None

    def test_false_positive_revoked_token(self) -> None:
        self.token.update(date_deactivated=timezone.now())

        assert self.post_alert(self.token_str) == [
            {
                "token_hash": self.stored.token_hashed,
                "token_type": "sentry_service_account_token",
                "label": "false_positive",
            }
        ]
        assert len(mail.outbox) == 0

    def test_false_positive_unknown_token(self) -> None:
        unknown = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )

        assert self.post_alert(unknown) == [
            {
                "token_hash": hash_token(unknown),
                "token_type": "sentry_service_account_token",
                "label": "false_positive",
            }
        ]
        assert len(mail.outbox) == 0


@control_silo_test
class SecretScanningGitHubPipelineTest(TestCase):
    """Convergence onto the shared revocation pipeline, behind options."""

    path = reverse("sentry-api-0-secret-scanning-github")

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(
            override_options({"secret-scanning.github.enable-signature-verification": False})
        )
        self.user.email = "org-owner@example.com"
        self.user.save()
        self.token_str = generate_token("test-org", "https://test-region.sentry.io")
        self.token = OrgAuthToken.objects.create(
            organization_id=self.organization.id,
            name="test org token",
            scope_list=["org:ci"],
            token_hashed=hash_token(self.token_str),
            token_last_characters=self.token_str[-4:],
        )

    def alert(
        self, token_str: str, token_type: str = "sentry_organization_token"
    ) -> dict[str, str]:
        return {
            "source": "commit",
            "token": token_str,
            "type": token_type,
            "url": "https://example.com/base-repo-url/",
        }

    def post(self, *alerts: dict[str, str]) -> HttpResponse:
        with self.tasks(), outbox_runner():
            return self.client.post(self.path, content_type="application/json", data=list(alerts))

    def labels(self, response: HttpResponse) -> list[str]:
        assert response.status_code == 200
        return [entry["label"] for entry in json.loads(response.content.decode())]

    def test_pipeline_off_records_nothing(self) -> None:
        response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["true_positive"]
        assert len(mail.outbox) == 1
        assert not ExposedTokenPartnerFinding.objects.exists()

    @override_options({"secret-scanning.github.pipeline-enabled": True})
    def test_dry_run_records_a_finding_and_still_emails(self) -> None:
        response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["true_positive"]
        assert len(mail.outbox) == 1
        assert "Action Required" in mail.outbox[0].subject

        finding = ExposedTokenPartnerFinding.objects.get(partner=GITHUB_PARTNER)
        assert finding.status == PartnerFindingStatus.PENDING
        self.token.refresh_from_db()
        assert self.token.date_deactivated is None
        assert not ExposedTokenRevocation.objects.exists()

    @override_options(LIVE)
    def test_live_pipeline_revokes_and_skips_the_email(self) -> None:
        response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["true_positive"]
        # The pipeline sends its own notice later, from the sweeper.
        assert len(mail.outbox) == 0
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None
        assert ExposedTokenRevocation.objects.get().reference.startswith("partner:github:")

    @override_options(LIVE)
    def test_live_pipeline_revokes_a_personal_token(self) -> None:
        token = ApiToken.objects.create(user=self.user, name="test user token", scope_list=[])

        response = self.post(self.alert(str(token.token), "sentry_personal_token"))

        assert self.labels(response) == ["true_positive"]
        assert len(mail.outbox) == 0
        assert ExposedTokenRevocation.objects.get().reference.startswith("partner:github:")

    @override_options(LIVE)
    @patch("sentry.api.endpoints.secret_scanning.github.metrics.incr")
    def test_live_pipeline_still_emails_for_a_token_it_does_not_recognize(
        self, mock_incr: MagicMock
    ) -> None:
        # A live personal token whose shape the pipeline would drop.
        token_str = "an-oddly-shaped-legacy-token"
        token = ApiToken.objects.create(user=self.user, name="old token", scope_list=[])
        token.update(hashed_token=hash_token(token_str))

        response = self.post(self.alert(token_str, "sentry_user_auth_token"))

        assert self.labels(response) == ["true_positive"]
        assert len(mail.outbox) == 1
        assert not ExposedTokenPartnerFinding.objects.exists()
        mock_incr.assert_any_call(
            "secret-scanning.github.unrecognized-token",
            tags={"token_type": "sntryu_"},
            sample_rate=1.0,
        )

    @override_options(LIVE)
    def test_live_pipeline_emails_only_for_the_token_it_does_not_recognize(self) -> None:
        odd_token_str = "an-oddly-shaped-legacy-token"
        odd_token = ApiToken.objects.create(user=self.user, name="old token", scope_list=[])
        odd_token.update(hashed_token=hash_token(odd_token_str))

        response = self.post(
            self.alert(self.token_str), self.alert(odd_token_str, "sentry_user_auth_token")
        )

        assert self.labels(response) == ["true_positive", "true_positive"]
        assert len(mail.outbox) == 1
        assert "Personal Token" in mail.outbox[0].subject
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None

    @override_options(LIVE)
    def test_live_pipeline_revokes_nothing_for_a_deactivated_token(self) -> None:
        self.token.update(date_deactivated=timezone.now())

        response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["false_positive"]
        assert len(mail.outbox) == 0
        assert not ExposedTokenRevocation.objects.exists()
        assert ExposedTokenPartnerFinding.objects.get().status == PartnerFindingStatus.PROCESSED

    @override_options(LIVE)
    def test_live_pipeline_emails_for_a_finding_it_already_processed(self) -> None:
        # The pipeline is done with the first finding and its token is still
        # live, so a repeat report falls back to the endpoint's email, even next
        # to a new finding the pipeline does take.
        new_token = ApiToken.objects.create(user=self.user, name="new token", scope_list=[])
        with patch("sentry.api.endpoints.secret_scanning.github.queue_findings"):
            self.post(self.alert(self.token_str))
            assert len(mail.outbox) == 0
            ExposedTokenPartnerFinding.objects.update(status=PartnerFindingStatus.PROCESSED)
            response = self.post(
                self.alert(self.token_str),
                self.alert(str(new_token.token), "sentry_personal_token"),
            )

        assert self.labels(response) == ["true_positive", "true_positive"]
        assert len(mail.outbox) == 1
        assert "Organization Token" in mail.outbox[0].subject

    @override_options(LIVE)
    def test_unsupported_token_type_is_still_a_501_and_not_recorded(self) -> None:
        response = self.post(self.alert(f"{AuthTokenType.INTEGRATION}abc123", "sentry_integration"))

        assert response.status_code == 501
        assert not ExposedTokenPartnerFinding.objects.exists()

    @override_options(LIVE)
    def test_a_501_batch_still_hands_its_other_tokens_to_the_pipeline(self) -> None:
        response = self.post(
            self.alert(self.token_str),
            self.alert(f"{AuthTokenType.INTEGRATION}abc123", "sentry_integration"),
        )

        assert response.status_code == 501
        assert ExposedTokenPartnerFinding.objects.count() == 1
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None

    @override_options(LIVE)
    def test_live_pipeline_emails_when_the_finding_cannot_be_saved(self) -> None:
        with patch(
            "sentry.api.endpoints.secret_scanning.github.save_findings", side_effect=DatabaseError
        ):
            response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["true_positive"]
        assert len(mail.outbox) == 1
        self.token.refresh_from_db()
        assert self.token.date_deactivated is None

    @override_options(LIVE)
    def test_findings_are_still_queued_when_labelling_fails(self) -> None:
        malformed = self.alert(self.token_str)
        del malformed["type"]

        with pytest.raises(KeyError):
            self.post(malformed)

        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None

    @override_options(LIVE)
    def test_a_queue_failure_leaves_the_response_intact(self) -> None:
        with patch(
            "sentry.api.endpoints.secret_scanning.github.queue_findings", side_effect=RuntimeError
        ):
            response = self.post(self.alert(self.token_str))

        assert self.labels(response) == ["true_positive"]
        assert ExposedTokenPartnerFinding.objects.count() == 1

    @override_options(LIVE)
    def test_a_padded_token_is_labelled_as_before_and_not_recorded(self) -> None:
        response = self.post(self.alert(f"{self.token_str}\n"))

        assert self.labels(response) == ["false_positive"]
        assert not ExposedTokenPartnerFinding.objects.exists()
        self.token.refresh_from_db()
        assert self.token.date_deactivated is None

    @override_options(LIVE)
    def test_events_drop_request_body_and_frame_variables(self) -> None:
        processed: list[Event | None] = []

        def capture(*args: object) -> list[int]:
            frame = {"function": "post", "vars": {"token": self.token_str}}
            event: Event = {
                "request": {"data": [{"token": self.token_str}]},
                "exception": {"values": [{"type": "Error", "stacktrace": {"frames": [frame]}}]},
            }
            processed.append(sentry_sdk.get_current_scope().run_event_processors(event, {}))
            raise DatabaseError

        with patch("sentry.api.endpoints.secret_scanning.github.save_findings", capture):
            assert self.post(self.alert(self.token_str)).status_code == 200

        (event,) = processed
        assert event is not None
        assert self.token_str not in repr(event)
