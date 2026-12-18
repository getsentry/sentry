from contextlib import AbstractContextManager

from django.urls import reverse

from sentry.auth.access import DemoOrganizationViewerAccess, from_request_org_and_scopes
from sentry.demo_mode.utils import READONLY_SCOPES
from sentry.organizations.services.organization import organization_service
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import no_silo_test


@no_silo_test
class DemoOrganizationViewerTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.demo_org = self.create_organization(owner=self.create_user())
        self.demo_team = self.create_team(organization=self.demo_org)
        self.demo_project = self.create_project(organization=self.demo_org, teams=[self.demo_team])
        self.viewer = self.create_user()
        self.login_as(self.viewer)

    def demo_options(self, **overrides: object) -> AbstractContextManager[None]:
        return override_options(
            {"demo-mode.enabled": True, "demo-mode.orgs": [self.demo_org.id], **overrides}
        )

    def test_access_is_read_only_for_non_members(self) -> None:
        org_context = organization_service.get_organization_by_id(
            id=self.demo_org.id, user_id=self.viewer.id
        )
        assert org_context is not None
        request = self.make_request(user=self.viewer)

        with self.demo_options():
            access = from_request_org_and_scopes(request=request, rpc_user_org_context=org_context)

        assert isinstance(access, DemoOrganizationViewerAccess)
        assert access.scopes == READONLY_SCOPES
        assert access.has_project_membership(self.demo_project)

    def test_reads_organization_and_projects(self) -> None:
        with self.demo_options():
            org_response = self.client.get(
                reverse("sentry-api-0-organization-details", args=[self.demo_org.slug])
            )
            projects_response = self.client.get(
                reverse("sentry-api-0-organization-projects", args=[self.demo_org.slug])
            )

        assert org_response.status_code == 200
        assert set(org_response.data["access"]) == READONLY_SCOPES
        assert projects_response.status_code == 200
        assert [p["id"] for p in projects_response.data] == [str(self.demo_project.id)]

    def test_writes_are_denied(self) -> None:
        with self.demo_options():
            response = self.client.put(
                reverse("sentry-api-0-organization-details", args=[self.demo_org.slug]),
                data={"name": "renamed"},
            )

        assert response.status_code == 403
        self.demo_org.refresh_from_db()
        assert self.demo_org.name != "renamed"

    def test_react_page_renders_without_login_redirect(self) -> None:
        with self.demo_options():
            response = self.client.get(
                reverse("sentry-organization-issue-list", args=[self.demo_org.slug])
            )

        assert response.status_code == 200

    def test_non_demo_organization_still_requires_membership(self) -> None:
        with self.demo_options(**{"demo-mode.orgs": []}):
            response = self.client.get(
                reverse("sentry-api-0-organization-details", args=[self.demo_org.slug])
            )

        assert response.status_code == 403

    def test_members_keep_their_own_access(self) -> None:
        self.create_member(organization=self.demo_org, user=self.viewer, role="manager")

        with self.demo_options():
            response = self.client.put(
                reverse("sentry-api-0-organization-details", args=[self.demo_org.slug]),
                data={"name": "renamed"},
            )

        assert response.status_code == 200
