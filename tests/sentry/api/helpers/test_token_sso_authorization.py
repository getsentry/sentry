from contextlib import AbstractContextManager
from unittest.mock import patch

from django.urls import reverse
from rest_framework.response import Response

from sentry import options
from sentry.api.endpoints.setup_wizard import SETUP_WIZARD_CACHE_KEY
from sentry.api.helpers.token_sso import TOKEN_AUTHORIZATION_FLOW, TokenIssuanceFlow
from sentry.cache import default_cache
from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.models.apiapplication import ApiApplication
from sentry.models.apitoken import ApiToken
from sentry.models.authidentity import AuthIdentity
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.silo.base import SiloMode
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode, control_silo_test
from sentry.users.models.user import User
from tests.sentry.api.helpers.test_token_sso import TokenSsoTestCase

PERSONAL_TOKENS_PATH = "/settings/account/api/auth-tokens/"


def require_authorization_after(token_id: int) -> AbstractContextManager[None]:
    enforced_flows = options.get("auth.token-sso.enforced-flows")
    return override_options(
        {
            "auth.token-sso.enforced-flows": [*enforced_flows, TOKEN_AUTHORIZATION_FLOW],
            "auth.token-sso.legacy-max-id": token_id,
        }
    )


def assert_token_authorization_required(response: Response, organization: Organization) -> None:
    # sentry-cli only prints `detail` when it is a string.
    assert isinstance(response.data["detail"], str)
    assert f"'{organization.slug}' requires single sign-on (SSO)" in response.data["detail"]
    assert response["WWW-Authenticate"] == 'Bearer error="token_authorization_required"'


class TokenAuthorizationTestCase(TokenSsoTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_sso_organization = self.create_sso_organization(linked=[self.owner, self.member])
        self.organization_without_sso = self.create_organization(owner=self.member)

    def get_identity_id(self, organization: Organization, user: User | None = None) -> int:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return AuthIdentity.objects.get(
                auth_provider__organization_id=organization.id, user=user or self.member
            ).id

    def create_token(
        self,
        *organizations: Organization,
        user: User | None = None,
        application: ApiApplication | None = None,
    ) -> ApiToken:
        """Create a token that is authorized for the given organizations."""
        user = user or self.member
        with assume_test_silo_mode(SiloMode.CONTROL):
            return ApiToken.objects.create(
                user=user,
                application=application,
                scope_list=["org:read", "project:read"],
                sso_identity_ids=[self.get_identity_id(org, user) for org in organizations],
            )

    def request_organization(self, token: ApiToken, organization: Organization) -> Response:
        with assume_test_silo_mode(SiloMode.CELL):
            return self.client.get(
                reverse("sentry-api-0-organization-details", args=[organization.slug]),
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
            )

    def assert_reaches(self, token: ApiToken, *organizations: Organization) -> None:
        reached = []
        for organization in (
            self.sso_organization,
            self.other_sso_organization,
            self.organization_without_sso,
        ):
            response = self.request_organization(token, organization)
            if response.status_code == 200:
                reached.append(organization)
            else:
                assert response.status_code == 403
                assert_token_authorization_required(response, organization)
        assert reached == list(organizations)


@all_silo_test
class TokenAuthorizationTest(TokenAuthorizationTestCase):
    def test_reaches_only_authorized_organizations(self) -> None:
        token = self.create_token(self.sso_organization)

        self.assert_reaches(
            token, self.sso_organization, self.other_sso_organization, self.organization_without_sso
        )
        with require_authorization_after(0):
            self.assert_reaches(token, self.sso_organization, self.organization_without_sso)

    def test_exempts_legacy_tokens(self) -> None:
        legacy = self.create_token()
        token = self.create_token()

        with require_authorization_after(legacy.id):
            self.assert_reaches(
                legacy,
                self.sso_organization,
                self.other_sso_organization,
                self.organization_without_sso,
            )
            self.assert_reaches(token, self.organization_without_sso)

    def test_only_logged_for_legacy_tokens_and_until_enforced(self) -> None:
        legacy = self.create_token()
        token = self.create_token()

        with (
            override_options({"auth.token-sso.legacy-max-id": legacy.id}),
            patch("sentry.api.helpers.token_sso.logger") as logger,
        ):
            assert self.request_organization(legacy, self.sso_organization).status_code == 200
            assert self.request_organization(token, self.sso_organization).status_code == 200

        assert [
            (call.kwargs["extra"]["token_id"], call.kwargs["extra"]["legacy"])
            for call in logger.info.call_args_list
        ] == [(legacy.id, True), (token.id, False)]
        assert not any(call.kwargs["extra"]["enforced"] for call in logger.info.call_args_list)

    def test_ends_when_identity_is_removed(self) -> None:
        token = self.create_token(self.sso_organization)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            AuthIdentity.objects.get(id=self.get_identity_id(self.sso_organization)).delete()
        # Cells remove their copy of the identity in this job.
        with assume_test_silo_mode(SiloMode.CELL), self.tasks():
            schedule_hybrid_cloud_foreign_key_jobs()

        with require_authorization_after(0):
            self.assert_reaches(token, self.organization_without_sso)

    def test_ends_while_identity_is_invalid(self) -> None:
        token = self.create_token(self.sso_organization)
        with assume_test_silo_mode(SiloMode.CELL):
            member = OrganizationMember.objects.get(
                organization_id=self.sso_organization.id, user_id=self.member.id
            )
            setattr(member.flags, "sso:invalid", True)
            member.save()

        with require_authorization_after(0):
            self.assert_reaches(token, self.organization_without_sso)

    def test_applies_to_owner_who_can_skip_sso_on_the_web(self) -> None:
        self.owner = self.create_user()
        organization = self.create_sso_organization(linked=[])
        token = self.create_token(user=self.owner)

        with require_authorization_after(0):
            assert self.request_organization(token, organization).status_code == 403

    def test_allows_optional_sso(self) -> None:
        organization = self.create_sso_organization(
            linked=[], unlinked=[self.member], allow_unlinked=True
        )
        token = self.create_token()

        with require_authorization_after(0):
            assert self.request_organization(token, organization).status_code == 200

    def test_explains_how_to_authorize(self) -> None:
        personal = self.create_token()
        application = self.create_token(application=self.create_api_application())

        with require_authorization_after(0):
            personal_response = self.request_organization(personal, self.sso_organization)
            application_response = self.request_organization(application, self.sso_organization)

        assert PERSONAL_TOKENS_PATH in personal_response.data["detail"]
        assert "reconnect the application" in application_response.data["detail"]

    def test_does_not_describe_organization_to_non_members(self) -> None:
        token = self.create_token(user=self.create_user())

        with require_authorization_after(0):
            response = self.request_organization(token, self.sso_organization)

        assert response.status_code == 403
        assert "single sign-on" not in str(response.data)

    def test_allows_integration_tokens(self) -> None:
        integration = self.create_internal_integration(
            organization=self.sso_organization, scopes=["org:read"]
        )
        token = self.create_internal_integration_token(
            user=self.owner, internal_integration=integration
        )

        with require_authorization_after(0):
            assert self.request_organization(token, self.sso_organization).status_code == 200

    def test_lists_only_projects_the_token_can_reach(self) -> None:
        projects = {}
        for organization in (self.sso_organization, self.other_sso_organization):
            with assume_test_silo_mode(SiloMode.CELL):
                member = OrganizationMember.objects.get(
                    organization_id=organization.id, user_id=self.member.id
                )
            team = self.create_team(organization=organization)
            self.create_team_membership(team, member=member)
            projects[organization] = self.create_project(organization=organization, teams=[team])
        token = self.create_token(self.sso_organization)

        def list_projects(**params: int) -> Response:
            with assume_test_silo_mode(SiloMode.CELL):
                return self.client.get(
                    reverse("sentry-api-0-projects"),
                    params,
                    HTTP_AUTHORIZATION=f"Bearer {token.token}",
                )

        with require_authorization_after(0):
            assert [p["id"] for p in list_projects().data] == [
                str(projects[self.sso_organization].id)
            ]
            response = list_projects(organizationId=self.other_sso_organization.id)
            assert response.status_code == 403
            assert_token_authorization_required(response, self.other_sso_organization)

        assert len(list_projects().data) == 2


@control_silo_test
class RecordTokenAuthorizationTest(TokenAuthorizationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application(redirect_uris="https://example.com/callback")
        self.identity_id = self.get_identity_id(self.sso_organization)
        self.login_as(self.member, organization_id=self.sso_organization.id)
        self.enforce_all_flows = {
            "auth.token-sso.enforced-flows": [flow.value for flow in TokenIssuanceFlow]
        }

    def prepare(self, response_type: str = "code") -> Response:
        return self.client.get(
            reverse("sentry-api-0-oauth-authorize"),
            {
                "client_id": self.application.client_id,
                "response_type": response_type,
                "scope": "project:read",
            },
        )

    def approve(self, response_type: str = "code", **data: str) -> Response:
        transaction_id = self.prepare(response_type).data["transactionId"]
        return self.client.post(
            reverse("sentry-api-0-oauth-authorize"),
            {"transactionId": transaction_id, "op": "approve", **data},
        )

    def exchange(self, grant_type: str, **data: str) -> ApiToken:
        response = self.client.post(
            reverse("sentry-oauth-token"),
            {
                "grant_type": grant_type,
                "client_id": self.application.client_id,
                "client_secret": self.application.client_secret or "",
                **data,
            },
            format="multipart",
        )
        assert response.status_code == 200, response.content
        return ApiToken.objects.get(token=response.json()["access_token"])

    def test_personal_token(self) -> None:
        response = self.client.post(
            reverse("sentry-api-0-api-tokens"), {"scopes": ["org:read"]}, format="json"
        )

        assert response.status_code == 201
        assert ApiToken.objects.get(id=response.data["id"]).sso_identity_ids == [self.identity_id]

    def test_authorization_code(self) -> None:
        redirect_url = self.approve().data["redirectUrl"]
        token = self.exchange(
            "authorization_code",
            code=redirect_url.partition("code=")[2],
            redirect_uri="https://example.com/callback",
        )

        assert token.sso_identity_ids == [self.identity_id]
        refreshed = self.exchange("refresh_token", refresh_token=str(token.refresh_token))
        assert refreshed.sso_identity_ids == [self.identity_id]

    def test_implicit_token(self) -> None:
        assert self.approve(response_type="token").status_code == 200

        token = ApiToken.objects.get(application=self.application)
        assert token.sso_identity_ids == [self.identity_id]

    def test_device_code(self) -> None:
        device = self.create_api_device_code(
            application=self.application, scope_list=["project:read"]
        )
        url = reverse("sentry-api-0-oauth-device")
        self.client.get(url, {"user_code": device.user_code})
        response = self.client.post(url, {"userCode": device.user_code, "op": "approve"})
        assert response.status_code == 200

        token = self.exchange(
            "urn:ietf:params:oauth:grant-type:device_code", device_code=device.device_code
        )
        assert token.sso_identity_ids == [self.identity_id]

    def test_agent_handoff(self) -> None:
        self.application.update(client_secret=None)
        with override_options(
            {
                "onboarding.agent-handoff.client-id": self.application.client_id,
                "oauth.setup-code.allowed-client-ids": [self.application.client_id],
            }
        ):
            handoff = self.client.post(
                reverse(
                    "sentry-api-0-organization-agent-handoff", args=[self.sso_organization.slug]
                )
            )
            assert handoff.status_code == 201, handoff.data
            claimed = self.client.post(
                "/api/0/agent-handoff/", {"handoff_code": handoff.data["code"]}, format="json"
            )
            token = self.exchange(
                "urn:sentry:params:oauth:grant-type:setup_code",
                setup_code=claimed.json()["setupCode"],
            )

        assert token.sso_identity_ids == [self.identity_id]

    def test_skips_organizations_without_completed_sso(self) -> None:
        with override_options(self.enforce_all_flows):
            assert self.approve().status_code == 401
            with require_authorization_after(0):
                assert self.approve().status_code == 200
                response = self.client.post(
                    reverse("sentry-api-0-api-tokens"), {"scopes": ["org:read"]}, format="json"
                )

        assert response.status_code == 201
        with require_authorization_after(0):
            self.assert_reaches(
                ApiToken.objects.get(id=response.data["id"]),
                self.sso_organization,
                self.organization_without_sso,
            )

    def test_consent_says_whether_sso_can_be_skipped(self) -> None:
        def can_skip() -> list[bool]:
            return [sso["canSkip"] for sso in self.prepare().data["organizationSso"]]

        with override_options(self.enforce_all_flows):
            assert can_skip() == [False, False]
            with require_authorization_after(0):
                assert can_skip() == [True, True]
                self.application.update(requires_org_level_access=True, scopes=["project:read"])
                assert can_skip() == [False, False]

    def test_organization_application_requires_sso(self) -> None:
        self.application.update(requires_org_level_access=True, scopes=["project:read"])

        with override_options(self.enforce_all_flows), require_authorization_after(0):
            other_id = str(self.other_sso_organization.id)
            assert self.approve(selectedOrganizationId=other_id).status_code == 401
            sso_id = str(self.sso_organization.id)
            assert self.approve(selectedOrganizationId=sso_id).status_code == 200

    def test_owner_who_can_skip_sso_on_the_web(self) -> None:
        self.owner = self.create_user()
        organization = self.create_sso_organization(linked=[])
        project = self.create_project(organization=organization)
        self.application.update(requires_org_level_access=True, scopes=["project:read"])
        self.login_as(self.owner)

        with override_options(self.enforce_all_flows):
            organization_id = str(organization.id)
            assert self.approve(selectedOrganizationId=organization_id).status_code == 200
            with require_authorization_after(0):
                [sso] = self.prepare().data["organizationSso"]
                assert sso["loginUrl"] == f"/auth/login/{organization.slug}/?link=1"
                assert self.approve(selectedOrganizationId=organization_id).status_code == 401

                default_cache.set(f"{SETUP_WIZARD_CACHE_KEY}session-hash", "empty", 600)
                wizard = self.client.put(
                    reverse("sentry-api-0-project-wizard-session", args=["session-hash"]),
                    {"organizationId": organization.id, "projectId": project.id},
                    format="json",
                )
                assert wizard.status_code == 200
