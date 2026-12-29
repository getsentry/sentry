from django.urls import reverse

from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class ProjectMetaScopeTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.team = self.create_team(organization=self.organization, members=[self.user])
        self.project = self.create_project(organization=self.organization, teams=[self.team])
        self.token = self.create_user_auth_token(user=self.user, scope_list=["project_meta:read"])
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {self.token.token}"}

    def get_urls(self) -> list[str]:
        org = {"organization_id_or_slug": self.organization.slug}
        project = {**org, "project_id_or_slug": self.project.slug}
        return [
            reverse("sentry-api-0-organization-projects", kwargs=org),
            reverse("sentry-api-0-organization-projects-count", kwargs=org),
            reverse("sentry-api-0-organization-sent-first-event", kwargs=org),
            reverse(
                "sentry-api-0-team-project-index",
                kwargs={**org, "team_id_or_slug": self.team.slug},
            ),
            reverse("sentry-api-0-project-details", kwargs=project),
            reverse("sentry-api-0-project-overview", kwargs=project),
        ]

    def test_reads_projects(self) -> None:
        for url in self.get_urls():
            response = self.client.get(url, **self.auth)
            assert response.status_code == 200, (url, response.content)

    def test_cannot_change_projects(self) -> None:
        org = {"organization_id_or_slug": self.organization.slug}
        details_url = reverse(
            "sentry-api-0-project-details",
            kwargs={**org, "project_id_or_slug": self.project.slug},
        )
        response = self.client.put(details_url, data={"isBookmarked": True}, **self.auth)
        assert response.status_code == 403
        response = self.client.delete(details_url, **self.auth)
        assert response.status_code == 403

        response = self.client.post(
            reverse("sentry-api-0-organization-projects", kwargs=org),
            data={"name": "new-project"},
            **self.auth,
        )
        assert response.status_code == 403
        response = self.client.post(
            reverse(
                "sentry-api-0-team-project-index",
                kwargs={**org, "team_id_or_slug": self.team.slug},
            ),
            data={"name": "new-project"},
            **self.auth,
        )
        assert response.status_code == 403

    def test_hides_security_token(self) -> None:
        self.project.update_option("sentry:token", "source-token")
        response = self.client.get(
            reverse(
                "sentry-api-0-project-details",
                kwargs={
                    "organization_id_or_slug": self.organization.slug,
                    "project_id_or_slug": self.project.slug,
                },
            ),
            **self.auth,
        )
        assert response.status_code == 200
        assert response.data["securityToken"] == ""
