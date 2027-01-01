from datetime import timedelta
from typing import Any
from unittest import mock
from uuid import uuid4

import meteorjson as orjson
from django.test import override_settings
from urllib3.exceptions import TimeoutError as Urllib3TimeoutError
from urllib3.response import HTTPResponse

from sentry.api.serializers import serialize
from sentry.incidents.grouptype import MetricIssue
from sentry.issues.action_log.types import ActionSource, GroupActionType
from sentry.issues.endpoints.group_related import (
    ALL_TYPES_UNAVAILABLE_DETAIL,
    EVENT_NOT_FOUND_DETAIL,
)
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.related.contributing import (
    NOT_A_METRIC_ISSUE_DETAIL,
    UNSUPPORTED_DATASET_DETAIL,
    UNSUPPORTED_QUERY_DETAIL,
)
from sentry.issues.related.investigations import NO_INVESTIGATION_ACCESS_DETAIL
from sentry.issues.related.same_supergroup import (
    NON_ERROR_ISSUE_DETAIL,
    NOT_ENABLED_DETAIL,
    NOT_IN_A_SUPERGROUP_DETAIL,
    SUPERGROUPS_UNAVAILABLE_DETAIL,
)
from sentry.issues.related.same_title import ERRORS_ONLY_DETAIL, NO_EVENT_DETAIL
from sentry.issues.related.same_trace import NO_TRACE_DETAIL, TRACE_SEARCH_UNAVAILABLE_DETAIL
from sentry.issues.related.similar_stacktrace import (
    NO_STACKTRACE_DETAIL,
    NOT_AN_ERROR_DETAIL,
    SIMILARITY_DISABLED_DETAIL,
    SIMILARITY_UNAVAILABLE_DETAIL,
)
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.models.groupopenperiod import get_latest_open_period
from sentry.notebooks.models import Notebook, NotebookStatus
from sentry.services.eventstore.models import GroupEvent
from sentry.testutils.cases import APITestCase, PerformanceIssueTestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options
from sentry.utils.snuba import QueryExecutionError
from tests.sentry.issues.test_utils import SearchIssueTestMixin

TRACE_ID = "a7d67cf796774551a95be6543cacd459"
ERROR_TITLE = "ZeroDivisionError: division by zero"


def trace_contexts(trace_id: str = TRACE_ID) -> dict[str, dict[str, str]]:
    return {"trace": {"trace_id": trace_id, "span_id": "babaae0d4b7512d9", "type": "trace"}}


ERROR_EVENT_DATA = {
    "contexts": trace_contexts(),
    "exception": {
        "values": [
            {
                "stacktrace": {
                    "frames": [
                        {
                            "function": "divide_by_zero",
                            "module": "__main__",
                            "filename": "python_onboarding.py",
                            "abs_path": "/Users/jodi/python_onboarding/python_onboarding.py",
                            "lineno": 20,
                            "context_line": " divide = 1/0",
                            "in_app": True,
                        },
                    ]
                },
                "type": "ZeroDivisionError",
                "value": "division by zero",
            }
        ]
    },
    "platform": "python",
}

# Only external services are mocked: Seer's HTTP call, and a Snuba query when a test needs it to
# fail.
SEER_URLOPEN = "sentry.seer.similarity.similar_issues.seer_grouping_connection_pool.urlopen"
SUPERGROUPS_URLOPEN = "sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen"
TRACE_SNUBA_QUERY = "sentry.issues.related.trace_connected.bulk_snuba_queries"
ISSUE_SEARCH_SNUBA_QUERY = "sentry.search.snuba.executors.bulk_raw_query"


def detector_query(**overrides: Any) -> dict[str, Any]:
    """A metric detector's query, as a metric issue's event records it."""
    return {
        "dataset": "events",
        "query": "transaction:/checkout",
        "aggregate": "count()",
        "time_window": 60,
        "environment": None,
        "event_types": ["error", "default"],
        **overrides,
    }


SUPERGROUP_FEATURES = [
    "organizations:related-issues-supergroups",
    "organizations:supergroups-lightweight-rca-clustering-write",
]
SUPERGROUP_TITLE = "Postgres connection pool exhaustion in checkout workers"

INVESTIGATION_FEATURES = [
    "organizations:investigations",
    "organizations:investigations-issue-links",
]
HYPOTHESIS = "Payment retries exhaust the connection pool"
LINK_REASON = "Its timeouts start with the deploy."


def supergroups_response(*supergroups: list[int]) -> HTTPResponse:
    """Seer's answer for the supergroups with these issues: one, or none when the issue isn't in one."""
    data = [
        {
            "id": 4821,
            "title": SUPERGROUP_TITLE,
            "summary": "Checkout workers run out of database connections under load.",
            "error_type": "OperationalError",
            "code_area": "Checkout service",
            "group_ids": group_ids,
            "project_ids": [],
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        for group_ids in supergroups
    ]
    return HTTPResponse(orjson.dumps({"data": data}), status=200)


def seer_response(*matches: tuple[str, float]) -> HTTPResponse:
    responses = [
        {"parent_hash": parent_hash, "should_group": True, "stacktrace_distance": distance}
        for parent_hash, distance in matches
    ]
    return HTTPResponse(orjson.dumps({"responses": responses}), status=200)


class GroupRelatedEndpointTest(
    APITestCase, SnubaTestCase, PerformanceIssueTestCase, SearchIssueTestMixin
):
    def setUp(self) -> None:
        super().setUp()
        # Seer requests carry a ViewerContext signed with this secret; without it they fail.
        self.enterContext(override_settings(SEER_API_SHARED_SECRET="viewer-context-test-secret"))
        self.login_as(self.user)
        self.project.update_option("sentry:similarity_backfill_completed", 1)
        self.event = self.store_event(data=ERROR_EVENT_DATA, project_id=self.project.id)
        assert self.event.group is not None
        self.group = self.event.group
        self.path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/related/"

    def store_metric_issue(self, snuba_query: dict[str, Any]) -> tuple[IssueOccurrence, Group]:
        """
        A metric issue that opened five minutes ago, stored the way a detector's occurrence is:
        through the occurrence consumer, as a generic event that is in no other issue. The
        occurrence records the detector's query in the evidence data, where detectors put it; the
        lookup reads nothing else from there.
        """
        detection_time = before_now(minutes=5)
        occurrence, group_info = self.process_occurrence(
            # Detectors set the event's timestamp to the detection time
            event_data={"timestamp": detection_time.isoformat()},
            project_id=self.project.id,
            fingerprint=[uuid4().hex],
            type=MetricIssue.type_id,
            detection_time=detection_time.timestamp(),
            evidence_data={"data_sources": [{"query_obj": {"snuba_query": snuba_query}}]},
        )
        assert group_info is not None
        return occurrence, group_info.group

    @mock.patch(SEER_URLOPEN)
    def test_similar_issues(self, mock_seer_request: mock.MagicMock) -> None:
        similar_event = self.store_event(data={"message": "Dogs"}, project_id=self.project.id)
        other_event = self.store_event(data={"message": "Cats"}, project_id=self.project.id)
        assert similar_event.group is not None and other_event.group is not None
        # An issue can have several hashes (after a merge, say), and Seer can match more than one.
        # There's no fixture for adding a hash to an existing issue.
        second_hash = GroupHash.objects.create(
            project=self.project, group=similar_event.group, hash="a" * 32
        )
        mock_seer_request.return_value = seer_response(
            (self.event.get_primary_hash(), 0.0),  # the issue itself
            (similar_event.get_primary_hash(), 0.01),
            (other_event.get_primary_hash(), 0.05),
            (second_hash.hash, 0.10),  # a weaker match for an issue already found
        )

        response = self.client.get(self.path, {"type": "similar_stacktrace", "limit": "3"})

        assert response.status_code == 200
        # Reloaded: event processing updates the issue's row after store_event returns it.
        assert response.data == {
            "data": [
                {
                    "issue": serialize(Group.objects.get(id=similar_event.group.id), self.user),
                    "relations": [{"type": "similar_stacktrace", "score": 0.99}],
                },
                {
                    "issue": serialize(Group.objects.get(id=other_event.group.id), self.user),
                    "relations": [{"type": "similar_stacktrace", "score": 0.95}],
                },
            ],
            "investigations": [],
            "meta": {
                "types": [
                    {"type": "similar_stacktrace", "status": "ok", "eventId": self.event.event_id}
                ]
            },
        }
        seer_request = orjson.loads(mock_seer_request.call_args.kwargs["body"])
        assert seer_request["event_id"] == self.event.event_id
        assert seer_request["k"] == 3

    @mock.patch(SEER_URLOPEN)
    def test_same_trace(self, mock_seer_request: mock.MagicMock) -> None:
        # Closed membership: a member can read only their own teams' projects
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        other_project = self.create_project(organization=self.organization, teams=[self.team])
        hidden_project = self.create_project(
            organization=self.organization, teams=[self.create_team(organization=self.organization)]
        )
        server_event = self.store_event(
            data={
                "message": "Server error",
                "contexts": trace_contexts(),
                "timestamp": before_now(minutes=3).isoformat(),
            },
            project_id=self.project.id,
        )
        client_event = self.store_event(
            data={
                "message": "Client error",
                "contexts": trace_contexts(),
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=other_project.id,
        )
        # These two are in the past too, so they're left out for the reason under test and not
        # because the trace query's range ends before them (see the next test).
        self.store_event(
            data={
                "message": "Hidden error",
                "contexts": trace_contexts(),
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=hidden_project.id,
        )
        self.store_event(
            data={
                "message": "Error in another trace",
                "contexts": trace_contexts("b" * 32),
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=self.project.id,
        )
        assert server_event.group is not None and client_event.group is not None
        self.login_as(member)

        response = self.client.get(self.path, {"type": "same_trace"})

        assert response.status_code == 200
        # Most recently seen first
        assert response.data == {
            "data": [
                {
                    "issue": serialize(Group.objects.get(id=client_event.group.id), member),
                    "relations": [{"type": "same_trace"}],
                },
                {
                    "issue": serialize(Group.objects.get(id=server_event.group.id), member),
                    "relations": [{"type": "same_trace"}],
                },
            ],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "same_trace",
                        "status": "ok",
                        "eventId": self.event.event_id,
                        "traceId": TRACE_ID,
                    }
                ]
            },
        }
        mock_seer_request.assert_not_called()

        response = self.client.get(self.path, {"type": "same_trace", "limit": "1"})

        assert response.status_code == 200
        assert [item["issue"]["id"] for item in response.data["data"]] == [
            str(client_event.group.id)
        ]

    @mock.patch(SEER_URLOPEN)
    def test_issue_matched_by_both_types_comes_first(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        # A minute ago: the trace query's range ends at "now", in whole seconds, so an event from
        # the same second as the request can fall outside it.
        a_minute_ago = before_now(minutes=1).isoformat()
        both_event = self.store_event(
            data={
                "message": "Similar, same trace",
                "contexts": trace_contexts(),
                "timestamp": a_minute_ago,
            },
            project_id=self.project.id,
        )
        similar_event = self.store_event(data={"message": "Similar"}, project_id=self.project.id)
        trace_event = self.store_event(
            data={"message": "Same trace", "contexts": trace_contexts(), "timestamp": a_minute_ago},
            project_id=self.project.id,
        )
        mock_seer_request.return_value = seer_response(
            (similar_event.get_primary_hash(), 0.01),
            (both_event.get_primary_hash(), 0.05),
        )

        response = self.client.get(self.path)

        assert response.status_code == 200
        first, *rest = response.data["data"]
        # Seer ranked it second, but it comes first because both types found it
        assert first["issue"]["id"] == str(both_event.group_id)
        assert first["relations"] == [
            {"type": "similar_stacktrace", "score": 0.95},
            {"type": "same_trace"},
        ]
        assert {item["issue"]["id"] for item in rest} == {
            str(similar_event.group_id),
            str(trace_event.group_id),
        }

    @mock.patch(SEER_URLOPEN)
    def test_uses_latest_event(self, mock_seer_request: mock.MagicMock) -> None:
        older_event = self.store_event(
            data={
                **ERROR_EVENT_DATA,
                "fingerprint": ["shared-group"],
                "timestamp": before_now(minutes=5).isoformat(),
            },
            project_id=self.project.id,
        )
        latest_event = self.store_event(
            data={
                "message": "No stack trace here",
                "fingerprint": ["shared-group"],
                "timestamp": before_now(minutes=1).isoformat(),
            },
            project_id=self.project.id,
        )
        assert older_event.group_id == latest_event.group_id
        path = (
            f"/api/0/organizations/{self.organization.slug}/issues/{latest_event.group_id}/related/"
        )

        response = self.client.get(path)

        assert response.status_code == 200
        # The older event has a stack trace, TRACE_ID and the title of setUp's issue. The latest has no
        # stack trace, ingest gave it a trace of its own, and no other issue has its title.
        assert response.data == {
            "data": [],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "similar_stacktrace",
                        "status": "not_applicable",
                        "detail": NO_STACKTRACE_DETAIL,
                        "eventId": latest_event.event_id,
                    },
                    {
                        "type": "same_trace",
                        "status": "ok",
                        "eventId": latest_event.event_id,
                        "traceId": latest_event.trace_id,
                    },
                    {
                        "type": "contributing",
                        "status": "not_applicable",
                        "detail": NOT_A_METRIC_ISSUE_DETAIL,
                    },
                    {
                        "type": "same_title",
                        "status": "ok",
                        "eventId": latest_event.event_id,
                        "title": "No stack trace here",
                    },
                    {
                        "type": "same_supergroup",
                        "status": "not_applicable",
                        "detail": NOT_ENABLED_DETAIL,
                    },
                    {
                        "type": "investigations",
                        "status": "not_applicable",
                        "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                    },
                ]
            },
        }
        mock_seer_request.assert_not_called()

    @mock.patch(SEER_URLOPEN)
    def test_uses_passed_event(self, mock_seer_request: mock.MagicMock) -> None:
        # self.event is in TRACE_ID; the issue's latest event, in another trace
        latest_event = self.store_event(
            data={**ERROR_EVENT_DATA, "contexts": trace_contexts(uuid4().hex)},
            project_id=self.project.id,
        )
        assert latest_event.group_id == self.group.id
        trace_event = self.store_event(
            data={
                "message": "Dogs",
                "contexts": trace_contexts(),
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=self.project.id,
        )
        mock_seer_request.return_value = seer_response()

        response = self.client.get(self.path, {"eventId": self.event.event_id})

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {"type": "similar_stacktrace", "status": "ok", "eventId": self.event.event_id},
                {
                    "type": "same_trace",
                    "status": "ok",
                    "eventId": self.event.event_id,
                    "traceId": TRACE_ID,
                },
                {
                    "type": "contributing",
                    "status": "not_applicable",
                    "detail": NOT_A_METRIC_ISSUE_DETAIL,
                },
                {
                    "type": "same_title",
                    "status": "ok",
                    "eventId": self.event.event_id,
                    "title": ERROR_TITLE,
                },
                {
                    "type": "same_supergroup",
                    "status": "not_applicable",
                    "detail": NOT_ENABLED_DETAIL,
                },
                {
                    "type": "investigations",
                    "status": "not_applicable",
                    "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                },
            ]
        }
        assert [item["issue"]["id"] for item in response.data["data"]] == [
            str(trace_event.group_id)
        ]
        seer_request = orjson.loads(mock_seer_request.call_args.kwargs["body"])
        assert seer_request["event_id"] == self.event.event_id

    @mock.patch(SEER_URLOPEN)
    def test_passed_event_not_in_issue(self, mock_seer_request: mock.MagicMock) -> None:
        # An exception: the event lookup trusts a passed group ID for error events only
        other_event = self.store_event(
            data={**ERROR_EVENT_DATA, "fingerprint": ["another-issue"]}, project_id=self.project.id
        )
        assert other_event.get_event_type() == "error"
        assert other_event.group_id != self.group.id

        for event_id in [other_event.event_id, uuid4().hex]:
            response = self.client.get(self.path, {"eventId": event_id})
            assert response.status_code == 404
            assert response.data == {"detail": EVENT_NOT_FOUND_DETAIL}

        mock_seer_request.assert_not_called()

    def test_passed_event_of_metric_issue(self) -> None:
        metric_occurrence, metric_issue = self.store_metric_issue(detector_query())
        path = f"/api/0/organizations/{self.organization.slug}/issues/{metric_issue.id}/related/"

        response = self.client.get(
            path, {"type": "contributing", "eventId": metric_occurrence.event_id}
        )

        # contributing reads the detector's query from the event's occurrence
        assert response.status_code == 200
        [meta] = response.data["meta"]["types"]
        assert meta["status"] == "ok"
        assert meta["eventId"] == metric_occurrence.event_id

        # The event isn't in the error issue
        response = self.client.get(self.path, {"eventId": metric_occurrence.event_id})
        assert response.status_code == 404

    def test_passed_event_of_performance_issue(self) -> None:
        trace_id = "c" * 32
        # A transaction event, which can be in several performance issues
        perf_event = self.create_performance_issue(contexts=trace_contexts(trace_id))
        assert isinstance(perf_event, GroupEvent)
        # Stored in the past: the trace search ends now
        trace_error = self.store_event(
            data={
                "message": "Server error",
                "contexts": trace_contexts(trace_id),
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=self.project.id,
        )
        path = (
            f"/api/0/organizations/{self.organization.slug}/issues/{perf_event.group.id}/related/"
        )

        response = self.client.get(path, {"type": "same_trace", "eventId": perf_event.event_id})

        assert response.status_code == 200
        assert [item["issue"]["id"] for item in response.data["data"]] == [
            str(trace_error.group_id)
        ]
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "same_trace",
                    "status": "ok",
                    "eventId": perf_event.event_id,
                    "traceId": trace_id,
                }
            ]
        }

        # The event isn't in the error issue
        response = self.client.get(self.path, {"eventId": perf_event.event_id})
        assert response.status_code == 404

        # The error event isn't in the performance issue
        response = self.client.get(path, {"eventId": self.event.event_id})
        assert response.status_code == 404

    @mock.patch(SEER_URLOPEN)
    def test_issue_without_events(self, mock_seer_request: mock.MagicMock) -> None:
        # Old issues whose events are past retention
        group = self.create_group(project=self.project)

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/related/"
        )

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "similar_stacktrace",
                    "status": "not_applicable",
                    "detail": NO_STACKTRACE_DETAIL,
                },
                {
                    "type": "same_trace",
                    "status": "not_applicable",
                    "detail": NO_TRACE_DETAIL,
                },
                {
                    "type": "contributing",
                    "status": "not_applicable",
                    "detail": NOT_A_METRIC_ISSUE_DETAIL,
                },
                {
                    "type": "same_title",
                    "status": "not_applicable",
                    "detail": NO_EVENT_DETAIL,
                },
                {
                    "type": "same_supergroup",
                    "status": "not_applicable",
                    "detail": NOT_ENABLED_DETAIL,
                },
                {
                    "type": "investigations",
                    "status": "not_applicable",
                    "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                },
            ]
        }
        mock_seer_request.assert_not_called()

    @mock.patch(SEER_URLOPEN)
    def test_non_error_issue(self, mock_seer_request: mock.MagicMock) -> None:
        group = self.create_group(project=self.project, type=MetricIssue.type_id)

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/related/",
            {"type": ["similar_stacktrace", "same_title"]},
        )

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "similar_stacktrace",
                    "status": "not_applicable",
                    "detail": NOT_AN_ERROR_DETAIL,
                },
                {
                    "type": "same_title",
                    "status": "not_applicable",
                    "detail": ERRORS_ONLY_DETAIL,
                },
            ]
        }
        mock_seer_request.assert_not_called()

    @mock.patch(SEER_URLOPEN)
    def test_project_without_seer_similarity(self, mock_seer_request: mock.MagicMock) -> None:
        # Self-hosted, for example
        self.project.delete_option("sentry:similarity_backfill_completed")

        response = self.client.get(self.path, {"type": "similar_stacktrace"})

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "similar_stacktrace",
                    "status": "not_applicable",
                    "detail": SIMILARITY_DISABLED_DETAIL,
                }
            ]
        }
        mock_seer_request.assert_not_called()

    @mock.patch(SEER_URLOPEN)
    def test_seer_error(self, mock_seer_request: mock.MagicMock) -> None:
        mock_seer_request.return_value = HTTPResponse(b"", status=500)

        response = self.client.get(self.path)

        # same_trace still answered, so it's not a 503
        assert response.status_code == 200
        assert response.data == {
            "data": [],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "similar_stacktrace",
                        "status": "unavailable",
                        "detail": SIMILARITY_UNAVAILABLE_DETAIL,
                        "eventId": self.event.event_id,
                    },
                    {
                        "type": "same_trace",
                        "status": "ok",
                        "eventId": self.event.event_id,
                        "traceId": TRACE_ID,
                    },
                    {
                        "type": "contributing",
                        "status": "not_applicable",
                        "detail": NOT_A_METRIC_ISSUE_DETAIL,
                    },
                    {
                        "type": "same_title",
                        "status": "ok",
                        "eventId": self.event.event_id,
                        "title": ERROR_TITLE,
                    },
                    {
                        "type": "same_supergroup",
                        "status": "not_applicable",
                        "detail": NOT_ENABLED_DETAIL,
                    },
                    {
                        "type": "investigations",
                        "status": "not_applicable",
                        "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                    },
                ]
            },
        }

    @mock.patch(TRACE_SNUBA_QUERY, side_effect=QueryExecutionError("timeout"))
    @mock.patch(SEER_URLOPEN)
    def test_trace_search_error(
        self, mock_seer_request: mock.MagicMock, mock_snuba_query: mock.MagicMock
    ) -> None:
        mock_seer_request.return_value = seer_response()

        response = self.client.get(self.path)

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {"type": "similar_stacktrace", "status": "ok", "eventId": self.event.event_id},
                {
                    "type": "same_trace",
                    "status": "unavailable",
                    "detail": TRACE_SEARCH_UNAVAILABLE_DETAIL,
                    "eventId": self.event.event_id,
                    "traceId": TRACE_ID,
                },
                {
                    "type": "contributing",
                    "status": "not_applicable",
                    "detail": NOT_A_METRIC_ISSUE_DETAIL,
                },
                {
                    "type": "same_title",
                    "status": "ok",
                    "eventId": self.event.event_id,
                    "title": ERROR_TITLE,
                },
                {
                    "type": "same_supergroup",
                    "status": "not_applicable",
                    "detail": NOT_ENABLED_DETAIL,
                },
                {
                    "type": "investigations",
                    "status": "not_applicable",
                    "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                },
            ]
        }

    def test_contributing(self) -> None:
        metric_occurrence, metric_issue = self.store_metric_issue(
            detector_query(environment="production", event_types=["error"])
        )
        checkout_error = {
            **ERROR_EVENT_DATA,
            "transaction": "/checkout",
            "environment": "production",
            "timestamp": before_now(minutes=4).isoformat(),
        }
        busy_event = self.store_event(
            data={**checkout_error, "fingerprint": ["busy"]}, project_id=self.project.id
        )
        self.store_event(
            data={**checkout_error, "fingerprint": ["busy"]}, project_id=self.project.id
        )
        quiet_event = self.store_event(
            data={**checkout_error, "fingerprint": ["quiet"]}, project_id=self.project.id
        )
        # Each of these misses one part of the detector's query
        self.store_event(
            data={**checkout_error, "fingerprint": ["cart"], "transaction": "/cart"},
            project_id=self.project.id,
        )
        self.store_event(
            data={**checkout_error, "fingerprint": ["staging"], "environment": "staging"},
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "message": "A message, not an error",
                "fingerprint": ["message"],
                "transaction": "/checkout",
                "environment": "production",
                "timestamp": before_now(minutes=4).isoformat(),
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                **checkout_error,
                "fingerprint": ["before"],
                "timestamp": before_now(minutes=30).isoformat(),
            },
            project_id=self.project.id,
        )
        assert busy_event.group is not None and quiet_event.group is not None
        open_period = get_latest_open_period(metric_issue)
        assert open_period is not None

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{metric_issue.id}/related/",
            {"type": "contributing"},
        )

        assert response.status_code == 200
        # Most events first
        assert response.data == {
            "data": [
                {
                    "issue": serialize(Group.objects.get(id=busy_event.group.id), self.user),
                    "relations": [{"type": "contributing"}],
                },
                {
                    "issue": serialize(Group.objects.get(id=quiet_event.group.id), self.user),
                    "relations": [{"type": "contributing"}],
                },
            ],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "contributing",
                        "status": "ok",
                        "eventId": metric_occurrence.event_id,
                        # One detector interval (60s) and a minute before the metric issue opened,
                        # at the start of that minute. No end: the metric issue is still open.
                        "start": (open_period.date_started - timedelta(minutes=2))
                        .replace(second=0, microsecond=0)
                        .isoformat(),
                    }
                ]
            },
        }

    def test_contributing_for_unsupported_detectors(self) -> None:
        spans_occurrence, spans_issue = self.store_metric_issue(
            detector_query(dataset="events_analytics_platform", event_types=["trace_item_span"])
        )
        boolean_occurrence, boolean_issue = self.store_metric_issue(
            detector_query(query="transaction:/checkout OR transaction:/cart")
        )

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{spans_issue.id}/related/",
            {"type": "contributing"},
        )

        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "contributing",
                    "status": "not_applicable",
                    "detail": UNSUPPORTED_DATASET_DETAIL,
                    "eventId": spans_occurrence.event_id,
                }
            ]
        }

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{boolean_issue.id}/related/",
            {"type": "contributing"},
        )

        # Issue search doesn't support AND or OR
        assert response.status_code == 200
        assert response.data["meta"] == {
            "types": [
                {
                    "type": "contributing",
                    "status": "not_applicable",
                    "detail": UNSUPPORTED_QUERY_DETAIL,
                    "eventId": boolean_occurrence.event_id,
                }
            ]
        }

    def test_missing_issue_in_detector_query_preserves_investigations(self) -> None:
        occurrence, metric_issue = self.store_metric_issue(
            detector_query(query="!issue:MISSING-123")
        )
        notebook = self.create_notebook(organization=self.organization, title="Checkout latency")
        self.link_investigation(notebook, group=metric_issue)

        with self.feature(INVESTIGATION_FEATURES):
            response = self.client.get(
                f"/api/0/organizations/{self.organization.slug}/issues/{metric_issue.id}/related/",
                {"type": ["contributing", "investigations"]},
            )

        assert response.status_code == 200
        assert response.data["data"] == []
        assert response.data["investigations"][0]["investigation"]["id"] == str(notebook.id)
        assert response.data["meta"]["types"] == [
            {
                "type": "contributing",
                "status": "not_applicable",
                "detail": UNSUPPORTED_QUERY_DETAIL,
                "eventId": occurrence.event_id,
            },
            {"type": "investigations", "status": "ok"},
        ]

    def test_same_title(self) -> None:
        # The same error from other places in the code: grouping makes each one its own issue
        recent_match = self.store_event(
            data={
                **ERROR_EVENT_DATA,
                "fingerprint": ["recent"],
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=self.project.id,
        )
        older_match = self.store_event(
            data={
                **ERROR_EVENT_DATA,
                "fingerprint": ["older"],
                "timestamp": before_now(days=3).isoformat(),
            },
            project_id=self.project.id,
        )
        # Left out: in another project, and last seen before the 14 days searched
        self.store_event(
            data={**ERROR_EVENT_DATA, "timestamp": before_now(minutes=2).isoformat()},
            project_id=self.create_project(organization=self.organization).id,
        )
        self.store_event(
            data={
                **ERROR_EVENT_DATA,
                "fingerprint": ["stale"],
                "timestamp": before_now(days=15).isoformat(),
            },
            project_id=self.project.id,
        )
        assert recent_match.group is not None and older_match.group is not None

        response = self.client.get(self.path, {"type": "same_title"})

        assert response.status_code == 200
        # Most recently seen first, without this issue
        assert response.data == {
            "data": [
                {
                    "issue": serialize(Group.objects.get(id=recent_match.group.id), self.user),
                    "relations": [{"type": "same_title"}],
                },
                {
                    "issue": serialize(Group.objects.get(id=older_match.group.id), self.user),
                    "relations": [{"type": "same_title"}],
                },
            ],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "same_title",
                        "status": "ok",
                        "eventId": self.event.event_id,
                        "title": ERROR_TITLE,
                    }
                ]
            },
        }

        response = self.client.get(self.path, {"type": "same_title", "limit": "1"})

        assert response.status_code == 200
        assert [item["issue"]["id"] for item in response.data["data"]] == [
            str(recent_match.group.id)
        ]

    def test_same_title_matches_the_whole_title_exactly(self) -> None:
        def error(value: str, fingerprint: str) -> dict[str, Any]:
            return {
                "exception": {"values": [{"type": "ValueError", "value": value}]},
                "fingerprint": [fingerprint],
                "timestamp": before_now(minutes=2).isoformat(),
            }

        # Quotes, a backslash, and a * that issue search would read as a wildcard
        value = 'Bad "a*b" in C:\\tmp'
        event = self.store_event(data=error(value, "this"), project_id=self.project.id)
        match = self.store_event(data=error(value, "match"), project_id=self.project.id)
        self.store_event(data=error('Bad "aXb" in C:\\tmp', "wildcard"), project_id=self.project.id)
        self.store_event(data=error(f"{value}, again", "longer"), project_id=self.project.id)

        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{event.group_id}/related/",
            {"type": "same_title"},
        )

        assert response.status_code == 200
        assert [item["issue"]["id"] for item in response.data["data"]] == [str(match.group_id)]
        [meta] = response.data["meta"]["types"]
        assert meta["title"] == f"ValueError: {value}"

    @mock.patch(SUPERGROUPS_URLOPEN)
    def test_same_supergroup(self, mock_seer_request: mock.MagicMock) -> None:
        # Closed membership: a member can read only their own teams' projects
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        other_project = self.create_project(organization=self.organization, teams=[self.team])
        hidden_project = self.create_project(
            organization=self.organization, teams=[self.create_team(organization=self.organization)]
        )
        older_event = self.store_event(
            data={
                "message": "Pool timeout in cart",
                "timestamp": before_now(minutes=5).isoformat(),
            },
            project_id=self.project.id,
        )
        recent_event = self.store_event(
            data={
                "message": "Pool timeout in checkout",
                "timestamp": before_now(minutes=2).isoformat(),
            },
            project_id=other_project.id,
        )
        hidden_event = self.store_event(
            data={"message": "Pool timeout in billing"}, project_id=hidden_project.id
        )
        assert older_event.group and recent_event.group and hidden_event.group
        # Seer returns every issue in the supergroup, this one included
        mock_seer_request.return_value = supergroups_response(
            [self.group.id, older_event.group.id, recent_event.group.id, hidden_event.group.id]
        )
        self.login_as(member)

        with self.feature(SUPERGROUP_FEATURES):
            response = self.client.get(self.path, {"type": "same_supergroup"})

        assert response.status_code == 200
        # Most recently seen first, without this issue or the one the member can't read
        assert response.data == {
            "data": [
                {
                    "issue": serialize(Group.objects.get(id=recent_event.group.id), member),
                    "relations": [{"type": "same_supergroup"}],
                },
                {
                    "issue": serialize(Group.objects.get(id=older_event.group.id), member),
                    "relations": [{"type": "same_supergroup"}],
                },
            ],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "same_supergroup",
                        "status": "ok",
                        "supergroup": {"id": "4821", "title": SUPERGROUP_TITLE},
                    }
                ]
            },
        }
        seer_request = orjson.loads(mock_seer_request.call_args.kwargs["body"])
        assert seer_request == {
            "organization_id": self.organization.id,
            "group_ids": [self.group.id],
        }

    @mock.patch(SUPERGROUPS_URLOPEN)
    def test_same_supergroup_not_applicable(self, mock_seer_request: mock.MagicMock) -> None:
        mock_seer_request.return_value = supergroups_response()
        metric_issue = self.create_group(project=self.project, type=MetricIssue.type_id)

        # Without the clustering flag, Seer builds no supergroups for the organization
        with self.feature("organizations:related-issues-supergroups"):
            response = self.client.get(self.path, {"type": "same_supergroup"})

        assert response.data["meta"]["types"] == [
            {"type": "same_supergroup", "status": "not_applicable", "detail": NOT_ENABLED_DETAIL}
        ]

        with self.feature(SUPERGROUP_FEATURES):
            response = self.client.get(
                f"/api/0/organizations/{self.organization.slug}/issues/{metric_issue.id}/related/",
                {"type": "same_supergroup"},
            )

        assert response.data["meta"]["types"] == [
            {
                "type": "same_supergroup",
                "status": "not_applicable",
                "detail": NON_ERROR_ISSUE_DETAIL,
            }
        ]
        mock_seer_request.assert_not_called()

        # An error issue Seer hasn't put in a supergroup
        with self.feature(SUPERGROUP_FEATURES):
            response = self.client.get(self.path, {"type": "same_supergroup"})

        assert response.data["meta"]["types"] == [
            {
                "type": "same_supergroup",
                "status": "not_applicable",
                "detail": NOT_IN_A_SUPERGROUP_DETAIL,
            }
        ]

    @mock.patch(SUPERGROUPS_URLOPEN)
    def test_supergroups_error(self, mock_seer_request: mock.MagicMock) -> None:
        mock_seer_request.side_effect = [
            HTTPResponse(b"", status=500),
            HTTPResponse(b"<html>Bad Gateway</html>", status=200),
            Urllib3TimeoutError("Read timed out."),
        ]

        with self.feature(SUPERGROUP_FEATURES):
            responses = [
                self.client.get(self.path, {"type": "same_supergroup"}),
                self.client.get(self.path, {"type": "same_supergroup"}),
                self.client.get(self.path, {"type": ["same_supergroup", "same_title"]}),
            ]

        # The only requested type failed, with an error status or a body that isn't JSON
        assert responses[0].status_code == 503
        assert responses[0].data == {"detail": ALL_TYPES_UNAVAILABLE_DETAIL}
        assert responses[1].status_code == 503
        assert responses[1].data == {"detail": ALL_TYPES_UNAVAILABLE_DETAIL}
        # same_title still answered
        assert responses[2].status_code == 200
        assert responses[2].data["meta"]["types"] == [
            {
                "type": "same_title",
                "status": "ok",
                "eventId": self.event.event_id,
                "title": ERROR_TITLE,
            },
            {
                "type": "same_supergroup",
                "status": "unavailable",
                "detail": SUPERGROUPS_UNAVAILABLE_DETAIL,
            },
        ]

    def link_investigation(
        self, notebook: Notebook, reason: str | None = LINK_REASON, **kwargs: Any
    ) -> None:
        """Record that the investigation linked setUp's issue, as a finished run does."""
        self.create_group_action_log_entry(
            type=GroupActionType.INVESTIGATION_LINKED,
            source=ActionSource.SEER_INVESTIGATION,
            data={
                "notebook_id": notebook.id,
                "hypothesis_id": "h-1",
                "hypothesis_statement": HYPOTHESIS,
                "reason": reason,
            },
            **kwargs,
        )

    def test_investigations(self) -> None:
        older = self.create_notebook(organization=self.organization, title="Checkout latency")
        newer = self.create_notebook(organization=self.organization, title="Payment timeouts")
        deleted = self.create_notebook(
            organization=self.organization, title="Cart errors", status=NotebookStatus.ARCHIVED
        )
        self.link_investigation(older, reason=None, date_added=before_now(minutes=10))
        self.link_investigation(deleted, date_added=before_now(minutes=5))
        self.link_investigation(newer, date_added=before_now(minutes=1))

        with self.feature(INVESTIGATION_FEATURES):
            response = self.client.get(self.path, {"type": "investigations"})

        assert response.status_code == 200
        # Most recently linked first, without the deleted investigation
        assert response.data == {
            "data": [],
            "investigations": [
                {
                    "investigation": {"id": str(newer.id), "title": "Payment timeouts"},
                    "hypothesisStatement": HYPOTHESIS,
                    "reason": LINK_REASON,
                },
                {
                    "investigation": {"id": str(older.id), "title": "Checkout latency"},
                    "hypothesisStatement": HYPOTHESIS,
                    "reason": None,
                },
            ],
            "meta": {"types": [{"type": "investigations", "status": "ok"}]},
        }

    def test_investigations_not_applicable(self) -> None:
        self.link_investigation(
            self.create_notebook(organization=self.organization, title="Checkout latency")
        )
        not_applicable = {
            "data": [],
            "investigations": [],
            "meta": {
                "types": [
                    {
                        "type": "investigations",
                        "status": "not_applicable",
                        "detail": NO_INVESTIGATION_ACCESS_DETAIL,
                    }
                ]
            },
        }

        # Without the issue links flag
        with self.feature("organizations:investigations"):
            response = self.client.get(self.path, {"type": "investigations"})

        assert response.status_code == 200
        assert response.data == not_applicable

        # The endpoint needs only event:read, but investigations need an org scope
        token = self.create_user_auth_token(user=self.user, scope_list=["event:read"])
        with self.feature(INVESTIGATION_FEATURES):
            response = self.client.get(
                self.path, {"type": "investigations"}, HTTP_AUTHORIZATION=f"Bearer {token.token}"
            )

        assert response.status_code == 200
        assert response.data == not_applicable

    @mock.patch(ISSUE_SEARCH_SNUBA_QUERY, side_effect=QueryExecutionError("timeout"))
    def test_issue_search_error(self, mock_snuba_query: mock.MagicMock) -> None:
        _, metric_issue = self.store_metric_issue(detector_query())

        # setUp's error issue is a candidate for the search, so it reaches Snuba
        response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{metric_issue.id}/related/",
            {"type": "contributing"},
        )

        # The only requested type failed
        assert response.status_code == 503
        assert response.data == {"detail": ALL_TYPES_UNAVAILABLE_DETAIL}

        response = self.client.get(self.path, {"type": "same_title"})

        assert response.status_code == 503
        assert response.data == {"detail": ALL_TYPES_UNAVAILABLE_DETAIL}
        mock_snuba_query.assert_called()

    @override_options({"seer.similarity-killswitch.enabled": True})
    @mock.patch(SEER_URLOPEN)
    def test_killswitch(self, mock_seer_request: mock.MagicMock) -> None:
        response = self.client.get(self.path, {"type": "similar_stacktrace"})

        # The only requested type failed
        assert response.status_code == 503
        assert response.data == {"detail": ALL_TYPES_UNAVAILABLE_DETAIL}
        mock_seer_request.assert_not_called()

    @mock.patch(SEER_URLOPEN)
    def test_invalid_params(self, mock_seer_request: mock.MagicMock) -> None:
        response = self.client.get(self.path, {"type": "nope"})
        assert response.status_code == 400
        assert "type" in response.data["detail"]

        response = self.client.get(self.path, {"limit": "101"})
        assert response.status_code == 400
        assert "limit" in response.data["detail"]

        response = self.client.get(self.path, {"eventId": "nope"})
        assert response.status_code == 400
        assert "eventId" in response.data["detail"]

        mock_seer_request.assert_not_called()
