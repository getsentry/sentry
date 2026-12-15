from collections.abc import Sequence

from django.test import override_settings
from django.urls import reverse

from sentry.explore.models import ExploreSavedQuery
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

SAVED_QUERY_SCOPES = ["saved_query:read", "saved_query:write"]
# Prebuilt queries are listed for everyone, so the assertions only look at these.
TEST_QUERY_NAMES = {"linked", "unlinked", "projectless"}


@override_settings(SEER_API_SHARED_SECRET="service-account-secret")
@with_feature(
    {"organizations:visibility-explore-view": True, "organizations:service-accounts": True}
)
class ExploreSavedQueryProjectScopeTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user)
        self.member_team = self.create_team(organization=self.org)
        self.linked_project = self.create_project(organization=self.org, teams=[self.member_team])
        self.unlinked_project = self.create_project(
            organization=self.org, teams=[self.create_team(organization=self.org)]
        )
        self.linked_query = self.create_explore_saved_query(
            organization=self.org,
            projects=[self.linked_project],
            created_by_id=self.user.id,
            name="linked",
        )
        self.unlinked_query = self.create_explore_saved_query(
            organization=self.org,
            projects=[self.unlinked_project],
            created_by_id=self.user.id,
            name="unlinked",
        )
        self.projectless_query = self.create_explore_saved_query(
            organization=self.org, created_by_id=self.user.id, name="projectless"
        )
        self.headers: dict[str, str] = {}

    def close_membership(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()

    def act_as_service_account(self, scopes: Sequence[str], all_projects: bool = False) -> None:
        service_account = self.create_service_account(
            organization=self.org,
            scope_list=scopes,
            project_ids=[self.linked_project.id],
            all_projects=all_projects,
        )
        self.headers = {
            "HTTP_X_VIEWER_CONTEXT": encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                    organization_id=self.org.id,
                ),
                key="service-account-secret",
            )
        }

    def act_as_member(self) -> None:
        member = self.create_user()
        self.create_member(
            user=member, organization=self.org, role="member", teams=[self.member_team]
        )
        self.login_as(member)

    def listed_names(self) -> set[str]:
        response = self.client.get(
            reverse("sentry-api-0-explore-saved-queries", args=[self.org.slug]), **self.headers
        )
        assert response.status_code == 200, response.content
        return {query["name"] for query in response.data} & TEST_QUERY_NAMES

    def detail_status(self, method: str, query: ExploreSavedQuery) -> int:
        url = reverse("sentry-api-0-explore-saved-query-detail", args=[self.org.slug, query.id])
        return getattr(self.client, method)(url, **self.headers).status_code

    def test_limited_service_account_without_org_write_in_open_org(self) -> None:
        self.act_as_service_account(SAVED_QUERY_SCOPES)

        assert self.listed_names() == {"linked"}
        assert self.detail_status("get", self.linked_query) == 200
        assert self.detail_status("get", self.unlinked_query) == 403
        assert self.detail_status("get", self.projectless_query) == 403
        assert self.detail_status("delete", self.projectless_query) == 403
        assert ExploreSavedQuery.objects.filter(id=self.projectless_query.id).exists()

    def test_limited_service_account_with_org_write_in_closed_org(self) -> None:
        self.close_membership()
        self.act_as_service_account([*SAVED_QUERY_SCOPES, "org:write"])

        assert self.listed_names() == {"linked"}
        assert self.detail_status("get", self.unlinked_query) == 403
        assert self.detail_status("get", self.projectless_query) == 403
        assert self.detail_status("delete", self.projectless_query) == 403
        assert ExploreSavedQuery.objects.filter(id=self.projectless_query.id).exists()

    def test_limited_service_account_with_org_write_in_open_org(self) -> None:
        self.act_as_service_account([*SAVED_QUERY_SCOPES, "org:write"])

        assert self.listed_names() == {"linked"}
        assert self.detail_status("get", self.unlinked_query) == 403
        assert self.detail_status("get", self.projectless_query) == 403

    def test_all_projects_service_account(self) -> None:
        self.act_as_service_account([*SAVED_QUERY_SCOPES, "org:write"], all_projects=True)

        assert self.listed_names() == {"linked", "unlinked", "projectless"}
        assert self.detail_status("get", self.unlinked_query) == 200
        assert self.detail_status("get", self.projectless_query) == 200

    def test_all_projects_service_account_without_org_write_in_open_org(self) -> None:
        self.act_as_service_account(SAVED_QUERY_SCOPES, all_projects=True)

        assert self.listed_names() == {"linked", "unlinked", "projectless"}
        assert self.detail_status("get", self.unlinked_query) == 200
        assert self.detail_status("get", self.projectless_query) == 200

    def test_all_projects_service_account_without_org_write_in_closed_org(self) -> None:
        self.close_membership()
        self.act_as_service_account(SAVED_QUERY_SCOPES, all_projects=True)

        assert self.listed_names() == {"linked", "unlinked", "projectless"}
        assert self.detail_status("get", self.projectless_query) == 200

    def test_member_in_open_org(self) -> None:
        self.act_as_member()

        assert self.listed_names() == {"linked", "unlinked", "projectless"}
        assert self.detail_status("get", self.unlinked_query) == 200
        assert self.detail_status("get", self.projectless_query) == 200

    def test_member_in_closed_org(self) -> None:
        self.close_membership()
        self.act_as_member()

        assert self.listed_names() == {"linked"}
        assert self.detail_status("get", self.unlinked_query) == 403
        assert self.detail_status("get", self.projectless_query) == 403
