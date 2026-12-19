from django.urls import reverse

from sentry.models.organizationmember import InviteStatus
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class MemberDirectoryScopeTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.team = self.create_team(organization=self.organization, members=[self.user])
        self.project = self.create_project(organization=self.organization, teams=[self.team])
        self.other_user = self.create_user()
        self.other_member = self.create_member(
            organization=self.organization, user=self.other_user, role="member", teams=[self.team]
        )
        self.invite_request = self.create_member(
            organization=self.organization,
            email="requested@example.com",
            invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value,
        )
        self.token = self.create_user_auth_token(
            user=self.user, scope_list=["member_directory:read"]
        )
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {self.token.token}"}
        self.org = {"organization_id_or_slug": self.organization.slug}

    def test_reads_members(self) -> None:
        member = {**self.org, "member_id": self.other_member.id}
        urls = [
            reverse("sentry-api-0-organization-member-index", kwargs=self.org),
            reverse("sentry-api-0-organization-member-details", kwargs=member),
            reverse(
                "sentry-api-0-organization-member-team-details",
                kwargs={**member, "team_id_or_slug": self.team.slug},
            ),
            reverse(
                "sentry-api-0-organization-user-details",
                kwargs={**self.org, "user_id": self.other_user.id},
            ),
            reverse("sentry-api-0-organization-invite-request-index", kwargs=self.org),
            reverse(
                "sentry-api-0-organization-invite-request-detail",
                kwargs={**self.org, "member_id": self.invite_request.id},
            ),
            reverse("sentry-api-0-organization-users", kwargs=self.org)
            + f"?project={self.project.id}",
        ]
        for url in urls:
            response = self.client.get(url, **self.auth)
            assert response.status_code == 200, (url, response.content)

    def test_cannot_change_members(self) -> None:
        member_url = reverse(
            "sentry-api-0-organization-member-details",
            kwargs={**self.org, "member_id": self.other_member.id},
        )
        response = self.client.delete(member_url, **self.auth)
        assert response.status_code == 403
        response = self.client.put(member_url, data={"orgRole": "admin"}, **self.auth)
        assert response.status_code == 403

        response = self.client.post(
            reverse("sentry-api-0-organization-member-index", kwargs=self.org),
            data={"email": "new@example.com", "orgRole": "member"},
            **self.auth,
        )
        assert response.status_code == 403
        response = self.client.post(
            reverse("sentry-api-0-organization-invite-request-index", kwargs=self.org),
            data={"email": "new@example.com", "orgRole": "member"},
            **self.auth,
        )
        assert response.status_code == 403
        response = self.client.put(
            reverse(
                "sentry-api-0-organization-invite-request-detail",
                kwargs={**self.org, "member_id": self.invite_request.id},
            ),
            data={"approve": 1},
            **self.auth,
        )
        assert response.status_code == 403
        response = self.client.post(
            reverse(
                "sentry-api-0-organization-member-team-details",
                kwargs={
                    **self.org,
                    "member_id": self.other_member.id,
                    "team_id_or_slug": self.team.slug,
                },
            ),
            **self.auth,
        )
        assert response.status_code == 403
