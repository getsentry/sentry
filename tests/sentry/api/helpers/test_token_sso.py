from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response

from sentry.api.endpoints.setup_wizard import SETUP_WIZARD_CACHE_KEY
from sentry.api.helpers.oauth_consent import persist_authorization
from sentry.api.helpers.token_sso import TOKEN_REPLACEMENT_FLOW, TokenIssuanceFlow
from sentry.cache import default_cache
from sentry.models.apidevicecode import DeviceCodeStatus
from sentry.models.apigrant import ApiGrant
from sentry.models.apitoken import ApiToken
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode, control_silo_test
from sentry.users.models.user import User


def assert_token_replacement_required(response: Response, organization: Organization) -> None:
    # sentry-cli only prints `detail` when it is a string.
    assert isinstance(response.data["detail"], str)
    assert f"'{organization.slug}' requires single sign-on (SSO)" in response.data["detail"]
    assert "http://testserver/settings/account/api/auth-tokens/" in response.data["detail"]
    assert response["WWW-Authenticate"] == 'Bearer error="token_replacement_required"'


class TokenSsoTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = self.create_user()
        self.member = self.create_user()
        self.sso_organization = self.create_sso_organization(linked=[self.owner, self.member])

    def create_sso_organization(
        self, linked: Iterable[User], unlinked: Iterable[User] = (), allow_unlinked: bool = False
    ) -> Organization:
        organization = self.create_organization(owner=self.owner)
        with assume_test_silo_mode(SiloMode.CONTROL):
            provider = self.create_auth_provider(organization_id=organization.id, provider="dummy")
            provider.flags.allow_unlinked = allow_unlinked
            provider.save()
        for user in (*linked, *unlinked):
            if user != self.owner:
                self.create_member(organization=organization, user=user)
        for user in linked:
            with assume_test_silo_mode(SiloMode.CONTROL):
                self.create_auth_identity(
                    auth_provider=provider,
                    user=user,
                    ident=str(user.id),
                    last_verified=timezone.now(),
                )
            with assume_test_silo_mode(SiloMode.CELL):
                member = OrganizationMember.objects.get(
                    organization_id=organization.id, user_id=user.id
                )
                setattr(member.flags, "sso:linked", True)
                member.save()
        return organization


class IssuanceTestCase(TokenSsoTestCase):
    def setUp(self) -> None:
        super().setUp()
        enforce_all_flows = override_options(
            {"auth.token-sso.enforced-flows": [flow.value for flow in TokenIssuanceFlow]}
        )
        enforce_all_flows.__enter__()
        self.addCleanup(enforce_all_flows.__exit__, None, None, None)


@control_silo_test
class PersonalTokenIssuanceTest(IssuanceTestCase):
    endpoint = "sentry-api-0-api-tokens"
    method = "post"

    def assert_blocked_by(self, organization: Organization) -> None:
        response = self.get_error_response(scopes=["event:read"], status_code=401)
        assert response.data["detail"]["code"] == "sso-required"
        assert response.data["detail"]["extra"]["organizationSlug"] == organization.slug
        assert not ApiToken.objects.filter(user=self.member).exists()

    def test_requires_completed_sso(self) -> None:
        self.login_as(self.member)
        self.assert_blocked_by(self.sso_organization)

        self.login_as(self.member, organization_id=self.sso_organization.id)
        self.get_success_response(scopes=["event:read"], status_code=201)

    def test_requires_linked_identity(self) -> None:
        unlinked = self.create_user()
        self.create_member(organization=self.sso_organization, user=unlinked)
        self.login_as(unlinked, organization_id=self.sso_organization.id)

        self.get_error_response(scopes=["event:read"], status_code=401)

    def test_requires_sso_for_every_organization(self) -> None:
        other = self.create_sso_organization(linked=[self.owner, self.member])

        self.login_as(self.member, organization_id=self.sso_organization.id)
        self.assert_blocked_by(other)

        self.login_as(self.member, organization_ids=[self.sso_organization.id, other.id])
        self.get_success_response(scopes=["event:read"], status_code=201)

    def test_optional_sso(self) -> None:
        user = self.create_user()
        self.create_sso_organization(linked=[self.owner], unlinked=[user], allow_unlinked=True)
        self.login_as(user)

        self.get_success_response(scopes=["event:read"], status_code=201)

    def test_owner_who_can_skip_sso_on_the_web(self) -> None:
        self.owner = self.create_user()
        self.create_sso_organization(linked=[])
        self.login_as(self.owner)

        self.get_success_response(scopes=["event:read"], status_code=201)

    def test_existing_tokens_can_be_managed(self) -> None:
        token = self.create_user_auth_token(user=self.member, scope_list=["event:read"])
        self.login_as(self.member)

        self.get_success_response(method="get")
        self.get_success_response(method="delete", tokenId=token.id, status_code=204)

    def test_only_logged_until_enforced(self) -> None:
        self.login_as(self.member)
        with (
            override_options({"auth.token-sso.enforced-flows": []}),
            patch("sentry.api.helpers.token_sso.logger") as logger,
        ):
            self.get_success_response(scopes=["event:read"], status_code=201)

        assert logger.info.call_args.kwargs["extra"] == {
            "flow": "personal-token",
            "enforced": False,
            "organization_id": self.sso_organization.id,
            "user_id": self.member.id,
        }

    def test_failed_check_only_blocks_when_enforced(self) -> None:
        self.login_as(self.member, organization_id=self.sso_organization.id)
        with patch(
            "sentry.api.helpers.token_sso.organization_service.get_access_context",
            side_effect=Exception("unavailable"),
        ):
            self.get_error_response(scopes=["event:read"], status_code=500)
            with override_options({"auth.token-sso.enforced-flows": []}):
                self.get_success_response(scopes=["event:read"], status_code=201)


@control_silo_test
class OAuthIssuanceTest(IssuanceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application(redirect_uris="https://example.com/callback")
        self.query = {
            "client_id": self.application.client_id,
            "response_type": "code",
            "scope": "project:read",
        }

    def decide(self, op: str, **data: str) -> int:
        url = reverse("sentry-api-0-oauth-authorize")
        prepared = self.client.get(url, self.query)
        response = self.client.post(
            url, {"transactionId": prepared.data["transactionId"], "op": op, **data}
        )
        return response.status_code

    def test_authorize(self) -> None:
        self.login_as(self.member)
        assert self.decide("approve") == 401
        assert not ApiGrant.objects.exists()
        assert self.decide("deny") == 200

        self.login_as(self.member, organization_id=self.sso_organization.id)
        assert self.decide("approve") == 200
        assert ApiGrant.objects.filter(user=self.member).exists()

    def test_authorize_organization_application(self) -> None:
        self.application.update(requires_org_level_access=True, scopes=["project:read"])
        organization = self.create_organization(owner=self.member)
        self.login_as(self.member)

        assert self.decide("approve", selectedOrganizationId=str(self.sso_organization.id)) == 401
        assert self.decide("approve", selectedOrganizationId=str(organization.id)) == 200

    def test_consent_lists_sso_for_every_organization(self) -> None:
        other = self.create_sso_organization(linked=[self.owner, self.member])
        self.create_organization(owner=self.member)
        device = self.create_api_device_code(application=self.application)
        persist_authorization(self.application, self.member.id, ["project:read"], None)
        self.login_as(self.member, organization_id=other.id)

        authorize = self.client.get(reverse("sentry-api-0-oauth-authorize"), self.query)
        prepare_device = self.client.get(
            reverse("sentry-api-0-oauth-device"), {"user_code": device.user_code}
        )

        for response in (authorize, prepare_device):
            assert response.data["organizationSso"] == [
                {
                    "id": str(organization.id),
                    "slug": organization.slug,
                    "name": organization.name,
                    "loginUrl": f"/auth/login/{organization.slug}/",
                    "isComplete": is_complete,
                    "canSkip": False,
                }
                for organization, is_complete in ((self.sso_organization, False), (other, True))
            ]
        assert not authorize.data["hasExistingConsent"]

        with override_options({"auth.token-sso.enforced-flows": []}):
            response = self.client.get(reverse("sentry-api-0-oauth-authorize"), self.query)
        assert response.data["organizationSso"] == []
        assert response.data["hasExistingConsent"]

    def test_prompt_none(self) -> None:
        persist_authorization(self.application, self.member.id, ["project:read"], None)
        self.login_as(self.member)

        response = self.client.get(
            reverse("sentry-api-0-oauth-authorize"), {**self.query, "prompt": "none"}
        )

        assert parse_qs(urlsplit(response.data["redirectUrl"]).query)["error"] == [
            "interaction_required"
        ]

    def test_device(self) -> None:
        device = self.create_api_device_code(
            application=self.application, scope_list=["project:read"]
        )
        url = reverse("sentry-api-0-oauth-device")
        approve = {"userCode": device.user_code, "op": "approve"}

        self.login_as(self.member)
        self.client.get(url, {"user_code": device.user_code})
        assert self.client.post(url, approve).status_code == 401
        device.refresh_from_db()
        assert device.status == DeviceCodeStatus.PENDING

        self.login_as(self.member, organization_id=self.sso_organization.id)
        self.client.get(url, {"user_code": device.user_code})
        assert self.client.post(url, approve).status_code == 200


@control_silo_test
class SetupWizardIssuanceTest(IssuanceTestCase):
    endpoint = "sentry-api-0-project-wizard-session"
    method = "put"

    def test_checks_selected_organization(self) -> None:
        sso_project = self.create_project(organization=self.sso_organization)
        project = self.create_project(organization=self.create_organization(owner=self.member))
        default_cache.set(f"{SETUP_WIZARD_CACHE_KEY}session-hash", "empty", 600)
        self.login_as(self.member)

        self.get_error_response(
            "session-hash",
            organizationId=sso_project.organization_id,
            projectId=sso_project.id,
            status_code=401,
        )
        assert not OrgAuthToken.objects.filter(organization_id=sso_project.organization_id).exists()

        self.get_success_response(
            "session-hash", organizationId=project.organization_id, projectId=project.id
        )


@control_silo_test
class AgentHandoffIssuanceTest(IssuanceTestCase):
    endpoint = "sentry-api-0-organization-agent-handoff"
    method = "post"

    def test_checks_every_organization_for_user_applications(self) -> None:
        application = self.create_api_application(client_secret=None)
        organization = self.create_organization(owner=self.member)
        self.login_as(self.member)
        with override_options(
            {
                "onboarding.agent-handoff.client-id": application.client_id,
                "oauth.setup-code.allowed-client-ids": [application.client_id],
            }
        ):
            self.get_error_response(organization.slug, status_code=401)

            self.login_as(self.member, organization_id=self.sso_organization.id)
            self.get_success_response(organization.slug, status_code=201)


@all_silo_test
class TokenReplacementTest(TokenSsoTestCase):
    def request_organization(self, token: ApiToken, organization: Organization) -> int:
        with assume_test_silo_mode(SiloMode.CELL):
            response = self.client.get(
                reverse("sentry-api-0-organization-details", args=[organization.slug]),
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
            )
        if response.status_code == 403:
            assert_token_replacement_required(response, organization)
        return response.status_code

    def replace_range(
        self,
        first: ApiToken,
        last: ApiToken,
        enforced_flows: Sequence[str] = (TOKEN_REPLACEMENT_FLOW,),
    ) -> AbstractContextManager[None]:
        return override_options(
            {
                "auth.token-sso.enforced-flows": enforced_flows,
                "auth.token-sso.replace-min-id": first.id,
                "auth.token-sso.replace-max-id": last.id,
            }
        )

    def test_rejects_only_tokens_in_range(self) -> None:
        before, first, last, after = (
            self.create_user_auth_token(user=self.member, scope_list=["org:read"]) for _ in range(4)
        )

        with self.replace_range(first, last):
            assert self.request_organization(before, self.sso_organization) == 200
            assert self.request_organization(first, self.sso_organization) == 403
            assert self.request_organization(last, self.sso_organization) == 403
            assert self.request_organization(after, self.sso_organization) == 200

        assert self.request_organization(first, self.sso_organization) == 200

    def test_only_logged_until_enforced(self) -> None:
        token = self.create_user_auth_token(user=self.member, scope_list=["org:read"])

        with (
            self.replace_range(token, token, enforced_flows=[]),
            patch("sentry.api.helpers.token_sso.logger") as logger,
        ):
            assert self.request_organization(token, self.sso_organization) == 200

        logger.info.assert_called_once_with(
            "token-sso.replacement-required",
            extra={
                "enforced": False,
                "token_id": token.id,
                "organization_id": self.sso_organization.id,
            },
        )

    def test_applies_to_owner_who_can_skip_sso_on_the_web(self) -> None:
        self.owner = self.create_user()
        organization = self.create_sso_organization(linked=[])
        token = self.create_user_auth_token(user=self.owner, scope_list=["org:read"])

        with self.replace_range(token, token):
            assert self.request_organization(token, organization) == 403

    def test_allows_organizations_that_do_not_require_sso(self) -> None:
        optional = self.create_sso_organization(
            linked=[], unlinked=[self.member], allow_unlinked=True
        )
        without_sso = self.create_organization(owner=self.member)
        token = self.create_user_auth_token(user=self.member, scope_list=["org:read"])

        with self.replace_range(token, token):
            assert self.request_organization(token, optional) == 200
            assert self.request_organization(token, without_sso) == 200

    def test_allows_oauth_and_integration_tokens(self) -> None:
        oauth = self.create_user_auth_token(
            user=self.member, scope_list=["org:read"], application=self.create_api_application()
        )
        integration = self.create_internal_integration_token(
            user=self.owner,
            internal_integration=self.create_internal_integration(
                organization=self.sso_organization, scopes=["org:read"]
            ),
        )

        with self.replace_range(
            min(oauth, integration, key=lambda token: token.id),
            max(oauth, integration, key=lambda token: token.id),
        ):
            assert self.request_organization(oauth, self.sso_organization) == 200
            assert self.request_organization(integration, self.sso_organization) == 200

    def test_lists_only_projects_the_token_can_reach(self) -> None:
        other_organization = self.create_organization(owner=self.member)
        second_sso_organization = self.create_sso_organization(linked=[self.member])
        projects = {}
        for organization in (self.sso_organization, other_organization):
            with assume_test_silo_mode(SiloMode.CELL):
                member = OrganizationMember.objects.get(
                    organization_id=organization.id, user_id=self.member.id
                )
            team = self.create_team(organization=organization)
            self.create_team_membership(team, member=member)
            projects[organization] = self.create_project(organization=organization, teams=[team])
        token = self.create_user_auth_token(user=self.member, scope_list=["project:read"])

        def list_projects(**params: int) -> Response:
            with assume_test_silo_mode(SiloMode.CELL):
                return self.client.get(
                    reverse("sentry-api-0-projects"),
                    params,
                    HTTP_AUTHORIZATION=f"Bearer {token.token}",
                )

        with self.replace_range(token, token):
            response = list_projects()
            assert [p["id"] for p in response.data] == [str(projects[other_organization].id)]
            response = list_projects(organizationId=self.sso_organization.id)
            assert response.status_code == 403
            assert_token_replacement_required(response, self.sso_organization)
            response = list_projects(organizationId=second_sso_organization.id)
            assert response.status_code == 403
            assert_token_replacement_required(response, second_sso_organization)

        assert {p["id"] for p in list_projects().data} == {str(p.id) for p in projects.values()}

        # With nothing left to list, the error says why.
        with assume_test_silo_mode(SiloMode.CELL):
            projects[other_organization].delete()
        with self.replace_range(token, token):
            response = list_projects()
            assert response.status_code == 403
            assert_token_replacement_required(response, self.sso_organization)

    def test_lists_only_apps_the_token_can_reach(self) -> None:
        other_organization = self.create_organization(owner=self.member)
        apps = {
            organization: self.create_internal_integration(organization=organization)
            for organization in (self.sso_organization, other_organization)
        }
        token = self.create_user_auth_token(user=self.member, scope_list=["org:read"])

        def list_apps() -> set[str]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                response = self.client.get(
                    reverse("sentry-api-0-sentry-apps"),
                    {"status": "internal"},
                    HTTP_AUTHORIZATION=f"Bearer {token.token}",
                )
            assert response.status_code == 200
            return {app["uuid"] for app in response.data}

        with self.replace_range(token, token):
            assert list_apps() == {apps[other_organization].uuid}

        assert list_apps() == {app.uuid for app in apps.values()}
