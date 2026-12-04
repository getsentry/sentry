from typing import Any

import pytest
from django.test import override_settings
from django.urls import reverse

from sentry.core.endpoints.organization_projects import get_dataset
from sentry.models.apikey import ApiKey
from sentry.models.project import Project
from sentry.silo.base import SiloMode
from sentry.snuba import discover
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

pytestmark = [pytest.mark.sentry_metrics, requires_snuba]


@pytest.mark.parametrize("dataset", ["", "discover", "metrics", "metricsEnhanced"])
def test_error_stats_dataset_aliases(dataset: str) -> None:
    assert get_dataset(dataset) is discover


class OrganizationProjectsTestBase(APITestCase):
    endpoint = "sentry-api-0-organization-projects"

    @staticmethod
    def check_valid_response(response: Any, expected_projects: list[Project]) -> None:
        assert [project.id for project in expected_projects] == [
            int(project_resp["id"]) for project_resp in response.data
        ]

    def test_api_key(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.organization.id, scope_list=["org:read"]
            )

        project = self.create_project(teams=[self.team])

        path = reverse(self.endpoint, args=[self.organization.slug])
        response = self.client.get(
            path,
            HTTP_AUTHORIZATION=self.create_basic_auth_header(key.key),
        )
        self.check_valid_response(response, [project])

    def _projects_no_member_of_the_caller_is_on(self) -> None:
        self.create_project(organization=self.organization, teams=[])
        invite_team = self.create_team(organization=self.organization)
        self.create_member(
            organization=self.organization, email="invited@example.com", teams=[invite_team]
        )
        self.create_project(organization=self.organization, teams=[invite_team])

    def test_api_key_is_member_matches_no_projects(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.organization.id, scope_list=["org:read"]
            )
        self._projects_no_member_of_the_caller_is_on()

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"query": "is_member:1"},
            HTTP_AUTHORIZATION=self.create_basic_auth_header(key.key),
        )

        assert response.status_code == 200, response.content
        assert response.data == []

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_without_open_membership_sees_linked_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        linked = self.create_project(teams=[self.team])
        self.create_project(teams=[self.team])
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "project:read"],
            project_ids=[linked.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 200, response.content
        assert [int(project["id"]) for project in response.data] == [linked.id]
        assert response.data[0]["hasAccess"] is True

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_sees_projects_without_a_team(self) -> None:
        teamless = self.create_project(organization=self.organization, teams=[])
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "project:read"],
            project_ids=[teamless.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 200, response.content
        assert teamless.id in [int(project["id"]) for project in response.data]

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_is_member_of_no_projects(self) -> None:
        project = self.create_project(teams=[self.team])
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "project:read"],
            project_ids=[project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"query": "is_member:1"},
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 200, response.content
        assert response.data == []


class OrganizationProjectsTest(OrganizationProjectsTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_simple(self) -> None:
        project = self.create_project(teams=[self.team])

        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project])
        assert self.client.session["activeorg"] == self.organization.slug

    def test_superuser(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)
        project = self.create_project(teams=[self.team])

        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project])

    def test_staff(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)
        project = self.create_project(teams=[self.team])

        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project])

    def test_with_stats(self) -> None:
        projects = [self.create_project(teams=[self.team])]

        response = self.get_success_response(
            self.organization.slug, qs_params={"statsPeriod": "24h"}
        )
        self.check_valid_response(response, projects)
        assert "stats" in response.data[0]

        response = self.get_success_response(
            self.organization.slug, qs_params={"statsPeriod": "14d"}
        )
        self.check_valid_response(response, projects)
        assert "stats" in response.data[0]

        response = self.get_success_response(self.organization.slug, qs_params={"statsPeriod": ""})
        self.check_valid_response(response, projects)
        assert "stats" not in response.data[0]

        self.get_error_response(
            self.organization.slug, qs_params={"statsPeriod": "48h"}, status_code=400
        )

    def test_staff_with_stats(self) -> None:
        projects = [self.create_project(teams=[self.team])]

        # disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"statsPeriod": "24h", "transactionStats": "1", "sessionStats": "1"},
        )
        self.check_valid_response(response, projects)

        assert "stats" in response.data[0]
        assert "transactionStats" in response.data[0]
        assert "sessionStats" in response.data[0]

    def test_superuser_with_stats(self) -> None:
        projects = [self.create_project(teams=[self.team])]

        # disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"statsPeriod": "24h", "transactionStats": "1", "sessionStats": "1"},
        )
        self.check_valid_response(response, projects)

        assert "stats" in response.data[0]
        assert "transactionStats" in response.data[0]
        assert "sessionStats" in response.data[0]

    def test_no_stats_if_no_project_access(self) -> None:
        projects = [self.create_project(teams=[self.team])]

        # disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # user has no access to the first project
        user_no_team = self.create_user(is_superuser=False)
        self.create_member(
            user=user_no_team, organization=self.organization, role="member", teams=[]
        )
        self.login_as(user_no_team)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"statsPeriod": "24h", "transactionStats": "1", "sessionStats": "1"},
        )
        self.check_valid_response(response, projects)

        assert "stats" not in response.data[0]
        assert "transactionStats" not in response.data[0]
        assert "sessionStats" not in response.data[0]

    def test_search(self) -> None:
        project = self.create_project(teams=[self.team], name="bar", slug="bar")

        response = self.get_success_response(self.organization.slug, qs_params={"query": "bar"})
        self.check_valid_response(response, [project])

        response = self.get_success_response(self.organization.slug, qs_params={"query": "baz"})
        self.check_valid_response(response, [])

    def test_search_by_ids(self) -> None:
        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        project_foo = self.create_project(teams=[self.team], name="foo", slug="foo")
        self.create_project(teams=[self.team], name="baz", slug="baz")

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"id:{project_foo.id}"}
        )
        self.check_valid_response(response, [project_foo])

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"id:{project_bar.id} id:{project_foo.id}"}
        )
        self.check_valid_response(response, [project_bar, project_foo])

    def test_search_by_ids_invalid(self) -> None:
        response = self.get_error_response(self.organization.slug, qs_params={"query": "id:"})
        assert response.status_code == 400

        response = self.get_error_response(self.organization.slug, qs_params={"query": "id:bababa"})
        assert response.status_code == 400

    def test_search_by_slugs(self) -> None:
        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        project_foo = self.create_project(teams=[self.team], name="foo", slug="foo")
        self.create_project(teams=[self.team], name="baz", slug="baz")

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"slug:{project_foo.slug}"}
        )
        self.check_valid_response(response, [project_foo])

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"query": f"slug:{project_bar.slug} slug:{project_foo.slug}"},
        )
        self.check_valid_response(response, [project_bar, project_foo])

    def test_bookmarks_appear_first_across_pages(self) -> None:
        projects = [
            self.create_project(teams=[self.team], name=i, slug=f"project-{i}") for i in range(3)
        ]
        projects.sort(key=lambda project: project.slug)

        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project for project in projects])

        response = self.get_success_response(self.organization.slug, qs_params={"per_page": "2"})
        self.check_valid_response(response, [project for project in projects[:2]])

        self.create_project_bookmark(projects[-1], user=self.user)
        # Move the bookmarked project to the front
        projects.insert(0, projects.pop())
        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project for project in projects])

        # Make sure that it's at the front when on the second page as well
        response = self.get_success_response(self.organization.slug, qs_params={"per_page": "2"})
        self.check_valid_response(response, [project for project in projects[:2]])

        # Make sure that other user's bookmarks don't interfere with this user
        other_user = self.create_user()
        self.create_project_bookmark(projects[1], user=other_user)
        response = self.get_success_response(self.organization.slug)
        self.check_valid_response(response, [project for project in projects])

    def test_team_filter(self) -> None:
        other_team = self.create_team(organization=self.organization)

        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        project_foo = self.create_project(teams=[other_team], name="foo", slug="foo")
        project_baz = self.create_project(teams=[other_team], name="baz", slug="baz")

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"team:{self.team.slug}"}
        )
        self.check_valid_response(response, [project_bar])

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"!team:{self.team.slug}"}
        )
        self.check_valid_response(response, [project_baz, project_foo])

    def test_all_projects(self) -> None:
        other_team = self.create_team(organization=self.organization)

        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        project_foo = self.create_project(teams=[other_team], name="foo", slug="foo")
        project_baz = self.create_project(teams=[other_team], name="baz", slug="baz")
        sorted_projects = [project_bar, project_baz, project_foo]

        response = self.get_success_response(
            self.organization.slug, qs_params={"all_projects": "1", "per_page": "1"}
        )
        # Verify all projects in the org are returned in sorted order
        self.check_valid_response(response, sorted_projects)

    def test_all_projects_collapse(self) -> None:
        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        sorted_projects = [project_bar]

        response = self.get_success_response(
            self.organization.slug, qs_params={"all_projects": "1", "collapse": "latestDeploy"}
        )
        # Verify all projects in the org are returned in sorted order
        self.check_valid_response(response, sorted_projects)
        assert "latestDeploy" not in response.data[0]

    def test_collapse_documented_values(self) -> None:
        project = self.create_project(teams=[self.team], name="bar", slug="bar")

        response = self.get_success_response(self.organization.slug)
        assert "latestDeploys" in response.data[0]

        response = self.get_success_response(
            self.organization.slug, qs_params={"collapse": ["latestDeploys", "unusedFeatures"]}
        )
        self.check_valid_response(response, [project])
        assert "latestDeploys" not in response.data[0]

    def test_user_projects(self) -> None:
        self.foo_user = self.create_user("foo@example.com")
        self.login_as(user=self.foo_user)

        other_team = self.create_team(organization=self.organization)

        project_bar = self.create_project(teams=[self.team], name="bar", slug="bar")
        self.create_project(teams=[other_team], name="foo", slug="foo")
        self.create_project(teams=[other_team], name="baz", slug="baz")

        # Make foo_user a part of the org and self.team
        self.create_member(organization=self.organization, user=self.foo_user, teams=[self.team])

        foo_user_projects = [project_bar]

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "is_member:1"}
        )
        # Verify projects that were returned were foo_users projects
        self.check_valid_response(response, foo_user_projects)

    def test_expand_context_options(self) -> None:
        self.project1 = self.create_project(slug="project-1", name="project 1", teams=[self.team])
        self.project2 = self.create_project(slug="project-2", name="project 2", teams=[self.team])
        self.project1.update_option("quotas:spike-protection-disabled", True)
        self.project1.update_option("sentry:token", 1)
        self.project1.update_option(
            "sentry:symbol_sources", '[{"type":"s3","secret_key":"source-secret"}]'
        )
        self.project1.update_option("sentry:random", "hi")

        response = self.get_success_response(self.organization.slug, qs_params={"options": "true"})
        assert "options" not in response.data[0]
        assert "options" not in response.data[1]

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "options": [
                    "quotas:spike-protection-disabled",
                    "sentry:token",
                    "sentry:symbol_sources",
                    "sentry:random",
                ]
            },
        )

        assert response.data[0]["options"] == {
            "quotas:spike-protection-disabled": True,
        }
        assert not response.data[1].get("options")


class OrganizationProjectsCountTest(APITestCase):
    endpoint = "sentry-api-0-organization-projects-count"

    def setUp(self) -> None:
        super().setUp()
        self.foo_user = self.create_user("foo@example.com")
        self.login_as(user=self.foo_user)

    def test_api_key_has_no_projects_of_its_own(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.organization.id, scope_list=["org:read"]
            )
        self.create_project(organization=self.organization, teams=[])
        invite_team = self.create_team(organization=self.organization)
        self.create_member(
            organization=self.organization, email="invited@example.com", teams=[invite_team]
        )
        self.create_project(organization=self.organization, teams=[invite_team])

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"get_counts": "1"},
            HTTP_AUTHORIZATION=self.create_basic_auth_header(key.key),
        )

        assert response.status_code == 200, response.content
        assert response.data == {"allProjects": 2, "myProjects": 0}

    def test_project_count(self) -> None:
        other_team = self.create_team(organization=self.organization)

        self.create_project(teams=[self.team], name="bar", slug="bar")
        self.create_project(teams=[self.team], name="bar1", slug="bar1")
        self.create_project(teams=[self.team], name="bar2", slug="bar2")
        self.create_project(teams=[self.team], name="bar3", slug="bar3")
        self.create_project(teams=[other_team], name="foo", slug="foo")
        self.create_project(teams=[other_team], name="baz", slug="baz")

        # Make foo_user a part of the org and self.team
        self.create_member(organization=self.organization, user=self.foo_user, teams=[self.team])

        response = self.get_success_response(self.organization.slug, qs_params={"get_counts": "1"})
        assert response.data == {"allProjects": 6, "myProjects": 4}

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_has_no_projects_of_its_own(self) -> None:
        project = self.create_project(teams=[self.team])
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], project_ids=[project.id]
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 200, response.content
        assert response.data == {"allProjects": 1, "myProjects": 0}
