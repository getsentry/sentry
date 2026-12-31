from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import (
    all_silo_test,
    assume_test_silo_mode,
    cell_silo_test,
    control_silo_test,
)
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

SEER_SECRET = "seer-secret"


class ViewerContextTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member = self.create_user()
        self.granted = self.create_organization(name="granted", owner=self.member)
        self.other = self.create_organization(name="other", owner=self.member)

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
