from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.integrations.github.install_session import (
    OUTCOME_UNKNOWN,
    InstallSession,
    InstallSessionStatus,
    InstallSessionStep,
    create_install_session,
    finish,
    get_install_session,
    transition,
)
from sentry.seer.agent_token import encode_agent_token
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.impersonation import simulate_impersonation
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.user import User
from sentry.utils.security.orgauthtoken_token import hash_token
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

FEATURE = "organizations:github-headless-install"
MODULE = "sentry.integrations.api.endpoints.organization_github_install_sessions"
SHARED_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"


class GithubInstallSessionTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)

    def user_token_headers(
        self, user: User | None = None, scopes: tuple[str, ...] = ("org:integrations",)
    ) -> dict[str, str]:
        token = self.create_user_auth_token(user or self.user, scope_list=list(scopes))
        return {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}

    def org_token_headers(self) -> dict[str, str]:
        token = "sntrys_abc123_xyz"
        self.create_org_auth_token(
            name="ci",
            token_hashed=hash_token(token),
            organization_id=self.organization.id,
            token_last_characters="xyz",
            scope_list=["org:integrations"],
        )
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def service_account_headers(self) -> dict[str, str]:
        with assume_test_silo_mode(SiloMode.CELL):
            service_account = self.create_service_account(
                organization=self.organization, scope_list=["org:integrations"]
            )
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
            organization_id=self.organization.id,
        )
        return {"HTTP_X_VIEWER_CONTEXT": encode_viewer_context(context, key=SHARED_SECRET)}

    def agent_token_headers(self) -> dict[str, str]:
        token, _ = encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:integrations"],
            session_id="agent-session",
        )
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


@control_silo_test
class OrganizationGithubInstallSessionsTest(GithubInstallSessionTestCase):
    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-github-install-sessions", args=[self.organization.slug]
        )

    def create_session(
        self, headers: dict[str, str] | None = None, data: dict[str, object] | None = None
    ) -> Response:
        return self.client.post(
            reverse(
                "sentry-api-0-organization-github-install-sessions",
                args=[self.organization.slug],
            ),
            data={"githubOrg": "octo-org"} if data is None else data,
            format="json",
            **(headers or self.user_token_headers()),
        )

    def test_create(self) -> None:
        with self.feature(FEATURE), patch(f"{MODULE}.logger") as logger:
            response = self.create_session(data={"githubOrg": "octo-org"})

        assert response.status_code == 201, response.data
        session = get_install_session(response.data["id"])
        assert session is not None
        assert response.data == {
            "id": session.id,
            "installUrl": f"http://testserver/extensions/github/install-sessions/{session.id}/",
            "userCode": session.user_code,
            "expiresAt": session.expires_at.isoformat(),
        }
        assert session.organization_id == self.organization.id
        assert session.creator_id == self.user.id
        assert session.created_by_agent is False
        assert session.github_org == "octo-org"
        assert session.step is InstallSessionStep.CONFIRM
        assert "no-store" in response["Cache-Control"]

        logger.info.assert_called_once_with(
            "github.install-session.created",
            extra={
                "organization_id": self.organization.id,
                "user_id": self.user.id,
                "created_by_agent": False,
            },
        )

    def test_create_with_browser_session(self) -> None:
        self.login_as(self.user)
        with self.feature(FEATURE):
            response = self.client.post(
                reverse(
                    "sentry-api-0-organization-github-install-sessions",
                    args=[self.organization.slug],
                ),
                {"githubOrg": "octo-org"},
            )
        assert response.status_code == 201, response.data

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_create_with_agent_token(self) -> None:
        with self.feature([FEATURE, "organizations:seer-agent-token-flow"]):
            response = self.create_session(self.agent_token_headers())

        assert response.status_code == 201, response.data
        session = get_install_session(response.data["id"])
        assert session is not None
        assert session.creator_id == self.user.id
        assert session.created_by_agent is True

    def test_rejects_invalid_github_org(self) -> None:
        with self.feature(FEATURE), patch(f"{MODULE}.create_install_session") as create:
            for github_org in (
                "a" * 40,
                "octo org",
                "<b>octo</b>",
                "octo\norg",
                ["octo"],
                "",
                None,
            ):
                response = self.create_session(data={"githubOrg": github_org})
                assert response.status_code == 400, github_org
                assert list(response.data) == ["githubOrg"]
        create.assert_not_called()

    def test_requires_github_org(self) -> None:
        with self.feature(FEATURE):
            response = self.create_session(data={})
        assert response.status_code == 400
        assert response.data == {"githubOrg": ["This field is required."]}

    def test_feature_off(self) -> None:
        with self.feature({FEATURE: False}), patch(f"{MODULE}.create_install_session") as create:
            assert self.create_session().status_code == 404
        create.assert_not_called()

    def test_requires_integrations_scope(self) -> None:
        headers = self.user_token_headers(scopes=("org:read", "org:write"))
        with self.feature(FEATURE):
            assert self.create_session(headers).status_code == 403

    def test_requires_membership(self) -> None:
        headers = self.user_token_headers(self.create_user())
        with self.feature(FEATURE):
            assert self.create_session(headers).status_code == 403

    def test_impersonation_is_refused(self) -> None:
        self.login_as(self.user)
        with (
            self.feature(FEATURE),
            patch(f"{MODULE}.create_install_session") as create,
            simulate_impersonation(self.create_user(is_superuser=True)),
        ):
            response = self.client.post(self.url(), {"githubOrg": "octo-org"})
        assert response.status_code == 403
        create.assert_not_called()

    def test_superuser_needs_member_permission(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(superuser, superuser=True)
        with self.feature(FEATURE), patch(f"{MODULE}.create_install_session") as create:
            not_a_member = self.client.post(self.url(), {"githubOrg": "octo-org"})
            self.create_member(organization=self.organization, user=superuser, role="member")
            without_scope = self.client.post(self.url(), {"githubOrg": "octo-org"})
        for response in (not_a_member, without_scope):
            assert response.status_code == 403
            assert "manage integrations" in response.data["detail"]
        create.assert_not_called()

    def test_requires_authentication(self) -> None:
        with self.feature(FEATURE):
            response = self.client.post(
                reverse(
                    "sentry-api-0-organization-github-install-sessions",
                    args=[self.organization.slug],
                )
            )
        assert response.status_code == 401

    def test_org_auth_token_is_forbidden(self) -> None:
        with self.feature(FEATURE):
            assert self.create_session(self.org_token_headers()).status_code == 403

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_service_account_is_forbidden(self) -> None:
        with self.feature(FEATURE):
            response = self.create_session(self.service_account_headers())
        assert response.status_code == 403
        assert response.data["detail"]["code"] == "user-required"

    def test_sentry_app_is_forbidden(self) -> None:
        internal_integration = self.create_internal_integration(
            organization=self.organization, scopes=["org:integrations"]
        )
        token = self.create_internal_integration_token(
            user=self.user, internal_integration=internal_integration
        )
        with self.feature(FEATURE), patch(f"{MODULE}.create_install_session") as create:
            response = self.create_session({"HTTP_AUTHORIZATION": f"Bearer {token.token}"})
        assert response.status_code == 403
        assert response.data["detail"]["code"] == "user-required"
        create.assert_not_called()

    @patch(f"{MODULE}.CREATE_LIMIT_PER_USER", 1)
    def test_user_rate_limit(self) -> None:
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user, role="owner")
        headers = self.user_token_headers()
        other_headers = self.user_token_headers(other_user)

        with self.feature(FEATURE), freeze_time("2000-01-01"):
            assert self.create_session(headers).status_code == 201
            limited = self.create_session(headers)
            assert self.create_session(other_headers).status_code == 201

        assert limited.status_code == 429
        assert isinstance(limited.data["detail"], str)

    @patch(f"{MODULE}.CREATE_LIMIT_PER_ORGANIZATION", 1)
    def test_organization_rate_limit(self) -> None:
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user, role="owner")
        headers = self.user_token_headers()
        other_headers = self.user_token_headers(other_user)

        with self.feature(FEATURE), freeze_time("2000-01-01"):
            assert self.create_session(headers).status_code == 201
            assert self.create_session(other_headers).status_code == 429


@control_silo_test
class OrganizationGithubInstallSessionDetailsTest(GithubInstallSessionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.feature(FEATURE))
        self.install_session = create_install_session(
            organization_id=self.organization.id,
            creator_id=self.user.id,
            created_by_agent=False,
            github_org="octo-org",
        )

    def poll(
        self,
        headers: dict[str, str] | None = None,
        session_id: str | None = None,
        organization_slug: str | None = None,
    ) -> Response:
        return self.client.get(
            reverse(
                "sentry-api-0-organization-github-install-session-details",
                args=[
                    organization_slug or self.organization.slug,
                    session_id or self.install_session.id,
                ],
            ),
            **(headers or self.user_token_headers()),
        )

    def advance(self) -> InstallSession:
        session = transition(
            self.install_session,
            to=InstallSessionStep.LINKING,
            github_login="octocat",
        )
        assert session is not None
        return session

    def test_feature_off(self) -> None:
        with self.feature({FEATURE: False}):
            assert self.poll().status_code == 404

    def test_pending_reports_only_status(self) -> None:
        self.advance()
        response = self.poll()
        assert response.status_code == 200, response.data
        assert response.data == {
            "status": "pending",
            "expiresAt": self.install_session.expires_at.isoformat(),
            "integrationId": None,
            "githubAccount": None,
            "detail": None,
        }
        assert "no-store" in response["Cache-Control"]

    def test_completed_names_linked_account(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="github", external_id="10", name="octo-org"
        )
        finish(self.advance(), InstallSessionStatus.COMPLETED, integration_id=integration.id)
        response = self.poll()
        assert response.data["status"] == "completed"
        assert response.data["integrationId"] == str(integration.id)
        assert response.data["githubAccount"] == "octo-org"

    def test_failed_reports_detail(self) -> None:
        finish(self.advance(), InstallSessionStatus.FAILED, detail="GitHub did not respond.")
        response = self.poll()
        assert response.data["status"] == "failed"
        assert response.data["detail"] == "GitHub did not respond."
        assert response.data["integrationId"] is None
        assert response.data["githubAccount"] is None

    def test_expired(self) -> None:
        headers = self.user_token_headers()
        with freeze_time(self.install_session.expires_at):
            response = self.poll(headers)
        assert response.status_code == 200
        assert response.data["status"] == "expired"
        assert response.data["detail"] is None

    def test_expired_while_linking_has_unknown_outcome(self) -> None:
        headers = self.user_token_headers()
        transition(self.advance(), to=InstallSessionStep.LINKING)
        with freeze_time(self.install_session.expires_at):
            response = self.poll(headers)
        assert response.data["status"] == "expired"
        assert response.data["detail"] == OUTCOME_UNKNOWN
        assert response.data["integrationId"] is None

    def test_other_user_in_organization_gets_404(self) -> None:
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user, role="owner")
        assert self.poll(self.user_token_headers(other_user)).status_code == 404

    def test_session_of_other_organization_gets_404(self) -> None:
        other_organization = self.create_organization(owner=self.user)
        assert self.poll(organization_slug=other_organization.slug).status_code == 404

    def test_unknown_session_gets_404(self) -> None:
        for session_id in ("a" * 43, "not-a-session"):
            assert self.poll(session_id=session_id).status_code == 404

    def test_requires_integrations_scope(self) -> None:
        headers = self.user_token_headers(scopes=("org:read", "org:write"))
        assert self.poll(headers).status_code == 403

    @patch(f"{MODULE}.get_install_session")
    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_callers_without_user_are_forbidden(self, get_session: MagicMock) -> None:
        assert self.poll(self.org_token_headers()).status_code == 403
        assert self.poll(self.service_account_headers()).status_code == 403
        get_session.assert_not_called()
