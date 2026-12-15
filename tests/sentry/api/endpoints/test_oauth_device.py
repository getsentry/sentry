from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry import audit_log
from sentry.analytics.events.oauth_consent import OAuthConsentEvent
from sentry.auth.authenticators.totp import TotpInterface
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apidevicecode import DeviceCodeStatus
from sentry.models.apitoken import ApiToken
from sentry.models.auditlogentry import AuditLogEntry
from sentry.service_accounts.models import ServiceAccount, ServiceAccountOwnerKind
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.analytics import assert_last_analytics_event
from sentry.testutils.helpers.impersonation import simulate_impersonation
from sentry.testutils.silo import control_silo_test


@control_silo_test
class OAuthDeviceGetTest(APITestCase):
    endpoint = "sentry-api-0-oauth-device"
    method = "get"

    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application()
        self.device = self.create_api_device_code(
            application=self.application, scope_list=["project:read"]
        )

    def test_requires_session_authentication(self) -> None:
        self.get_error_response(user_code=self.device.user_code, status_code=403)

    def test_requires_user_code(self) -> None:
        self.login_as(self.user)
        self.get_error_response(status_code=400)

    def test_prepares_session_bound_consent(self) -> None:
        self.login_as(self.user)
        response = self.get_success_response(user_code=self.device.user_code.lower())
        assert response.data == {
            "stage": "consent",
            "userCode": self.device.user_code,
            "organizationOptions": [],
            "serviceAccountOrganizationOptions": [],
        }
        assert self.client.session[f"oa2:{self.device.user_code}"] == {
            "device_code_id": self.device.id,
            "user_id": self.user.id,
        }
        assert "no-store" in response["Cache-Control"]
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.PENDING

    @patch("sentry.analytics.record")
    def test_records_viewed_consent(self, mock_record: MagicMock) -> None:
        self.login_as(self.user)
        self.get_success_response(user_code=self.device.user_code)
        assert_last_analytics_event(
            mock_record,
            OAuthConsentEvent(
                user_id=self.user.id,
                application_id=self.application.id,
                response_type="device_code",
                outcome="viewed",
            ),
        )

    def test_organization_choices(self) -> None:
        self.login_as(self.user)
        organization = self.create_organization(owner=self.user)
        self.create_organization(owner=self.create_user())
        self.application.update(requires_org_level_access=True)
        response = self.get_success_response(user_code=self.device.user_code)
        assert response.data["organizationOptions"] == [
            {"id": str(organization.id), "slug": organization.slug, "name": organization.name}
        ]

    def test_service_account_organization_choices(self) -> None:
        self.login_as(self.user)
        organization = self.create_organization(owner=self.user)
        self.create_service_account(
            owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
            organization=organization,
            scope_list=["project:read"],
        )
        self.create_service_account(
            owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
            organization=self.create_organization(owner=self.user),
            scope_list=[],
        )

        response = self.get_success_response(user_code=self.device.user_code)

        assert response.data["organizationOptions"] == []
        assert response.data["serviceAccountOrganizationOptions"] == [
            {"id": str(organization.id), "slug": organization.slug, "name": organization.name}
        ]

    def test_requires_eligible_organization(self) -> None:
        self.login_as(self.user)
        self.application.update(requires_org_level_access=True)
        response = self.get_error_response(user_code=self.device.user_code, status_code=400)
        assert response.data == {
            "detail": "This application requires organization-level access. "
            "You must be a member of an organization to authorize this application."
        }

    def test_invalid_code(self) -> None:
        self.login_as(self.user)
        self.get_error_response(user_code="XXXX-XXXX", status_code=400)

    def test_login_hint_matches_email_case_insensitively(self) -> None:
        self.login_as(self.user)
        self.device.update(login_hint=self.user.email.upper())
        response = self.get_success_response(user_code=self.device.user_code)
        assert response.data["stage"] == "consent"

    def test_login_hint_rejects_unicode_lookalike(self) -> None:
        self.login_as(self.user)
        self.user.update(email="kate@example.com")
        # U+212A KELVIN SIGN case-folds to "k" under Unicode rules.
        self.device.update(login_hint="\u212aate@example.com")
        self.get_error_response(user_code=self.device.user_code, status_code=403)

    def test_login_hint_rejects_other_account(self) -> None:
        self.login_as(self.user)
        self.device.update(login_hint="someone-else@example.com")
        response = self.get_error_response(user_code=self.device.user_code, status_code=403)
        assert response.data == {
            "detail": "This request is for someone-else@example.com. "
            "Sign in as that account to continue."
        }
        assert f"oa2:{self.device.user_code}" not in self.client.session

    def test_suspended_account(self) -> None:
        self.login_as(self.user)
        self.user.update(is_suspended=True)
        self.get_error_response(user_code=self.device.user_code, status_code=403)

    def test_token_authentication_is_rejected(self) -> None:
        self.login_as(self.user)
        token = self.create_user_auth_token(user=self.user)
        self.get_error_response(
            user_code=self.device.user_code,
            status_code=403,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )

    def test_device_issuance_context_login_and_consent(self) -> None:
        issued = self.client.post(
            reverse("sentry-oauth-device-code"),
            {"client_id": self.application.client_id, "scope": "project:read"},
            format="multipart",
        )
        assert issued.status_code == 200
        user_code = issued.json()["user_code"]
        context = self.client.get(
            reverse("sentry-api-0-oauth-device-context"), {"user_code": user_code}
        )
        assert context.status_code == 200
        assert context.data["userCode"] == user_code
        self.get_error_response(user_code=user_code, status_code=403)

        self.client.get(reverse("sentry-api-0-auth-config"))
        login = self.client.post(
            reverse("sentry-api-0-auth-login"),
            {"username": self.user.username, "password": "admin"},
        )
        assert login.status_code == 200
        consent = self.get_success_response(user_code=user_code)
        assert consent.data["userCode"] == user_code
        assert consent.data["stage"] == "consent"

        approved = self.get_success_response(method="post", userCode=user_code, op="approve")
        assert approved.data == {"stage": "approved"}
        polled = self.client.post(
            reverse("sentry-oauth-token"),
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": issued.json()["device_code"],
                "client_id": self.application.client_id,
                "client_secret": self.application.client_secret,
            },
            format="multipart",
        )
        assert polled.status_code == 200
        token = ApiToken.objects.get(application=self.application, user=self.user)
        assert polled.json()["access_token"] == token.token
        assert token.scope_list == ["project:read"]


@control_silo_test
class OAuthDevicePostTest(APITestCase):
    endpoint = "sentry-api-0-oauth-device"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application()
        self.device = self.create_api_device_code(
            application=self.application, scope_list=["project:read"]
        )
        self.login_as(self.user)

    def prepare(self) -> None:
        self.get_success_response(method="get", user_code=self.device.user_code)

    def test_approve_logged_in_user(self) -> None:
        self.prepare()
        response = self.get_success_response(userCode=self.device.user_code.lower(), op="approve")
        assert response.data == {"stage": "approved"}
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.APPROVED
        assert self.device.user_id == self.user.id
        assert ApiAuthorization.objects.get(
            application=self.application, user=self.user
        ).scope_list == ["project:read"]

    def test_impersonated_approval_blocked(self) -> None:
        impersonator = self.create_user(is_superuser=True)
        with simulate_impersonation(impersonator):
            self.prepare()
            self.get_error_response(userCode=self.device.user_code, op="approve", status_code=403)

        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.PENDING
        assert not ApiAuthorization.objects.filter(application=self.application).exists()
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_deny_and_poll(self) -> None:
        self.prepare()
        response = self.get_success_response(userCode=self.device.user_code, op="deny")
        assert response.data == {"stage": "denied"}
        polled = self.client.post(
            reverse("sentry-oauth-token"),
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.application.client_secret,
            },
            format="multipart",
        )
        assert polled.status_code == 400
        assert polled.json()["error"] == "access_denied"
        assert not ApiAuthorization.objects.filter(application=self.application).exists()

    @patch("sentry.analytics.record")
    def test_records_approved_consent(self, mock_record: MagicMock) -> None:
        self.prepare()
        self.get_success_response(userCode=self.device.user_code, op="approve")
        assert_last_analytics_event(
            mock_record,
            OAuthConsentEvent(
                user_id=self.user.id,
                application_id=self.application.id,
                response_type="device_code",
                outcome="approved",
            ),
        )

    @patch("sentry.analytics.record")
    def test_records_denied_consent(self, mock_record: MagicMock) -> None:
        self.prepare()
        self.get_success_response(userCode=self.device.user_code, op="deny")
        assert_last_analytics_event(
            mock_record,
            OAuthConsentEvent(
                user_id=self.user.id,
                application_id=self.application.id,
                response_type="device_code",
                outcome="denied",
            ),
        )

    def test_requires_prepared_consent(self) -> None:
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=400)

    def test_requires_authentication(self) -> None:
        self.prepare()
        self.client.logout()
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=403)

    def test_different_account(self) -> None:
        self.prepare()
        self.login_as(self.create_user())
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=400)

    def test_login_hint_rejects_other_account(self) -> None:
        self.prepare()
        self.device.update(login_hint="someone-else@example.com")
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=403)
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.PENDING
        assert not ApiAuthorization.objects.filter(application=self.application).exists()

    def test_replay(self) -> None:
        self.prepare()
        self.get_success_response(userCode=self.device.user_code, op="approve")
        self.get_error_response(userCode=self.device.user_code, op="deny", status_code=400)

    def test_organization_selection_can_be_corrected(self) -> None:
        organization = self.create_organization(owner=self.user)
        foreign = self.create_organization(owner=self.create_user())
        self.application.update(requires_org_level_access=True)
        self.prepare()
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=400)
        self.get_error_response(
            userCode=self.device.user_code,
            op="approve",
            selectedOrganizationId=str(foreign.id),
            status_code=400,
        )
        self.get_success_response(
            userCode=self.device.user_code,
            op="approve",
            selectedOrganizationId=str(organization.id),
        )
        self.device.refresh_from_db()
        assert self.device.organization_id == organization.id

    def approve_for_service_account(
        self, service_account: ServiceAccount, organization_id: int | None = None
    ) -> Response:
        self.prepare()
        return self.client.post(
            reverse(self.endpoint),
            {
                "userCode": self.device.user_code,
                "op": "approve",
                "selectedOrganizationId": str(organization_id or self.organization.id),
                "selectedServiceAccountId": str(service_account.public_user_id),
            },
            format="json",
        )

    def test_approve_for_service_account(self) -> None:
        service_account = self.create_service_account(
            owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
            organization=self.organization,
            scope_list=["project:read"],
        )

        response = self.approve_for_service_account(service_account)

        assert response.status_code == 200
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.APPROVED
        assert self.device.user_id == self.user.id
        assert self.device.service_account_id == service_account.id
        # The application isn't organization-scoped: the account's organization is used.
        assert self.device.organization_id == self.organization.id
        assert not ApiAuthorization.objects.filter(application=self.application).exists()
        assert (
            AuditLogEntry.objects.get(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("SERVICE_ACCOUNT_TOKEN_ADD"),
            ).target_object
            == service_account.id
        )

    def test_service_account_selection_is_checked(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        other_organization = self.create_organization(owner=self.user)
        cases: list[tuple[ServiceAccount, int | None]] = [
            # The account lacks the requested scope.
            (
                self.create_service_account(
                    owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
                    organization=self.organization,
                    name="no-scopes",
                    scope_list=[],
                ),
                None,
            ),
            # The account belongs to another organization than the one selected.
            (
                self.create_service_account(
                    owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
                    organization=self.organization,
                    name="elsewhere",
                    scope_list=["project:read"],
                ),
                other_organization.id,
            ),
            # Automations own their accounts, and an account with no recorded owner may be one.
            (
                self.create_service_account(
                    owner_kind=ServiceAccountOwnerKind.SEER_WORKFLOW_CONFIG,
                    organization=self.organization,
                    name="seer",
                    scope_list=["project:read"],
                ),
                None,
            ),
            (
                self.create_service_account(
                    organization=self.organization,
                    name="unknown-owner",
                    scope_list=["project:read"],
                ),
                None,
            ),
        ]
        for service_account, organization_id in cases:
            response = self.approve_for_service_account(service_account, organization_id)
            assert response.status_code == 400
            assert "selectedServiceAccountId" in response.data

        # A member can't hand out the org's service accounts.
        self.login_as(member)
        response = self.approve_for_service_account(
            self.create_service_account(
                owner_kind=ServiceAccountOwnerKind.ORGANIZATION,
                organization=self.organization,
                name="valid",
                scope_list=["project:read"],
            )
        )
        assert response.status_code == 400
        assert "selectedServiceAccountId" in response.data
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.PENDING
        assert self.device.service_account_id is None

    def test_csrf_protection(self) -> None:
        self.prepare()
        authenticated_client = self.client
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.cookies.update(authenticated_client.cookies)
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=403)
        csrf_token = "a" * 32
        self.client.cookies[settings.CSRF_COOKIE_NAME] = csrf_token
        self.get_success_response(
            userCode=self.device.user_code,
            op="approve",
            extra_headers={"HTTP_X_CSRFTOKEN": csrf_token},
        )

    def test_context_mfa_consent_and_approval(self) -> None:
        self.client.logout()
        interface = TotpInterface()
        interface.enroll(self.user)
        context = self.client.get(
            reverse("sentry-api-0-oauth-device-context"), {"user_code": self.device.user_code}
        )
        assert context.status_code == 200
        self.get_error_response(method="get", user_code=self.device.user_code, status_code=403)
        self.client.get(reverse("sentry-api-0-auth-config"))
        login = self.client.post(
            reverse("sentry-api-0-auth-login"),
            {"username": self.user.username, "password": "admin"},
        )
        assert login.status_code == 202
        self.get_error_response(method="get", user_code=self.device.user_code, status_code=403)
        with patch.object(interface.__class__, "validate_otp", return_value=True):
            completed = self.client.post(
                reverse("sentry-api-0-auth-2fa"), {"method": "totp", "otp": "123456"}
            )
        assert completed.status_code == 200
        self.prepare()
        response = self.get_success_response(userCode=self.device.user_code, op="approve")
        assert response.data == {"stage": "approved"}

    def test_invalid_decision_preserves_prepared_consent(self) -> None:
        self.prepare()
        self.get_error_response(userCode=self.device.user_code, op="invalid", status_code=400)
        self.get_success_response(userCode=self.device.user_code, op="deny")

    def test_expiry_after_consent_preparation(self) -> None:
        self.prepare()

        self.device.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.get_error_response(userCode=self.device.user_code, op="approve", status_code=400)
        self.device.refresh_from_db()
        assert self.device.status == DeviceCodeStatus.PENDING
