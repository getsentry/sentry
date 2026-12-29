from django.urls import reverse

from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OrganizationMetaScopeTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.team = self.create_team(organization=self.organization, members=[self.user])
        self.project = self.create_project(organization=self.organization, teams=[self.team])
        token = self.create_user_auth_token(user=self.user, scope_list=["organization_meta:read"])
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}
        self.org_kwargs = {"organization_id_or_slug": self.organization.slug}

    def test_reads_organization(self) -> None:
        for name in (
            "sentry-api-0-organization-details",
            "sentry-api-0-organization-avatar",
            "sentry-api-0-organization-onboardingtasks",
        ):
            response = self.client.get(reverse(name, kwargs=self.org_kwargs), **self.auth)
            assert response.status_code == 200, (name, response.content)

    def test_details_are_not_the_summary(self) -> None:
        response = self.client.get(
            reverse("sentry-api-0-organization-details", kwargs=self.org_kwargs), **self.auth
        )
        assert response.status_code == 200
        assert "requiresSso" in response.data
        assert [p["slug"] for p in response.data["projects"]] == [self.project.slug]

    def test_cannot_change_organization(self) -> None:
        details_url = reverse("sentry-api-0-organization-details", kwargs=self.org_kwargs)
        response = self.client.put(details_url, data={"name": "renamed"}, **self.auth)
        assert response.status_code == 403
        response = self.client.delete(details_url, **self.auth)
        assert response.status_code == 403

        response = self.client.put(
            reverse("sentry-api-0-organization-avatar", kwargs=self.org_kwargs),
            data={"avatar_type": "letter_avatar"},
            **self.auth,
        )
        assert response.status_code == 403

        response = self.client.post(
            reverse("sentry-api-0-organization-onboardingtasks", kwargs=self.org_kwargs),
            data={"task": "create_project", "status": "complete"},
            **self.auth,
        )
        assert response.status_code == 403
