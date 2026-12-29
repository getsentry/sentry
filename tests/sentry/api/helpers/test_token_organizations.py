from collections.abc import Iterable

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.auth.services.auth import AuthenticatedToken, AuthenticationContext
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import (
    all_silo_test,
    assume_test_silo_mode,
    cell_silo_test,
    control_silo_test,
)
from sentry.users.models.user import User
from sentry.users.services.user import UserFilterArgs
from sentry.users.services.user.serial import serialize_rpc_user
from sentry.users.services.user.service import user_service
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

SEER_SECRET = "seer-secret"
SCOPES = ["org:read", "project:read", "event:read"]


class TokenOrganizationsTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member = self.create_user()
        self.granted = self.create_organization(name="granted", owner=self.member)
        self.other = self.create_organization(name="other", owner=self.member)

    def create_limited_token(
        self,
        *organizations: Organization,
        user: User | None = None,
    ) -> ApiToken:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            token = ApiToken.objects.create(
                user=user or self.member, scope_list=SCOPES, all_organizations=False
            )
            for organization in organizations:
                ApiTokenOrganization.objects.create(
                    api_token=token, organization_id=organization.id
                )
            token.save()
        return token

    def request_as(self, token: ApiToken, name: str, *args: object, **query: str) -> Response:
        return self.client.get(
            reverse(name, args=args), query, HTTP_AUTHORIZATION=f"Bearer {token.token}"
        )

    def request_organization(self, token: ApiToken, organization: Organization) -> Response:
        with assume_test_silo_mode(SiloMode.CELL):
            return self.request_as(token, "sentry-api-0-organization-details", organization.slug)

    def assert_refused(self, response: Response, organization: Organization, page: str) -> None:
        assert response.status_code == 403
        # sentry-cli only prints `detail` when it is a string.
        assert response.data["detail"] == (
            f"This token doesn't have access to the organization '{organization.slug}'. "
            f"Add the organization at http://testserver/settings/account/{page}/"
        )
        assert response["WWW-Authenticate"] == 'Bearer error="token_organization_required"'


@all_silo_test
class TokenOrganizationsTest(TokenOrganizationsTestCase):
    def test_personal_token_reaches_only_its_organizations(self) -> None:
        token = self.create_limited_token(self.granted)

        assert self.request_organization(token, self.granted).status_code == 200
        self.assert_refused(
            self.request_organization(token, self.other), self.other, "api/auth-tokens"
        )

    def test_unlimited_token_reaches_every_organization(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            token = ApiToken.objects.create(user=self.member, scope_list=SCOPES)

        for organization in (self.granted, self.other):
            assert self.request_organization(token, organization).status_code == 200

    def test_app_token_reaches_only_the_organizations_of_its_authorization(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            application = ApiApplication.objects.create(owner=self.member, name="app")
            authorization = ApiAuthorization.objects.create(
                user=self.member, application=application, all_organizations=False
            )
            ApiAuthorizationOrganization.objects.create(
                api_authorization=authorization, organization_id=self.granted.id
            )
            token = ApiToken.objects.create(
                user=self.member,
                application=application,
                scope_list=SCOPES,
                all_organizations=False,
            )

        assert self.request_organization(token, self.granted).status_code == 200
        self.assert_refused(
            self.request_organization(token, self.other), self.other, "authorizations"
        )

    def test_keeps_an_organization_that_turns_on_sso(self) -> None:
        token = self.create_limited_token(self.granted)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            AuthProvider.objects.create(organization_id=self.granted.id, provider="dummy")

        assert self.request_organization(token, self.granted).status_code == 200

    def test_does_not_name_an_organization_the_user_is_not_in(self) -> None:
        token = self.create_limited_token(self.granted)
        organization = self.create_organization()

        response = self.request_organization(token, organization)

        assert response.status_code == 403
        assert organization.slug not in str(response.data)


@control_silo_test
class UserIdentitiesTest(TokenOrganizationsTestCase):
    def setUp(self) -> None:
        super().setUp()
        for organization in (self.granted, self.other):
            provider = AuthProvider.objects.create(
                organization_id=organization.id, provider="dummy"
            )
            AuthIdentity.objects.create(
                auth_provider=provider, user=self.member, ident=organization.slug
            )

    def get_identity_organizations(self, token: ApiToken) -> set[str]:
        response = self.request_as(token, "sentry-api-0-auth")
        assert response.status_code == 200
        return {identity["organization"]["slug"] for identity in response.data["identities"]}

    def test_lists_only_identities_of_granted(self) -> None:
        token = self.create_limited_token(self.granted)

        assert self.get_identity_organizations(token) == {self.granted.slug}

    def test_user_service_includes_identities_only_for_unlimited_access(self) -> None:
        rpc_user = serialize_rpc_user(self.member)
        limited = AuthenticatedToken.from_token(self.create_limited_token(self.granted))
        query: UserFilterArgs = {"user_ids": [self.member.id]}

        [user] = user_service.serialize_many(filter=query, as_user=rpc_user)
        assert "identities" not in user

        [user] = user_service.serialize_many(
            filter=query, auth_context=AuthenticationContext(user=rpc_user, auth=limited)
        )
        assert "identities" not in user

        [user] = user_service.serialize_many(
            filter=query, auth_context=AuthenticationContext(user=rpc_user)
        )
        assert len(user["identities"]) == 2

    def test_unlimited_token_lists_every_identity(self) -> None:
        token = ApiToken.objects.create(user=self.member, scope_list=SCOPES)

        assert self.get_identity_organizations(token) == {self.granted.slug, self.other.slug}


@all_silo_test
class OrganizationIndexTest(TokenOrganizationsTestCase):
    def test_lists_only_granted(self) -> None:
        response = self.request_as(
            self.create_limited_token(self.granted), "sentry-api-0-organizations"
        )

        assert response.status_code == 200
        assert [item["slug"] for item in response.data] == [self.granted.slug]

    def test_owned_lists_only_granted(self) -> None:
        response = self.request_as(
            self.create_limited_token(self.granted), "sentry-api-0-organizations", owner="1"
        )

        assert response.status_code == 200
        assert [item["organization"]["slug"] for item in response.data] == [self.granted.slug]


@cell_silo_test
class ProjectIndexTest(TokenOrganizationsTestCase):
    def create_projects(self, organizations: Iterable[Organization]) -> None:
        for organization in organizations:
            team = self.create_team(organization=organization, members=[self.member])
            self.create_project(name=organization.name, teams=[team])

    def test_lists_only_projects_of_granted(self) -> None:
        self.create_projects([self.granted, self.other])
        token = self.create_limited_token(self.granted)

        response = self.request_as(token, "sentry-api-0-projects")

        assert response.status_code == 200
        assert [p["organization"]["slug"] for p in response.data] == [self.granted.slug]


@control_silo_test
class SentryAppsTest(TokenOrganizationsTestCase):
    def test_sentry_apps_the_user_can_manage(self) -> None:
        for organization in (self.granted, self.other):
            self.create_sentry_app(name=organization.name, organization=organization)
        token = self.create_limited_token(self.granted)

        response = self.request_as(token, "sentry-api-0-sentry-apps", status="unpublished")

        assert response.status_code == 200
        assert [app["name"] for app in response.data] == [self.granted.name]

    def test_reads_a_published_app_of_an_organization_it_does_not_reach(self) -> None:
        app = self.create_sentry_app(name="app", organization=self.other, published=True)
        token = self.create_limited_token(self.granted)

        response = self.request_as(token, "sentry-api-0-sentry-app-details", app.slug)

        assert response.status_code == 200
        assert "clientSecret" not in response.data

    def test_error_names_only_granted_organizations(self) -> None:
        app = self.create_sentry_app(name="app", organization=self.create_organization())
        token = self.create_limited_token(self.granted)

        response = self.request_as(token, "sentry-api-0-sentry-app-details", app.slug)

        assert response.status_code == 403
        assert response.data["context"] == {"user_organizations": [self.granted.slug]}


class ViewerContextTestCase(TokenOrganizationsTestCase):
    def request_from_seer(
        self, name: str, *args: object, organization: Organization | None, **query: str
    ) -> Response:
        """Make a request the way Seer does when it works for the member in an organization."""
        context = ViewerContext(
            actor=Actor(type=ActorType.USER, actor_id=self.member.id),
            organization_id=organization.id if organization else None,
        )
        with override_settings(SEER_API_SHARED_SECRET=SEER_SECRET):
            return self.client.get(
                reverse(name, args=args),
                query,
                HTTP_X_VIEWER_CONTEXT=encode_viewer_context(context, key=SEER_SECRET),
            )

    def get_organization_status(
        self, target: Organization, *, organization: Organization | None
    ) -> int:
        with assume_test_silo_mode(SiloMode.CELL):
            return self.request_from_seer(
                "sentry-api-0-organization-details", target.slug, organization=organization
            ).status_code


@all_silo_test
class ViewerContextOrganizationTest(ViewerContextTestCase):
    @override_options({"api.token-organizations.enabled": True})
    def test_reaches_only_its_organization(self) -> None:
        assert self.get_organization_status(self.granted, organization=self.granted) == 200
        assert self.get_organization_status(self.other, organization=self.granted) == 403

    @override_options({"api.token-organizations.enabled": True})
    def test_reaches_every_organization_without_one(self) -> None:
        assert self.get_organization_status(self.other, organization=None) == 200

    def test_reaches_every_organization_when_off(self) -> None:
        assert self.get_organization_status(self.other, organization=self.granted) == 200

    @override_options({"api.token-organizations.enabled": True})
    def test_lists_only_its_organization(self) -> None:
        response = self.request_from_seer("sentry-api-0-organizations", organization=self.granted)
        assert [item["slug"] for item in response.data] == [self.granted.slug]

        response = self.request_from_seer(
            "sentry-api-0-organizations", organization=self.granted, owner="1"
        )
        assert [item["organization"]["slug"] for item in response.data] == [self.granted.slug]


@cell_silo_test
class ViewerContextProjectsTest(ViewerContextTestCase):
    @override_options({"api.token-organizations.enabled": True})
    def test_lists_only_projects_of_its_organization(self) -> None:
        for organization in (self.granted, self.other):
            team = self.create_team(organization=organization, members=[self.member])
            self.create_project(name=organization.name, teams=[team])

        response = self.request_from_seer("sentry-api-0-projects", organization=self.granted)

        assert [p["organization"]["slug"] for p in response.data] == [self.granted.slug]


@control_silo_test
class ViewerContextSentryAppsTest(ViewerContextTestCase):
    @override_options({"api.token-organizations.enabled": True})
    def test_reads_a_published_app_of_another_organization(self) -> None:
        app = self.create_sentry_app(name="app", organization=self.other, published=True)

        response = self.request_from_seer(
            "sentry-api-0-sentry-app-details", app.slug, organization=self.granted
        )

        assert response.status_code == 200
        assert "clientSecret" not in response.data


class ViewerContextUserTestCase(ViewerContextTestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CONTROL):
            for organization in (self.granted, self.other):
                provider = AuthProvider.objects.create(
                    organization_id=organization.id, provider="dummy"
                )
                AuthIdentity.objects.create(
                    auth_provider=provider, user=self.member, ident=organization.slug
                )

    def request_user(self, name: str) -> Response:
        response = self.request_from_seer(name, "me", organization=self.granted)
        assert response.status_code == 200
        return response


@cell_silo_test
class ViewerContextUserOrganizationsTest(ViewerContextUserTestCase):
    @override_options({"api.token-organizations.enabled": True})
    def test_lists_only_its_organization(self) -> None:
        response = self.request_user("sentry-api-0-user-organizations")
        assert [org["slug"] for org in response.data] == [self.granted.slug]


@control_silo_test
class ViewerContextUserDataTest(ViewerContextUserTestCase):
    @override_options({"api.token-organizations.enabled": True})
    def test_lists_only_integrations_of_its_organization(self) -> None:
        for organization in (self.granted, self.other):
            self.create_integration(
                organization=organization, provider="github", external_id=organization.slug
            )

        response = self.request_user("sentry-api-0-user-organization-integrations")
        assert {item["organizationId"] for item in response.data} == {self.granted.id}

    @override_options({"api.token-organizations.enabled": True})
    def test_lists_only_identities_of_its_organization(self) -> None:
        response = self.request_user("sentry-api-0-user-identity-config")
        assert [item["organization"]["slug"] for item in response.data] == [self.granted.slug]

        response = self.request_user("sentry-api-0-user-details")
        assert [item["organization"]["slug"] for item in response.data["identities"]] == [
            self.granted.slug
        ]

    def test_lists_every_identity_when_off(self) -> None:
        response = self.request_user("sentry-api-0-user-identity-config")
        assert len(response.data) == 2


@control_silo_test
class TokenOrganizationCreateTest(TokenOrganizationsTestCase):
    def test_limited_token_cannot_create_an_organization(self) -> None:
        token = self.create_limited_token(self.granted)
        with assume_test_silo_mode(SiloMode.CONTROL):
            token.update(scope_list=["org:write"])

        response = self.client.post(
            reverse("sentry-api-0-organizations"),
            {"name": "new"},
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )

        assert response.status_code == 403


class TokenOrganizationRedirectTest(TokenOrganizationsTestCase):
    def test_home_redirects_to_a_granted_organization(self) -> None:
        # `granted` comes first in the user's organizations.
        for organization in (self.granted, self.other):
            token = self.create_limited_token(organization)

            response = self.client.get("/", HTTP_AUTHORIZATION=f"Bearer {token.token}")

            assert response.status_code == 302
            assert organization.slug in response["Location"]
