from __future__ import annotations

import datetime
import uuid
from typing import Any
from unittest import mock

import pytest
from django.db.models import F
from django.urls import reverse

from sentry.api.bases.organization_events import (
    LEGACY_DATASETS_DEPRECATION_DATE,
    LEGACY_DATASETS_GONE_MESSAGE,
)
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.replays.endpoints.organization_replay_count import project_in_org_has_sent_replay
from sentry.replays.testutils import mock_replay
from sentry.snuba.dataset import Dataset
from sentry.testutils.cases import (
    APITestCase,
    PerformanceIssueTestCase,
    ReplaysSnubaTestCase,
    SnubaTestCase,
    SpanTestCase,
)
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.utils.samples import load_data

pytestmark = pytest.mark.sentry_metrics


class OrganizationReplayCountEndpointTest(
    APITestCase, SnubaTestCase, ReplaysSnubaTestCase, PerformanceIssueTestCase, SpanTestCase
):
    def setUp(self) -> None:
        super().setUp()
        self.project.update(flags=F("flags").bitor(Project.flags.has_replays))
        self.min_ago = before_now(minutes=2)
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-replay-count",
            kwargs={"organization_id_or_slug": self.project.organization.slug},
        )
        self.features = {"organizations:session-replay": True}

    def test_simple_b(self) -> None:
        event_id_a = "a" * 32
        event_id_b = "b" * 32
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex
        replay3_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay3_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "event_id": uuid.uuid4().hex,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay2_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {
                    "replay": {"replay_id": uuid.uuid4().hex}
                },  # a replay id that doesn't exist
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        event_c = self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay3_id}},
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        assert event_a.group is not None
        assert event_c.group is not None
        query = {"query": f"(issue.id:[{event_a.group.id}, {event_c.group.id}] or abc)"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.group.id: 2,
            event_c.group.id: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_simple_return_ids(self) -> None:
        event_id_a = "a" * 32
        event_id_b = "b" * 32
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex
        replay3_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay3_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "event_id": uuid.uuid4().hex,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay2_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": uuid.uuid4().hex}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        event_c = self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay3_id}},
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        assert event_a.group is not None
        assert event_c.group is not None
        query: dict[str, Any] = {
            "query": f"issue.id:[{event_a.group.id}, {event_c.group.id}]",
            "returnIds": True,
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.group.id: sorted([replay1_id, replay2_id]),
            event_c.group.id: sorted([replay3_id]),
        }
        assert response.status_code == 200, response.content
        self.assertCountEqual(
            response.data[event_a.group.id],
            expected[event_a.group.id],
        )
        self.assertCountEqual(
            response.data[event_c.group.id],
            expected[event_c.group.id],
        )

    def test_simple_performance(self) -> None:
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex
        replay3_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay3_id,
            )
        )
        issue1 = self.create_performance_issue(
            project_id=self.project.id,
            fingerprint="a",
            contexts={
                "trace": {
                    "trace_id": str(uuid.uuid4().hex),
                    "span_id": "933e5c9a8e464da9",
                    "type": "trace",
                },
                "replay": {"replay_id": replay1_id},
            },
        )
        self.create_performance_issue(
            project_id=self.project.id,
            fingerprint="a",
            contexts={
                "trace": {
                    "trace_id": str(uuid.uuid4().hex),
                    "span_id": "933e5c9a8e464da9",
                    "type": "trace",
                },
                "replay": {"replay_id": replay3_id},
            },
        )
        issue2 = self.create_performance_issue(
            project_id=self.project.id,
            fingerprint="b",
            contexts={
                "trace": {
                    "trace_id": str(uuid.uuid4().hex),
                    "span_id": "933e5c9a8e464da9",
                    "type": "trace",
                },
                "replay": {"replay_id": replay2_id},
            },
        )
        issue3 = self.create_performance_issue(
            project_id=self.project.id,
            fingerprint="c",
            contexts={
                "trace": {
                    "trace_id": str(uuid.uuid4().hex),
                    "span_id": "933e5c9a8e464da9",
                    "type": "trace",
                },
                "replay": {"replay_id": "z" * 32},  # a replay id that doesn't exist
            },
        )
        assert issue1.group is not None
        assert issue2.group is not None
        assert issue3.group is not None

        query = {
            "query": f"issue.id:[{issue1.group.id}, {issue2.group.id}, {issue3.group.id}]",
            "data_source": Dataset.IssuePlatform.value,
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            issue1.group.id: 2,
            issue2.group.id: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_simple_events(self) -> None:
        self._test_simple_events(Dataset.Events.value)

    def test_simple_errors(self) -> None:
        self._test_simple_events("errors")

    def _test_simple_events(self, data_source: str) -> None:
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        event_b = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay2_id}},
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        assert event_a.group is not None
        assert event_b.group is not None
        query = {
            "query": f"issue.id:[{event_a.group.id}, {event_b.group.id}]",
            "data_source": data_source,
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.group.id: 1,
            event_b.group.id: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_simple_transactions(self) -> None:
        replay1_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        transaction_data = load_data("transaction", timestamp=self.min_ago)
        transaction_data["transaction"] = "t-1"
        transaction_data["contexts"]["replay"] = {"replay_id": replay1_id}
        self.store_event(transaction_data, project_id=self.project.id)

        query = {
            "query": "transaction:[t-1]",
            "data_source": Dataset.Transactions.value,
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 200, response.content
        assert response.data == {"t-1": 1}

    def test_invalid_data_source(self) -> None:
        query = {
            "query": "issue.id:[1234]",
            "data_source": "abcdefg",
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")
            assert response.status_code == 400, response.content
            assert b"abcdefg" in response.content

    def test_one_replay_multiple_issues(self) -> None:
        event_id_a = "a" * 32
        event_id_b = "b" * 32
        replay1_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        event_b = self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        assert event_a.group is not None
        assert event_b.group is not None
        query = {"query": f"issue.id:[{event_a.group.id}, {event_b.group.id}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.group.id: 1,
            event_b.group.id: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_one_replay_same_issue_twice(self) -> None:
        event_id_a = "a" * 32
        event_id_b = "b" * 32
        replay1_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        event_b = self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        assert event_a.group is not None
        assert event_b.group is not None
        query = {"query": f"issue.id:[{event_a.group.id}, {event_b.group.id}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.group.id: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_simple_transaction(self) -> None:
        event_id_a = "a" * 32
        replay1_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "transaction": "t-1",
            },
            project_id=self.project.id,
        )

        query = {"query": f"transaction:[{event_a.transaction}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {
            event_a.transaction: 1,
        }
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_invalid_params_query_required(self) -> None:
        query: dict[str, str] = {}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")
            assert response.status_code == 400
            assert "query" in response.data
            assert response.data["query"][0].code == "required"

    def test_invalid_params_need_one_issue_id(self) -> None:
        query = {"query": ""}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")
            assert response.status_code == 400

    def test_invalid_params_max_issue_id(self) -> None:
        issue_ids = ",".join(str(i) for i in range(26))

        query = {"query": f"issue.id:[{issue_ids}]"}

        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")
            assert response.status_code == 400
            assert response.data["detail"] == "Too many values provided"

    def test_unexpected_value_error_is_not_exposed(self) -> None:
        query = {"query": "issue.id:[1]"}

        with (
            self.feature(self.features),
            mock.patch(
                "sentry.replays.endpoints.organization_replay_count.get_replay_counts",
                side_effect=ValueError("internal detail"),
            ),
        ):
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 500
        assert b"internal detail" not in response.content

    def test_invalid_params_only_one_of_issue_and_transaction(self) -> None:
        query = {"query": "issue.id:[1] transaction:[2]"}

        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")
            assert response.status_code == 400

    def test_replay_id_count(self) -> None:
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex
        replay3_id_doesnt_exist = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )

        query = {"query": f"replay_id:[{replay1_id},{replay2_id},{replay3_id_doesnt_exist}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        expected = {replay1_id: 1, replay2_id: 1}
        assert response.status_code == 200, response.content
        assert response.data == expected

    def test_replay_count_invalid_search_query(self) -> None:
        replay1_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )

        with self.feature(self.features):
            query = {"query": 'transaction:["root ("/")"]'}
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 400, response.content
        assert response.content == (
            b'{"detail":"Invalid quote at \'[\\"root\': quotes must enclose text or be escaped. '
            b"To match text with spaces, quote the whole value, wildcards included, such as "
            b'`key:\\"*foo bar*\\"`","code":"invalid_search_query"}'
        ), response.content

    def test_replay_count_invalid_replay_ids(self) -> None:
        # test that the endpoint validates against invalid uuids, when querying on replay_id
        bad_uuids = [
            uuid.uuid4().hex[:16],  # too short
            "42368708867",  # too short
            "gz" * 16,  # not hex
            "abcd-12-" * 4,  # too short after stripping dashes
            "e{f@%-}9" * 4,  # garbage
            # note the endpoint expects 32 hex chars, stripping trailing/leading '{}' and any number of '-'s
            # so the following are still valid:
            # "{aaa1aaaa-a123-aaaab-baaaaaa1934aff8--",  # will strip all '-' and '{', then reformat
            # "a" * 32, "1" * 32, "0" * 32
        ]

        with self.feature(self.features):
            for id in bad_uuids:
                query = {"query": f"replay_id:[{id}]"}
                response = self.client.get(self.url, query, format="json")
                assert response.status_code == 400
                assert response.data["detail"] == "Invalid replay_id value"

    def test_endpoint_org_hasnt_sent_replays(self) -> None:
        event_id_a = "a" * 32
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        assert event_a.group is not None
        query = {"query": f"issue.id:[{event_a.group.id}]"}

        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 200, response.content
        assert response.data == {}

    def test_project_in_org_has_sent_replay(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        assert project_in_org_has_sent_replay(org) is False

        project.update(flags=F("flags").bitor(Project.flags.has_replays))

        assert project_in_org_has_sent_replay(org) is True

    def test_cross_organization_lookups(self) -> None:
        event_id_a = "a" * 32
        event_id_b = "b" * 32
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex

        # Mock data for the user's organization.
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        event_a = self.store_event(
            data={
                "event_id": event_id_a,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay1_id}},
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        # Mock data for an organization the user does not have access to.
        #
        # There's a project-id mismatch between the replay and the event. This
        # is intentional. If the replay has a project-id outside the user's
        # organization then the endpoint is protected and will not return results
        # for that issue-id. We pass an invalid database state to assert only
        # issues belonging to the user will ever be fetched.
        org = Organization.objects.create(slug="other-org")
        project = Project.objects.create(organization=org, slug="other-project")

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )
        event_b = self.store_event(
            data={
                "event_id": event_id_b,
                "timestamp": self.min_ago.isoformat(),
                "fingerprint": ["group-2"],
            },
            project_id=project.id,
        )

        # IDs from both orgs are passed to the endpoint.
        assert event_a.group is not None
        assert event_b.group is not None
        query = {"query": f"issue.id:[{event_a.group.id}, {event_b.group.id}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        # Assert the request succeeds but the event from another organization
        # is not returned.
        assert response.status_code == 200, response.content
        assert response.data == {event_a.group.id: 1}

    def test_cross_project_access_denied(self) -> None:
        # Disable allow_joinleave so team membership strictly gates project access.
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        team_a = self.create_team(organization=self.organization)
        team_b = self.create_team(organization=self.organization)

        self.project.add_team(team_a)
        project_b = self.create_project(organization=self.organization, teams=[team_b])
        project_b.update(flags=F("flags").bitor(Project.flags.has_replays))

        # User who only belongs to team_a (project A only).
        restricted_user = self.create_user()
        self.create_member(
            organization=self.organization,
            user=restricted_user,
            role="member",
            teams=[team_a],
        )

        # A replay stored in project_a (accessible to restricted_user).
        replay_id = uuid.uuid4().hex
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay_id,
            )
        )

        event_b = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": self.min_ago.isoformat(),
                "contexts": {"replay": {"replay_id": replay_id}},
                "fingerprint": ["group-b"],
            },
            project_id=project_b.id,
        )

        self.login_as(user=restricted_user)
        assert event_b.group is not None
        query = {"query": f"issue.id:[{event_b.group.id}]"}
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        # The restricted user must not receive data for project_b's group.
        assert response.status_code == 200, response.content
        assert response.data == {}

    def test_eap_spans_transaction(self) -> None:
        replay1_id = uuid.uuid4().hex
        replay2_id = uuid.uuid4().hex
        nonexistent_replay_id = uuid.uuid4().hex

        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay1_id,
            )
        )
        self.store_replays(
            mock_replay(
                datetime.datetime.now() - datetime.timedelta(seconds=22),
                self.project.id,
                replay2_id,
            )
        )

        ten_mins_ago = before_now(minutes=10)
        self.store_spans(
            [
                self.create_span(
                    {
                        "sentry_tags": {
                            "replay_id": replay1_id,
                            "transaction": "/api/foo/",
                        },
                    },
                    start_ts=ten_mins_ago,
                ),
                self.create_span(
                    {
                        "sentry_tags": {
                            "replay_id": replay2_id,
                            "transaction": "/api/foo/",
                        },
                    },
                    start_ts=ten_mins_ago,
                ),
                self.create_span(
                    {
                        "sentry_tags": {
                            "replay_id": nonexistent_replay_id,
                            "transaction": "/api/foo/",
                        },
                    },
                    start_ts=ten_mins_ago,
                ),
            ],
        )

        query = {
            "query": 'transaction:["/api/foo/"]',
            "data_source": "spans",
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 200, response.content
        assert response.data == {"/api/foo/": 2}

    def test_eap_spans_multiple_values_rejected(self) -> None:
        query = {
            "query": 'transaction:["/api/foo/","/api/bar/"]',
            "data_source": "spans",
        }
        with self.feature(self.features):
            response = self.client.get(self.url, query, format="json")

        assert response.status_code == 400
        assert response.data["detail"] == "The spans data source only supports a single value"

    def test_legacy_data_source_brownout(self) -> None:
        api_key = self.create_api_key(organization=self.organization, scope_list=["org:read"])
        brownout = LEGACY_DATASETS_DEPRECATION_DATE.replace(hour=12)
        with (
            self.feature({**self.features, "organizations:legacy-datasets-api-brownout": True}),
            self.settings(SENTRY_SELF_HOSTED=False, SENTRY_API_DEPRECATION_BROWNOUTS=True),
            freeze_time(brownout),
        ):
            response = self.client.get(
                self.url,
                {"query": "issue.id:[1]"},
                HTTP_AUTHORIZATION=self.create_basic_auth_header(api_key.key),
            )

        assert response.status_code == 410
        assert response.data == {"message": LEGACY_DATASETS_GONE_MESSAGE}
