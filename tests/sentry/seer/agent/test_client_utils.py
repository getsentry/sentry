from typing import Any
from unittest import mock

import meteorjson as orjson
import pytest
from django.test import override_settings
from urllib3.connectionpool import ConnectionPool
from urllib3.exceptions import MaxRetryError, ProtocolError, ReadTimeoutError

from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.rpc.service import RpcRemoteException
from sentry.models.organizationmember import OrganizationMember
from sentry.models.repository import Repository
from sentry.seer.agent.client_utils import (
    _normalize_wildcard_operators,
    _sanitize_json_strings,
    collect_user_org_context,
    enqueue_seer_run,
    fetch_run_statuses,
    get_agent_state_from_pr_id,
    has_seer_agent_access_with_detail,
    snapshot_to_markdown,
)
from sentry.seer.models import SeerUnavailableError
from sentry.seer.models.run import SeerRunType
from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import TestCase
from sentry.testutils.requests import make_request


@override_settings(SENTRY_SELF_HOSTED=False)
class TestHasSeerAgentAccessWithDetail(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user)
        self.org.flags.allow_joinleave = True
        self.org.save()

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_denied_on_self_hosted(self) -> None:
        result = has_seer_agent_access_with_detail(self.org, self.user)
        assert result == (False, "Seer is not available on this installation.")

    def test_hide_ai_features_option_set(self) -> None:
        self.org.update_option("sentry:hide_ai_features", True)
        result = has_seer_agent_access_with_detail(self.org, self.user)
        assert result == (False, "AI features are disabled for this organization.")

    def test_no_explorer_flag_enabled(self) -> None:
        result = has_seer_agent_access_with_detail(self.org, self.user)
        assert result == (False, "Feature flag not enabled")

    def test_seer_explorer_flag_enabled(self) -> None:
        with self.feature({"organizations:seer-explorer": True}):
            result = has_seer_agent_access_with_detail(self.org, self.user)
        assert result == (True, None)

    def test_allow_joinleave_disabled(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        with self.feature({"organizations:seer-explorer": True}):
            result = has_seer_agent_access_with_detail(self.org, self.user)
        assert result == (
            False,
            "Organization does not have open team membership enabled. Seer requires this to aggregate context across all projects and allow members to ask questions freely.",
        )


class CollectUserOrgContextTest(TestCase):
    """Test the collect_user_org_context helper function"""

    def setUp(self) -> None:
        super().setUp()
        self.project1 = self.create_project(
            organization=self.organization, teams=[self.team], slug="project-1"
        )
        self.project2 = self.create_project(
            organization=self.organization, teams=[self.team], slug="project-2"
        )
        self.other_team = self.create_team(organization=self.organization, slug="other-team")
        self.other_project = self.create_project(
            organization=self.organization, teams=[self.other_team], slug="other-project"
        )

    def test_collect_context_with_member(self) -> None:
        """Test context collection for a user who is an organization member"""
        self.user.name = "Alice"
        context = collect_user_org_context(self.user, self.organization)

        assert context is not None
        assert context["org_slug"] == self.organization.slug
        assert context.get("user_id") == self.user.id
        assert context.get("user_name") == self.user.name
        assert context.get("user_email") == self.user.email
        assert context.get("user_timezone") is None  # No timezone set by default
        assert context.get("user_ip") is None  # No IP address set by default

        # Should have exactly one team
        assert "user_teams" in context
        assert len(context["user_teams"]) == 1
        assert context["user_teams"][0]["slug"] == self.team.slug

        # User projects should include project1 and project2 (both on self.team)
        assert "user_projects" in context
        user_project_slugs = {p["slug"] for p in context["user_projects"]}
        assert user_project_slugs == {"project-1", "project-2"}

        # All org projects should include all 3 projects
        assert "all_org_projects" in context
        all_project_slugs = {p["slug"] for p in context["all_org_projects"]}
        assert all_project_slugs == {"project-1", "project-2", "other-project"}
        all_project_ids = {p["id"] for p in context["all_org_projects"]}
        assert all_project_ids == {self.project1.id, self.project2.id, self.other_project.id}

    @mock.patch("sentry.seer.agent.client_utils.user_option_service.get_many", return_value=[])
    def test_skip_project_and_team_queries(self, mock_options: mock.MagicMock) -> None:
        user = self.user
        organization = self.organization
        with self.assertNumQueries(0):
            context = collect_user_org_context(user, organization, include_projects_and_teams=False)

        mock_options.assert_called_once_with(filter={"user_ids": [user.id], "key": "timezone"})
        assert context["user_id"] == user.id
        assert "all_org_projects" not in context
        assert "user_projects" not in context
        assert "user_teams" not in context

    def test_collect_context_with_multiple_teams(self) -> None:
        """Test context collection for a user in multiple teams"""
        team2 = self.create_team(organization=self.organization, slug="team-2")
        member = OrganizationMember.objects.get(
            organization=self.organization, user_id=self.user.id
        )
        with unguarded_write(using="default"):
            member.teams.add(team2)

        context = collect_user_org_context(self.user, self.organization)

        assert context is not None
        assert "user_teams" in context
        team_slugs = {t["slug"] for t in context["user_teams"]}
        assert team_slugs == {self.team.slug, "team-2"}

    def test_collect_context_with_no_teams(self) -> None:
        """Test context collection for a member with no team membership"""
        member = OrganizationMember.objects.get(
            organization=self.organization, user_id=self.user.id
        )
        # Remove user from all teams
        with unguarded_write(using="default"):
            member.teams.clear()

        context = collect_user_org_context(self.user, self.organization)

        assert context is not None
        assert context.get("user_teams") == []
        assert context.get("user_projects") == []
        # All org projects should still be present
        assert "all_org_projects" in context
        all_project_slugs = {p["slug"] for p in context["all_org_projects"]}
        assert all_project_slugs == {"project-1", "project-2", "other-project"}

    def test_collect_context_with_non_member_returns_default(self) -> None:
        """Test context collection for a user who is not an organization member"""
        other_user = self.create_user()
        context = collect_user_org_context(other_user, self.organization)

        all_project_slugs = {p["slug"] for p in context["all_org_projects"]}
        assert context == {
            "org_slug": self.organization.slug,
            "all_org_projects": context["all_org_projects"],
        }
        assert all_project_slugs == {"project-1", "project-2", "other-project"}

    def test_collect_context_with_timezone(self) -> None:
        """Test context collection includes user's timezone setting"""
        from sentry.users.services.user_option import user_option_service

        user_option_service.set_option(
            user_id=self.user.id, key="timezone", value="America/Los_Angeles"
        )

        context = collect_user_org_context(self.user, self.organization)

        assert context is not None
        assert context.get("user_timezone") == "America/Los_Angeles"

    def test_collect_context_with_request(self) -> None:
        """Test context collection includes request metadata like IP address"""
        request, _ = make_request()
        context = collect_user_org_context(self.user, self.organization, request=request)

        assert context is not None
        assert context.get("user_ip") == request.META.get("REMOTE_ADDR")

    def test_collect_context_populates_repos(self) -> None:
        """Seer project preference repos are populated from SeerProjectRepository."""
        repo1 = self.create_repo(
            project=self.project1,
            name="acme/project-1-repo",
            provider="integrations:github",
            integration_id=999,
            external_id="ext-1",
        )
        self.create_seer_project_repository(project=self.project1, repository=repo1)
        repo2 = self.create_repo(
            project=self.project2,
            name="acme/project-2-repo",
            provider="integrations:github",
            integration_id=999,
            external_id="ext-2",
        )
        self.create_seer_project_repository(project=self.project2, repository=repo2)

        context = collect_user_org_context(self.user, self.organization)

        all_by_id = {p["id"]: p for p in context["all_org_projects"]}
        assert [r["external_id"] for r in all_by_id[self.project1.id]["repos"]] == ["ext-1"]
        assert [r["external_id"] for r in all_by_id[self.project2.id]["repos"]] == ["ext-2"]
        assert all_by_id[self.other_project.id]["repos"] == []

        user_by_id = {p["id"]: p for p in context["user_projects"]}
        assert [r["external_id"] for r in user_by_id[self.project1.id]["repos"]] == ["ext-1"]
        assert [r["external_id"] for r in user_by_id[self.project2.id]["repos"]] == ["ext-2"]

    def test_scm_providers_are_left_out_unless_asked_for(self) -> None:
        self.create_integration(
            organization=self.organization, provider="github", name="acme-corp", external_id="1"
        )

        assert "scm_providers" not in collect_user_org_context(self.user, self.organization)

    def test_scm_providers_list_connected_accounts_with_the_most_repos_first(self) -> None:
        small = self.create_integration(
            organization=self.organization, provider="github", name="acme-labs", external_id="1"
        )
        large = self.create_integration(
            organization=self.organization, provider="github", name="acme-corp", external_id="2"
        )
        self.create_integration(
            organization=self.organization, provider="github", name="acme-empty", external_id="3"
        )
        gitlab = self.create_integration(
            organization=self.organization,
            provider="gitlab",
            name="My Group / Sub",
            external_id="gitlab.example.com:4",
            metadata={"domain_name": "gitlab.example.com/my-group/sub"},
        )
        self.create_integration(
            organization=self.organization, provider="slack", name="acme-chat", external_id="5"
        )

        def add_repo(
            name: str, integration_id: int | None, provider: str = "integrations:github"
        ) -> Repository:
            return self.create_repo(
                project=self.project1, name=name, provider=provider, integration_id=integration_id
            )

        add_repo("acme-labs/app", small.id)
        add_repo("acme-corp/api", large.id)
        add_repo("acme-corp/web", large.id)
        add_repo("My Group / Sub / App", gitlab.id, provider="integrations:gitlab")
        add_repo("acme-corp/old", large.id).update(status=ObjectStatus.DISABLED)
        add_repo("acme-corp/unlinked", None)

        context = collect_user_org_context(self.user, self.organization, include_scm_providers=True)

        assert context["scm_providers"] == [
            {"provider": "github", "name": "acme-corp", "repo_count": 2},
            {"provider": "github", "name": "acme-labs", "repo_count": 1},
            {"provider": "gitlab", "name": "my-group/sub", "repo_count": 1},
            {"provider": "github", "name": "acme-empty", "repo_count": 0},
        ]

    def test_scm_providers_are_empty_without_source_control(self) -> None:
        context = collect_user_org_context(self.user, self.organization, include_scm_providers=True)

        assert context["scm_providers"] == []

    @mock.patch("sentry.seer.agent.client_utils.get_seer_scm_integrations")
    def test_scm_providers_are_left_out_when_the_lookup_fails(
        self, mock_get_integrations: mock.MagicMock
    ) -> None:
        mock_get_integrations.side_effect = RpcRemoteException(
            "integration", "get_integrations", "Service unavailable"
        )

        context = collect_user_org_context(self.user, self.organization, include_scm_providers=True)

        assert "scm_providers" not in context
        assert context["org_slug"] == self.organization.slug
        assert context["all_org_projects"]


class SnapshotToMarkdownTest(TestCase):
    def test_single_node(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "dashboard",
                    "data": {"title": "Backend Health", "widgetCount": 3},
                    "children": [],
                }
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Dashboard" in result
        assert '- **title**: "Backend Health"' in result
        assert "- **widgetCount**: 3" in result

    def test_nested_nodes(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "dashboard",
                    "data": {"title": "My Dashboard"},
                    "children": [
                        {
                            "nodeType": "widget",
                            "data": {"title": "Error Rate"},
                            "children": [
                                {
                                    "nodeType": "chart",
                                    "data": {"query": "count()"},
                                    "children": [],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Dashboard" in result
        assert "## Widget" in result
        assert "### Chart" in result
        assert '- **query**: "count()"' in result

    def test_empty_nodes(self) -> None:
        assert snapshot_to_markdown({"version": 1, "nodes": []}) == ""

    def test_empty_nodes_still_renders_location(self) -> None:
        """Most routes register no nodes but still know where the user is."""
        result = snapshot_to_markdown(
            {
                "version": 1,
                "nodes": [],
                "location": {
                    "url": "https://sentry.io/issues/123/",
                    "name": "/issues/:groupId/",
                    "params": {"groupId": "123"},
                    "query": {"statsPeriod": "14d"},
                },
            }
        )
        assert "## Current Page" in result
        assert "- **URL**: https://sentry.io/issues/123/" in result
        assert "- **Route**: /issues/:groupId/" in result
        assert '- **Route params**: {"groupId":"123"}' in result
        assert '- **Query params**: {"statsPeriod":"14d"}' in result

    def test_location_renders_alongside_nodes(self) -> None:
        result = snapshot_to_markdown(
            {
                "version": 1,
                "nodes": [{"nodeType": "dashboard", "data": {"title": "Health"}, "children": []}],
                "location": {"url": "https://sentry.io/dashboards/1/"},
            }
        )
        assert "## Current Page" in result
        assert "https://sentry.io/dashboards/1/" in result
        assert "# Dashboard" in result
        assert "not an exact screenshot" in result

    def test_location_partial_and_empty(self) -> None:
        """Absent, empty, and malformed locations all render nothing."""
        assert snapshot_to_markdown({"version": 1, "nodes": [], "location": {}}) == ""
        assert (
            snapshot_to_markdown({"version": 1, "nodes": [], "location": {"url": "", "params": {}}})
            == ""
        )
        assert snapshot_to_markdown({"version": 1, "nodes": [], "location": "nope"}) == ""

        only_route = snapshot_to_markdown(
            {"version": 1, "nodes": [], "location": {"name": "/insights/"}}
        )
        assert "- **Route**: /insights/" in only_route
        assert "URL" not in only_route

    def test_node_with_no_data(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [{"nodeType": "dashboard", "data": None, "children": []}],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Dashboard" in result
        assert "not an exact screenshot" in result

    def test_multiple_root_nodes(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "dashboard",
                    "data": {"title": "My Dashboard"},
                    "children": [],
                },
                {
                    "nodeType": "widget-builder",
                    "data": {"mode": "creating", "dataset": "error-events"},
                    "children": [],
                },
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Dashboard" in result
        assert "# Widget-builder" in result
        assert '- **mode**: "creating"' in result

    def test_priority_selects_highest(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "dashboard",
                    "data": {"title": "My Dashboard"},
                    "children": [
                        {"nodeType": "widget", "data": {"title": "W1"}, "children": []},
                    ],
                },
                {
                    "nodeType": "widget-builder",
                    "priority": 1,
                    "data": {"mode": "creating"},
                    "children": [],
                },
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Widget-builder" in result
        assert '- **mode**: "creating"' in result
        assert "Dashboard" not in result

    def test_priority_equal_renders_all(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {"nodeType": "dashboard", "data": {"title": "D1"}, "children": []},
                {"nodeType": "dashboard", "data": {"title": "D2"}, "children": []},
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert result.count("# Dashboard") == 2

    def test_priority_null_treated_as_zero(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {"nodeType": "a", "priority": None, "data": {}, "children": []},
                {"nodeType": "b", "priority": 1, "data": {}, "children": []},
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# B" in result
        assert "# A" not in result

    def test_priority_multiple_highest(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {"nodeType": "a", "priority": 1, "data": {}, "children": []},
                {"nodeType": "b", "priority": 1, "data": {}, "children": []},
                {"nodeType": "c", "data": {}, "children": []},
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# A" in result
        assert "# B" in result
        assert "# C" not in result

    def test_node_with_non_dict_data(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [{"nodeType": "widget", "data": "some string", "children": []}],
        }
        result = snapshot_to_markdown(snapshot)
        assert "# Widget" in result
        assert '- "some string"' in result

    def test_wildcard_operators_normalized_in_output(self) -> None:
        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "explorer",
                    "data": {
                        "searchQuery": (
                            "span.name:\uf00dStartsWith\uf00d/api"
                            " title:\uf00dDoesNotContain\uf00dtest"
                        )
                    },
                    "children": [],
                }
            ],
        }
        result = snapshot_to_markdown(snapshot)
        assert "\uf00d" not in result
        assert "starts with" in result
        assert "does not contain" in result


class NormalizeWildcardOperatorsTest(TestCase):
    W = "\uf00d"

    def test_all_operators(self) -> None:
        W = self.W
        cases = [
            (f"f:{W}Contains{W}x", "f: contains x"),
            (f"f:{W}DoesNotContain{W}x", "f: does not contain x"),
            (f"f:{W}StartsWith{W}x", "f: starts with x"),
            (f"f:{W}DoesNotStartWith{W}x", "f: does not start with x"),
            (f"f:{W}EndsWith{W}x", "f: ends with x"),
            (f"f:{W}DoesNotEndWith{W}x", "f: does not end with x"),
        ]
        for input_text, expected in cases:
            assert _normalize_wildcard_operators(input_text) == expected

    def test_escaped_and_mixed_sequences(self) -> None:
        assert _normalize_wildcard_operators("f:\\uf00dContains\\uf00dx") == "f: contains x"
        assert _normalize_wildcard_operators("f:\\uF00DContains\\uF00Dx") == "f: contains x"
        assert _normalize_wildcard_operators("f:\uf00dContains\\uf00dx") == "f: contains x"

    def test_passthrough(self) -> None:
        assert _normalize_wildcard_operators("") == ""
        assert (
            _normalize_wildcard_operators("browser:Firefox count():>100")
            == "browser:Firefox count():>100"
        )

    def test_multiple_operators(self) -> None:
        W = self.W
        text = f"a:{W}Contains{W}foo b:{W}EndsWith{W}.js"
        assert _normalize_wildcard_operators(text) == "a: contains foo b: ends with .js"


class SanitizeJsonStringsTest(TestCase):
    def test_strips_nul_from_nested_structures(self) -> None:
        value = {
            "title": "The input string '\x00' was not in a correct format.",
            "nested": {"culprit": "foo\x00bar"},
            "items": [{"name": "a\x00"}, "b\x00c", 3, None, True],
        }
        assert _sanitize_json_strings(value) == {
            "title": "The input string '' was not in a correct format.",
            "nested": {"culprit": "foobar"},
            "items": [{"name": "a"}, "bc", 3, None, True],
        }

    def test_strips_lone_surrogates(self) -> None:
        assert _sanitize_json_strings({"title": "bad\ud83dvalue"}) == {"title": "badvalue"}

    def test_leaves_clean_values_untouched(self) -> None:
        value = {"title": "plain", "count": 5, "flags": [True, None]}
        assert _sanitize_json_strings(value) == value


class EnqueueSeerRunSanitizeTest(TestCase):
    def test_nul_in_body_does_not_break_outbox_insert(self) -> None:
        run = enqueue_seer_run(
            organization=self.organization,
            run_type=SeerRunType.FEATURE_RUN,
            body={
                "feature_id": "night_shift",
                "payload": {
                    "candidates": [
                        {"title": "System.FormatException: The input string '\x00' was..."}
                    ]
                },
            },
            viewer_context=None,
            flush=False,
        )
        outbox = CellOutbox.objects.get(
            category=OutboxCategory.SEER_RUN_CREATE, object_identifier=run.id
        )
        assert outbox.payload is not None
        title = outbox.payload["body"]["payload"]["candidates"][0]["title"]
        assert title == "System.FormatException: The input string '' was..."


class FetchRunStatusesTest(TestCase):
    _PATCH = "sentry.seer.agent.client_utils.make_signed_seer_api_request"

    def _response(self, status: int, payload: dict[str, Any]) -> mock.Mock:
        response = mock.Mock(status=status)
        response.json.return_value = payload
        return response

    def test_empty_ids_makes_no_request(self) -> None:
        with mock.patch(self._PATCH) as m:
            assert fetch_run_statuses([], self.organization) == {}
        assert m.call_count == 0

    def test_maps_run_id_to_status_and_omits_null(self) -> None:
        payload = {
            "data": {
                "7": {"status": "processing"},
                "9": {"status": "completed"},
                "11": {"status": None},
            }
        }
        with mock.patch(self._PATCH, return_value=self._response(200, payload)) as m:
            result = fetch_run_statuses([7, 9, 11], self.organization)

        assert result == {7: "processing", 9: "completed"}
        sent = orjson.loads(m.call_args.kwargs["body"])
        assert sent == {"run_ids": [7, 9, 11]}
        assert m.call_args.kwargs["viewer_context"] is not None

    def test_seer_error_status_returns_empty(self) -> None:
        with mock.patch(self._PATCH, return_value=self._response(500, {})):
            assert fetch_run_statuses([7], self.organization) == {}

    def test_request_exception_returns_empty(self) -> None:
        with mock.patch(self._PATCH, side_effect=Exception("boom")):
            assert fetch_run_statuses([7], self.organization) == {}

    def test_malformed_payload_returns_empty(self) -> None:
        payloads: list[dict[str, Any]] = [
            {"data": None},
            {"data": {"7": "not-a-dict"}},
            {"data": {"x": {}}},
        ]
        for payload in payloads:
            with mock.patch(self._PATCH, return_value=self._response(200, payload)):
                assert fetch_run_statuses([7], self.organization) == {}


class GetAgentStateFromPrIdTest(TestCase):
    _REQUEST = "sentry.seer.agent.client_utils.make_agent_state_pr_request"

    def test_raises_unavailable_on_server_error(self) -> None:
        with mock.patch(self._REQUEST, return_value=mock.Mock(status=503)):
            with pytest.raises(SeerUnavailableError):
                get_agent_state_from_pr_id(1, "integrations:github", 2)

    def test_raises_unavailable_when_request_does_not_complete(self) -> None:
        for error in (
            ReadTimeoutError(ConnectionPool("seer"), "/", "Read timed out."),
            MaxRetryError(ConnectionPool("seer"), "/"),
            ProtocolError("Connection aborted."),
        ):
            with mock.patch(self._REQUEST, side_effect=error):
                with pytest.raises(SeerUnavailableError) as excinfo:
                    get_agent_state_from_pr_id(1, "integrations:github", 2)
            assert excinfo.value.__cause__ is error

    def test_sends_pr_id_as_string(self) -> None:
        for pr_id in (2, "2", "pr_01abc"):
            with mock.patch(self._REQUEST, return_value=mock.Mock(status=404)) as m:
                assert get_agent_state_from_pr_id(1, "integrations:github", pr_id) is None
            assert m.call_args.args[0] == {
                "organization_id": 1,
                "provider": "integrations:github",
                "pr_id": str(pr_id),
            }
