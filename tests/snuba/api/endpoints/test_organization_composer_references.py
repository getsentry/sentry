from datetime import timedelta

from sentry.models.group import GroupStatus
from sentry.models.pullrequest import PullRequest, PullRequestLifecycleState
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.workflow_engine.types import DetectorType


class OrganizationComposerReferencesTest(APITestCase, SnubaTestCase):
    endpoint = "sentry-api-0-organization-composer-references"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.project = self.create_project(
            organization=self.organization, slug="checkout", name="Checkout"
        )

    def test_resolves_refs(self) -> None:
        group = self.store_event(
            data={"message": "payment failed", "timestamp": before_now(minutes=1).isoformat()},
            project_id=self.project.id,
        ).group
        assert group is not None
        dashboard = self.create_dashboard(organization=self.organization, title="Checkout health")
        monitor = self.create_detector(
            project=self.project, type=DetectorType.METRIC_ISSUE, name="Checkout p95"
        )
        repository = self.create_repo(
            project=self.project,
            name="example-org/example-repo",
            provider="integrations:github",
            url="https://github.com/example-org/example-repo",
        )
        pull_request = self.create_pull_request(
            repository_id=repository.id,
            organization_id=self.organization.id,
            key="42",
            title="Fix checkout",
        )
        PullRequest.objects.filter(id=pull_request.id).update(
            state=PullRequestLifecycleState.MERGED, draft=False
        )

        response = self.get_success_response(
            self.organization.slug,
            ref=[
                f"issue:{group.id}",
                f"issue:{group.qualified_short_id}",
                "project:checkout",
                f"dashboard:{dashboard.id}",
                f"monitor:{monitor.id}",
                "pullRequest:Example-Org/example-repo#42",
                "pullRequest:example-org/unknown-repo#1",
            ],
        )

        assert [issue["id"] for issue in response.data["issues"]] == [str(group.id)]
        assert response.data["issues"][0]["shortId"] == group.qualified_short_id
        assert response.data["issues"][0]["status"] == "unresolved"
        assert [project["slug"] for project in response.data["projects"]] == ["checkout"]
        assert response.data["dashboards"] == [
            {"id": str(dashboard.id), "title": "Checkout health"}
        ]
        assert response.data["monitors"][0]["id"] == str(monitor.id)
        assert response.data["monitors"][0]["project"]["slug"] == "checkout"
        assert response.data["pullRequests"] == [
            {
                "repository": "example-org/example-repo",
                "number": 42,
                "title": "Fix checkout",
                "state": "merged",
                "draft": False,
                "url": "https://github.com/example-org/example-repo/pull/42",
            }
        ]

    def test_search_by_type(self) -> None:
        timestamp = before_now(minutes=1).isoformat()
        group = self.store_event(
            data={"message": "checkout timeout", "timestamp": timestamp},
            project_id=self.project.id,
        ).group
        assert group is not None
        self.store_event(
            data={"message": "unrelated", "timestamp": timestamp},
            project_id=self.project.id,
        )
        dashboard = self.create_dashboard(organization=self.organization, title="Checkout health")
        self.create_dashboard(organization=self.organization, title="Billing")
        monitor = self.create_detector(
            project=self.project, type=DetectorType.METRIC_ISSUE, name="Checkout p95"
        )
        self.create_detector(project=self.project, name="Checkout errors")

        response = self.get_success_response(self.organization.slug, query="checkout")

        assert [issue["id"] for issue in response.data["issues"]] == [str(group.id)]
        assert [project["slug"] for project in response.data["projects"]] == ["checkout"]
        assert [d["id"] for d in response.data["dashboards"]] == [str(dashboard.id)]
        assert [m["id"] for m in response.data["monitors"]] == [str(monitor.id)]
        assert response.data["pullRequests"] == []

    def test_search_limited_to_requested_types(self) -> None:
        self.create_dashboard(organization=self.organization, title="Checkout health")

        response = self.get_success_response(
            self.organization.slug, query="checkout", type=["project"]
        )

        assert [project["slug"] for project in response.data["projects"]] == ["checkout"]
        assert response.data["dashboards"] == []
        assert response.data["issues"] == []

    def test_excludes_inaccessible_projects(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org, slug="checkout-other")
        other_group = self.create_group(project=other_project)
        other_dashboard = self.create_dashboard(organization=other_org, title="Checkout")

        response = self.get_success_response(
            self.organization.slug,
            ref=[
                f"issue:{other_group.id}",
                f"issue:{other_group.qualified_short_id}",
                "project:checkout-other",
                f"dashboard:{other_dashboard.id}",
            ],
        )

        assert response.data["issues"] == []
        assert response.data["projects"] == []
        assert response.data["dashboards"] == []

    def test_invalid_ref(self) -> None:
        response = self.get_error_response(
            self.organization.slug, ref=["release:1.0"], status_code=400
        )

        assert response.data["detail"] == "Unknown ref type: 'release'"

    def test_rejects_ids_beyond_the_primary_key_range(self) -> None:
        response = self.get_error_response(
            self.organization.slug, ref=["dashboard:9223372036854775808"], status_code=400
        )

        assert response.data["detail"] == "Invalid dashboard ref: 'dashboard:9223372036854775808'"

    def test_missing_short_id_keeps_other_issues(self) -> None:
        group = self.create_group(project=self.project)

        response = self.get_success_response(
            self.organization.slug,
            ref=[f"issue:{group.qualified_short_id}", "issue:CHECKOUT-ZZZZ"],
        )

        assert [issue["id"] for issue in response.data["issues"]] == [str(group.id)]

    def test_ignored_issue_status(self) -> None:
        group = self.create_group(project=self.project, status=GroupStatus.IGNORED)

        response = self.get_success_response(self.organization.slug, ref=[f"issue:{group.id}"])

        assert response.data["issues"][0]["status"] == "ignored"

    def test_invalid_type(self) -> None:
        response = self.get_error_response(
            self.organization.slug, query="a", type=["replay"], status_code=400
        )

        assert response.data["detail"] == '"replay" is not a valid choice.'

    def test_context_project_ranks_search_results_first(self) -> None:
        billing = self.create_project(organization=self.organization, slug="billing")
        now = before_now(minutes=1)
        checkout_group = self.store_event(
            data={"message": "timeout", "timestamp": (now - timedelta(minutes=4)).isoformat()},
            project_id=self.project.id,
        ).group
        billing_group = self.store_event(
            data={"message": "timeout", "timestamp": now.isoformat()},
            project_id=billing.id,
        ).group
        assert checkout_group is not None and billing_group is not None
        checkout_monitor = self.create_detector(
            project=self.project, type=DetectorType.METRIC_ISSUE, name="Latency"
        )
        billing_monitor = self.create_detector(
            project=billing, type=DetectorType.METRIC_ISSUE, name="Latency"
        )
        other_org_project = self.create_project(organization=self.create_organization())

        without_context = self.get_success_response(self.organization.slug, query="")
        with_context = self.get_success_response(
            self.organization.slug,
            query="",
            contextProject=[self.project.id, other_org_project.id],
        )

        assert [i["id"] for i in without_context.data["issues"]] == [
            str(billing_group.id),
            str(checkout_group.id),
        ]
        assert [i["id"] for i in with_context.data["issues"]] == [
            str(checkout_group.id),
            str(billing_group.id),
        ]
        assert [m["id"] for m in without_context.data["monitors"]] == [
            str(billing_monitor.id),
            str(checkout_monitor.id),
        ]
        assert [m["id"] for m in with_context.data["monitors"]] == [
            str(checkout_monitor.id),
            str(billing_monitor.id),
        ]
        assert [p["slug"] for p in with_context.data["projects"]][0] == "checkout"

    def test_context_ref_ranks_first_and_its_project_is_boosted(self) -> None:
        billing = self.create_project(organization=self.organization, slug="billing")
        older = self.create_dashboard(organization=self.organization, title="Checkout health")
        newer = self.create_dashboard(organization=self.organization, title="Checkout errors")
        unrelated = self.create_dashboard(organization=self.organization, title="Billing")
        checkout_monitor = self.create_detector(
            project=self.project, type=DetectorType.METRIC_ISSUE, name="Latency"
        )
        billing_monitor = self.create_detector(
            project=billing, type=DetectorType.METRIC_ISSUE, name="Latency"
        )
        group = self.create_group(project=self.project)

        response = self.get_success_response(
            self.organization.slug,
            query="",
            type=["dashboard", "monitor"],
            contextRef=[f"dashboard:{older.id}", f"issue:{group.id}"],
        )

        assert [d["id"] for d in response.data["dashboards"]] == [
            str(older.id),
            str(unrelated.id),
            str(newer.id),
        ]
        assert [m["id"] for m in response.data["monitors"]] == [
            str(checkout_monitor.id),
            str(billing_monitor.id),
        ]
        assert response.data["issues"] == []

        filtered = self.get_success_response(
            self.organization.slug,
            query="checkout",
            type=["dashboard"],
            contextRef=[f"dashboard:{unrelated.id}"],
        )

        assert [d["id"] for d in filtered.data["dashboards"]] == [str(newer.id), str(older.id)]
