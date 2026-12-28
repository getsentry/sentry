from collections.abc import Iterable

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response

from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiorganizationgrant import ApiOrganizationGrant
from sentry.models.apitoken import ApiToken
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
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
        identity: AuthIdentity | None = None,
    ) -> ApiToken:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            token = ApiToken.objects.create(
                user=user or self.member, scope_list=SCOPES, all_organizations=False
            )
            for organization in organizations:
                ApiOrganizationGrant.objects.create(
                    api_token=token, organization_id=organization.id, sso_identity=identity
                )
            token.save()
        return token

    def require_sso(self, organization: Organization, user: User) -> AuthIdentity:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            provider = AuthProvider.objects.create(
                organization_id=organization.id, provider="dummy"
            )
            identity = AuthIdentity.objects.create(
                auth_provider=provider, user=user, ident=str(user.id), last_verified=timezone.now()
            )
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=organization.id, user_id=user.id
            )
            setattr(member.flags, "sso:linked", True)
            member.save()
        return identity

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
            ApiOrganizationGrant.objects.create(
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

    def test_does_not_name_an_organization_the_user_is_not_in(self) -> None:
        token = self.create_limited_token(self.granted)
        organization = self.create_organization()

        response = self.request_organization(token, organization)

        assert response.status_code == 403
        assert organization.slug not in str(response.data)


@all_silo_test
class TokenOrganizationsSsoTest(TokenOrganizationsTestCase):
    def test_requires_a_grant_made_with_the_current_identity(self) -> None:
        before_sso = self.create_limited_token(self.granted)
        identity = self.require_sso(self.granted, self.member)
        with_sso = self.create_limited_token(self.granted, identity=identity)

        self.assert_refused(
            self.request_organization(before_sso, self.granted), self.granted, "api/auth-tokens"
        )
        assert self.request_organization(with_sso, self.granted).status_code == 200

    def test_ends_when_the_identity_is_removed(self) -> None:
        identity = self.require_sso(self.granted, self.member)
        token = self.create_limited_token(self.granted, identity=identity)

        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            identity.delete()
        # Cells remove their copy of the identity in this job.
        with self.tasks(), assume_test_silo_mode(SiloMode.CELL):
            schedule_hybrid_cloud_foreign_key_jobs()

        assert self.request_organization(token, self.granted).status_code == 403

    def test_ignores_sso_that_is_not_required(self) -> None:
        self.require_sso(self.granted, self.member)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            provider = AuthProvider.objects.get(organization_id=self.granted.id)
            provider.flags.allow_unlinked = True
            provider.save()
        token = self.create_limited_token(self.granted)

        assert self.request_organization(token, self.granted).status_code == 200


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

    def test_requires_current_sso(self) -> None:
        self.create_projects([self.granted])
        token = self.create_limited_token(self.granted)
        self.require_sso(self.granted, self.member)

        response = self.request_as(token, "sentry-api-0-projects")

        assert response.status_code == 200
        assert response.data == []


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
