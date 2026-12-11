from unittest.mock import MagicMock, patch

from django.core import mail
from django.urls import reverse
from django.utils import timezone

from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.service_accounts.models import ServiceAccount, ServiceAccountToken
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.service_accounts.tokens import stored_token_fields
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.silo import control_silo_test
from sentry.types.token import AuthTokenType
from sentry.utils import json
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token


@control_silo_test
class SecretScanningGitHubTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-github")

    def test_invalid_content_type(self) -> None:
        response = self.client.post(self.path, content_type="application/x-www-form-urlencoded")
        assert response.status_code == 400
        assert response.content == b'{"details":"invalid content type specified"}'

    def test_invalid_signature(self) -> None:
        response = self.client.post(self.path, content_type="application/json")
        assert response.status_code == 400
        assert response.content == b'{"details":"invalid signature"}'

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
            "hashed_token": token.hashed_token,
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
            "hashed_token": token.token_hashed,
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
@override_options({"secret-scanning.github.enable-signature-verification": False})
class SecretScanningGitHubServiceAccountTokenTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-github")

    def setUp(self) -> None:
        super().setUp()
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
                "hashed_token": self.stored.token_hashed,
                "token_type": AuthTokenType.SERVICE_ACCOUNT,
            },
        )

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [self.user.email]
        assert mail.outbox[0].subject == "[Sentry]Action Required: Service Account Token Exposed"
        assert "deploys" in mail.outbox[0].body
        assert f"sntrym_...{self.stored.token_last_characters}" in mail.outbox[0].body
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
