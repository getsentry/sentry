from datetime import UTC, datetime, timedelta
from uuid import uuid4

from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response

from sentry.constants import SentryAppInstallationStatus, SentryAppStatus
from sentry.models.apiapplication import ApiApplication
from sentry.models.apigrant import ApiGrant
from sentry.models.apitoken import ApiToken
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.token_exchange.util import GrantTypes
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.testutils.skips import requires_snuba
from sentry.utils import jwt

pytestmark = [requires_snuba]


@control_silo_test
class TestSentryAppAuthorizations(APITestCase):
    endpoint = "sentry-api-0-sentry-app-installation-authorizations"
    method = "post"

    def setUp(self) -> None:
        self.sentry_app = self.create_sentry_app(
            name="nulldb",
            organization=self.create_organization(),
            scopes=["org:read"],
            webhook_url="http://example.com",
        )

        self.other_sentry_app = self.create_sentry_app(
            name="slowdb",
            organization=self.create_organization(),
            scopes=[],
            webhook_url="http://example.com",
        )

        self.install = self.create_sentry_app_installation(
            organization=self.organization,
            slug="nulldb",
            user=self.user,
            prevent_token_exchange=True,
        )

        application = self.sentry_app.application
        assert application is not None
        assert application.client_secret is not None
        grant = self.install.api_grant
        assert grant is not None
        self.application = application
        self.client_secret = application.client_secret
        self.api_grant = grant

    def get_response(self, *args: int | str, **params: int | str) -> Response:
        """Overriding `get_response` with some default data."""
        return super().get_response(
            self.install.uuid,
            **{
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
                "grant_type": GrantTypes.AUTHORIZATION,
                "code": self.api_grant.code,
                **params,
            },
        )

    def test_exchanges_for_token_successfully(self) -> None:
        with freeze_time():
            expected_expires_at = timezone.now() + timedelta(hours=8)
            response = self.get_success_response()

        token = ApiToken.objects.get(application=self.sentry_app.application)

        assert response.data["scopes"] == self.sentry_app.scope_list
        assert response.data["token"] == token.token
        assert response.data["refreshToken"] == token.refresh_token
        assert response.data["expiresAt"] == expected_expires_at

    def test_exchange_for_token_missing_data(self) -> None:
        response = self.get_error_response(code=None)

        assert response.status_code == 400

        # This is rejected by the base `SentryAppAuthorizationBaseEndpoint`
        # class's authentication, so expect an unauthorized error.
        response = self.get_error_response(client_id=None)
        assert response.status_code == 401

    def test_rejects_authorization_for_deleting_app(self) -> None:
        self.sentry_app.update(status=SentryAppStatus.DELETION_IN_PROGRESS)
        assert self.application.is_active

        response = self.get_error_response(status_code=401)

        assert response.data["detail"] == "Integration is being deleted"
        assert ApiGrant.objects.filter(id=self.install.api_grant_id).exists()
        assert not ApiToken.objects.filter(application=self.sentry_app.application).exists()

    def test_rejects_authorization_for_deleting_installation(self) -> None:
        self.install.update(status=SentryAppInstallationStatus.PENDING_DELETION)
        assert self.application.is_active

        response = self.get_error_response(status_code=401)

        assert response.data["detail"] == "Installation is being deleted"
        assert ApiGrant.objects.filter(id=self.install.api_grant_id).exists()
        assert not ApiToken.objects.filter(application=self.sentry_app.application).exists()

    def test_rejects_refresh_for_deleting_app(self) -> None:
        initial_response = self.get_success_response()
        self.sentry_app.update(status=SentryAppStatus.DELETION_IN_PROGRESS)

        response = self.get_error_response(
            grant_type=GrantTypes.REFRESH,
            refresh_token=initial_response.data["refreshToken"],
            status_code=401,
        )

        assert response.data["detail"] == "Integration is being deleted"
        self._assert_token_unchanged(initial_response.data["id"])

    def test_rejects_refresh_for_deleting_installation(self) -> None:
        initial_response = self.get_success_response()
        self.install.update(status=SentryAppInstallationStatus.PENDING_DELETION)

        response = self.get_error_response(
            grant_type=GrantTypes.REFRESH,
            refresh_token=initial_response.data["refreshToken"],
            status_code=401,
        )

        assert response.data["detail"] == "Installation is being deleted"
        self._assert_token_unchanged(initial_response.data["id"])

    def test_rejects_client_secret_jwt_refresh_for_deleting_app(self) -> None:
        initial_response = self.get_success_response()
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)
        self.sentry_app.update(status=SentryAppStatus.DELETION_IN_PROGRESS)

        response = self.get_error_response(
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        assert response.data["detail"] == "Integration is being deleted"
        self._assert_token_unchanged(initial_response.data["id"])

    def test_rejects_client_secret_jwt_refresh_for_deleting_installation(self) -> None:
        initial_response = self.get_success_response()
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)
        self.install.update(status=SentryAppInstallationStatus.PENDING_DELETION)

        response = self.get_error_response(
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        assert response.data["detail"] == "Installation is being deleted"
        self._assert_token_unchanged(initial_response.data["id"])

    def _internal_authorization_response(self) -> Response:
        internal_app = self.create_internal_integration(organization=self.create_organization())
        internal_install = SentryAppInstallation.objects.get(
            sentry_app=internal_app.id, organization_id=internal_app.owner_id
        )
        application = internal_app.application
        assert application is not None
        assert internal_install.api_grant is not None
        self.internal_application = application

        return super().get_response(
            internal_install.uuid,
            client_id=application.client_id,
            client_secret=application.client_secret,
            grant_type=GrantTypes.AUTHORIZATION,
            code=internal_install.api_grant.code,
        )

    @override_options({"sentry-apps.block-internal-integration-token-exchange": True})
    def test_rejects_authorization_for_internal_integration_when_enforced(self) -> None:
        response = self._internal_authorization_response()

        assert response.status_code == 403
        assert response.data["detail"] == "Internal integrations cannot exchange grants for tokens"
        assert not ApiToken.objects.filter(application=self.internal_application).exists()

    @override_options({"sentry-apps.block-internal-integration-token-exchange": False})
    def test_allows_authorization_for_internal_integration_when_not_enforced(self) -> None:
        response = self._internal_authorization_response()

        # The killswitch is off, so the guard does not reject the exchange.
        assert response.status_code == 201
        assert ApiToken.objects.filter(application=self.internal_application).exists()

    def _assert_token_unchanged(self, token_id: str) -> None:
        token = ApiToken.objects.get(application=self.sentry_app.application)
        assert str(token.id) == token_id
        self.install.refresh_from_db()
        assert self.install.api_token_id == token.id

    def test_incorrect_grant_type(self) -> None:
        self.get_error_response(grant_type="notit", status_code=403)

    def test_invalid_installation(self) -> None:
        self.install = self.create_sentry_app_installation(
            organization=self.organization,
            slug="slowdb",
            user=self.user,
            prevent_token_exchange=True,
        )

        # URL with this new Install's uuid in it
        self.get_error_response(self.install.uuid, status_code=403)

    def test_non_sentry_app_user(self) -> None:
        app = ApiApplication.objects.create(owner=self.create_user())
        self.get_error_response(
            client_id=app.client_id, client_secret=app.client_secret, status_code=401
        )

    def test_invalid_grant(self) -> None:
        self.get_error_response(code="123", status_code=401)

    def test_expired_grant(self) -> None:
        self.api_grant.update(expires_at=timezone.now() - timedelta(minutes=2))
        response = self.get_error_response(status_code=401)
        assert response.data["detail"] == "Grant has already expired"

    def test_request_with_exchanged_access_token(self) -> None:
        response = self.get_response()
        token = response.data["token"]

        url = reverse("sentry-api-0-organization-details", args=[self.organization.slug])

        with assume_test_silo_mode(SiloMode.CELL):
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {token}")

        assert response.status_code == 200
        assert response.data["id"] == str(self.organization.id)

    def test_state(self) -> None:
        response = self.get_success_response(state="abc123")
        assert response.data["state"] == "abc123"

    def test_refresh_token_exchange(self) -> None:
        response = self.get_success_response()

        token_id = response.data["id"]
        token = response.data["token"]
        refresh_token = response.data["refreshToken"]

        response = self.get_success_response(
            code=None, refresh_token=refresh_token, grant_type="refresh_token"
        )

        assert response.data["token"] != token
        assert response.data["refreshToken"] != refresh_token
        assert response.data["expiresAt"] > timezone.now()

        old_token = ApiToken.objects.filter(id=token_id)
        assert not old_token.exists()

        new_token = ApiToken.objects.filter(token=response.data["token"])
        assert new_token.exists()

        new_token = ApiToken.objects.filter(refresh_token=response.data["refreshToken"])
        assert new_token.exists()

    def test_refresh_token_exchange_with_missing_data(self) -> None:
        response = self.get_success_response()

        refresh_token = response.data["refreshToken"]

        assert response.data["refreshToken"] is not None

        response = self.get_error_response(
            code=None, refresh_token=None, grant_type="refresh_token"
        )

        assert response.status_code == 400

        # This is rejected by the base `SentryAppAuthorizationBaseEndpoint`
        # class's authentication, so expect an unauthorized error.
        response = self.get_error_response(
            code=None, refresh_token=refresh_token, grant_type="refresh_token", client_id=None
        )
        assert response.status_code == 401

    def _create_jwt(self, client_id: str, client_secret: str, exp: datetime | None = None) -> str:
        """Helper to create a JWT token for client_secret_jwt grant type"""
        if exp is None:
            exp = datetime.now(UTC) + timedelta(minutes=1)

        payload = {
            "iss": client_id,  # Issuer
            "sub": client_id,  # Subject
            "iat": int(datetime.now(UTC).timestamp()),  # Issued at
            "exp": int(exp.timestamp()),  # Expiration
            "jti": str(uuid4()),  # JWT ID (unique identifier)
        }
        return jwt.encode(payload, client_secret, algorithm="HS256")

    def test_client_secret_jwt_exchange_success(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        # Now use client_secret_jwt to refresh
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)

        response = self.get_success_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=201,
        )

        assert response.data["scopes"] == self.sentry_app.scope_list
        assert response.data["token"] is not None
        assert response.data["refreshToken"] is not None
        assert response.data["expiresAt"] > timezone.now()

    def test_client_secret_jwt_deletes_old_token(self) -> None:
        # First exchange the grant for a token
        initial_response = self.get_success_response()
        old_token_id = initial_response.data["id"]

        # Now use client_secret_jwt to refresh
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)

        response = self.get_success_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=201,
        )

        assert not ApiToken.objects.filter(id=old_token_id).exists()

        new_token = ApiToken.objects.filter(token=response.data["token"])
        assert new_token.exists()

    def test_client_secret_jwt_missing_authorization_header(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        response = self.get_error_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            status_code=401,
        )

        assert "Header is in invalid form" in response.data["detail"]

    def test_client_secret_jwt_expired_token(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        # Create an expired JWT
        expired_time = datetime.now(UTC) - timedelta(hours=1)
        jwt_token = self._create_jwt(
            self.application.client_id,
            self.client_secret,
            exp=expired_time,
        )

        response = self.get_error_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        assert "Could not validate JWT" in response.data["detail"]

    def test_client_secret_jwt_invalid_signature(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        # Create a JWT with wrong secret
        jwt_token = self._create_jwt(self.application.client_id, "wrong-secret")

        response = self.get_error_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        assert "Could not validate JWT" in response.data["detail"]

    def test_client_secret_jwt_wrong_client_id(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        jwt_token = self._create_jwt("wrong-client-id", self.client_secret)

        response = self.get_error_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        assert "JWT is not valid for this application" in response.data["detail"]

    def test_client_secret_jwt_requires_existing_token(self) -> None:
        # CLIENT_SECRET_JWT should only be used to refresh existing tokens
        # Attempting to use it without first exchanging the grant should fail
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)

        response = self.get_error_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=401,
        )

        # Should fail because there's no existing token to refresh
        assert response.data["detail"] == "Installation does not have a token"

    def test_client_secret_jwt_request_with_new_token(self) -> None:
        # First exchange the grant for a token
        self.get_success_response()

        # Use client_secret_jwt to get a new token
        jwt_token = self._create_jwt(self.application.client_id, self.client_secret)

        response = self.get_success_response(
            self.install.uuid,
            grant_type=GrantTypes.CLIENT_SECRET_JWT,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {jwt_token}"},
            status_code=201,
        )

        new_token = response.data["token"]

        # Verify the new token works for API requests
        url = reverse("sentry-api-0-organization-details", args=[self.organization.slug])

        with assume_test_silo_mode(SiloMode.CELL):
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {new_token}")

        assert response.status_code == 200
        assert response.data["id"] == str(self.organization.id)
