import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.urls import reverse

from sentry.sessions_v2.fixtures import FixtureSession, build_session_items
from sentry.testutils.cases import (
    APITestCase,
    BaseSpansTestCase,
    OccurrenceTestCase,
    OurLogTestCase,
    SpanTestCase,
)
from sentry.testutils.helpers.features import with_feature

# These tests store rows in Snuba, and Snuba's test reset truncates every EAP table of the
# ClickHouse it runs against. Never run them against a ClickHouse that holds data you keep:
# locally they are skipped unless SENTRY_SESSIONS_V2_SNUBA_TESTS=1. The endpoints' unit tests,
# with Snuba mocked, are in test_organization_sessions.py.
pytestmark = pytest.mark.skipif(
    os.environ.get("SENTRY_SESSIONS_V2_SNUBA_TESTS") != "1" and not os.environ.get("CI"),
    reason="truncates the EAP tables of the ClickHouse it runs against",
)

FEATURE = "organizations:sessions-v2"


class SessionsV2EndpointTestCase(
    BaseSpansTestCase, SpanTestCase, OurLogTestCase, OccurrenceTestCase, APITestCase
):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.now = datetime.now(UTC).replace(microsecond=0)

    def store_session(self, **kwargs: Any) -> FixtureSession:
        kwargs.setdefault("started", self.now - timedelta(hours=1))
        session = FixtureSession(
            organization_id=self.organization.id,
            project_id=self.project.id,
            **kwargs,
        )
        self.store_eap_items(build_session_items(session))
        return session


class OrganizationSessionsV2EndpointTest(SessionsV2EndpointTestCase):
    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-sessions-v2",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_without_feature(self) -> None:
        response = self.client.get(self.url())
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_empty(self) -> None:
        response = self.client.get(self.url())
        assert response.status_code == 200, response.data
        assert response.data == []

    @with_feature(FEATURE)
    def test_lists_sessions_with_latest_state(self) -> None:
        crashed = self.store_session(
            status="crashed",
            errors=1,
            user={"id": "cust-1", "email": "cust-1@example.com"},
            attributes={"flags.new_checkout": "true", "os.name": "macOS"},
            started=self.now - timedelta(hours=2),
        )
        exited = self.store_session(
            status="exited",
            user={"id": "cust-2"},
            started=self.now - timedelta(hours=1),
        )

        response = self.client.get(self.url(), {"flag": "new_checkout"})
        assert response.status_code == 200, response.data
        assert [row["sessionId"] for row in response.data] == [
            exited.session_id,
            crashed.session_id,
        ]
        row = response.data[1]
        assert row["status"] == "crashed"
        assert row["healthy"] is False
        assert row["errors"] == 1
        assert row["user"] == {"id": "cust-1", "email": "cust-1@example.com", "username": None}
        assert row["release"] == "demo@1.0.0"
        assert row["osName"] == "macOS"
        assert row["endReason"] == "crash"
        assert row["flags"] == {"new_checkout": "true"}
        assert row["projectId"] == self.project.id
        assert row["duration"] == 300.0
        assert response.data[0]["status"] == "exited"
        assert response.data[0]["healthy"] is True

    @with_feature(FEATURE)
    def test_query_and_sort(self) -> None:
        self.store_session(status="exited", started=self.now - timedelta(hours=3))
        crashed = self.store_session(status="crashed", errors=3)

        response = self.client.get(self.url(), {"query": "session.status:crashed"})
        assert response.status_code == 200, response.data
        assert [row["sessionId"] for row in response.data] == [crashed.session_id]

        response = self.client.get(self.url(), {"sort": "-errors"})
        assert response.status_code == 200, response.data
        assert response.data[0]["sessionId"] == crashed.session_id

    @with_feature(FEATURE)
    def test_invalid_sort(self) -> None:
        response = self.client.get(self.url(), {"sort": "nope"})
        assert response.status_code == 400

    @with_feature(FEATURE)
    def test_pagination(self) -> None:
        for hours in range(3):
            self.store_session(started=self.now - timedelta(hours=hours + 1))
        response = self.client.get(self.url(), {"per_page": 2})
        assert response.status_code == 200, response.data
        assert len(response.data) == 2
        assert 'rel="next"; results="true"' in response["Link"]

    @with_feature(FEATURE)
    def test_errors_join_on_session_id(self) -> None:
        session = self.store_session(status="exited", errors=1)
        occurrence = self.create_eap_occurrence(
            group_id=123,
            timestamp=self.now - timedelta(minutes=50),
        )
        occurrence.session_id = session.session_id
        self.store_eap_items([occurrence])

        response = self.client.get(self.url())
        assert response.status_code == 200, response.data
        assert response.data[0]["errorEventCount"] == 1
        assert response.data[0]["issueIds"] == [123]

    @with_feature(FEATURE)
    def test_ignores_release_health_bucket_rows(self) -> None:
        from sentry.sessions_v2.fixtures import build_session_update_item

        bucket = build_session_update_item(
            organization_id=self.organization.id,
            project_id=self.project.id,
            session_id=str(uuid4()),
            timestamp=self.now - timedelta(minutes=5),
            started=self.now - timedelta(minutes=5),
        )
        # Relay's release health buckets have no session.status or session id.
        del bucket.attributes["session.status"]
        bucket.session_id = ""
        self.store_eap_items([bucket])

        response = self.client.get(self.url())
        assert response.status_code == 200, response.data
        assert response.data == []


class OrganizationUserSessionsEndpointTest(SessionsV2EndpointTestCase):
    def url(self, user_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-user-sessions",
            kwargs={"organization_id_or_slug": self.organization.slug, "user_id": user_id},
        )

    def test_without_feature(self) -> None:
        response = self.client.get(self.url("cust-1"))
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_only_the_users_sessions(self) -> None:
        mine = self.store_session(user={"id": "cust-4217"})
        self.store_session(user={"id": "cust-1001"})

        response = self.client.get(self.url("cust-4217"))
        assert response.status_code == 200, response.data
        assert [row["sessionId"] for row in response.data] == [mine.session_id]
        assert response.data[0]["user"]["id"] == "cust-4217"

    @with_feature(FEATURE)
    def test_user_id_is_escaped(self) -> None:
        self.store_session(user={"id": "a*"})
        self.store_session(user={"id": "ab"})
        response = self.client.get(self.url("a*"))
        assert response.status_code == 200, response.data
        assert [row["user"]["id"] for row in response.data] == ["a*"]


class OrganizationSessionTelemetryEndpointTest(SessionsV2EndpointTestCase):
    def url(self, session_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-session-telemetry",
            kwargs={"organization_id_or_slug": self.organization.slug, "session_id": session_id},
        )

    def test_without_feature(self) -> None:
        response = self.client.get(self.url(str(uuid4())))
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_not_a_uuid(self) -> None:
        response = self.client.get(self.url("not-a-uuid"))
        assert response.status_code == 400

    @with_feature(FEATURE)
    def test_unknown_session(self) -> None:
        response = self.client.get(self.url(str(uuid4())))
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_merges_every_item_type_by_time(self) -> None:
        session = self.store_session(status="exited", errors=1)
        other = self.store_session(status="exited")
        trace_id = uuid4().hex

        log = self.create_ourlog(
            {"body": "payment failed", "trace_id": trace_id},
            timestamp=(self.now - timedelta(minutes=58)).replace(tzinfo=None),
        )
        log.session_id = session.session_id
        other_log = self.create_ourlog(
            {"body": "someone else", "trace_id": trace_id},
            timestamp=(self.now - timedelta(minutes=58)).replace(tzinfo=None),
        )
        other_log.session_id = other.session_id
        occurrence = self.create_eap_occurrence(
            group_id=7,
            trace_id=trace_id,
            timestamp=self.now - timedelta(minutes=57),
            title="ZeroDivisionError",
        )
        occurrence.session_id = session.session_id
        self.store_eap_items([log, other_log, occurrence])

        response = self.client.get(self.url(session.session_id))
        assert response.status_code == 200, response.data
        data = response.data
        assert data["sessionId"] == session.session_id
        kinds = [item["kind"] for item in data["items"]]
        # init at -60m, log at -58m, error bump at -57.5m, error at -57m, end at -55m
        assert kinds == ["session", "log", "session", "error", "session"]
        assert data["counts"]["session"] == 3
        assert data["counts"]["log"] == 1
        assert data["counts"]["error"] == 1
        assert data["traceIds"] == [trace_id]
        assert data["issueIds"] == [7]
        assert data["truncated"] is False
        log_item = data["items"][1]
        assert log_item["summary"]["body"] == "payment failed"
        assert log_item["attributes"] is None
        timestamps = [item["timestamp"] for item in data["items"]]
        assert timestamps == sorted(timestamps)

    @with_feature(FEATURE)
    def test_kind_filter_and_attributes(self) -> None:
        session = self.store_session(status="exited")
        response = self.client.get(
            self.url(session.session_id), {"kind": "session", "attributes": "1"}
        )
        assert response.status_code == 200, response.data
        assert {item["kind"] for item in response.data["items"]} == {"session"}
        assert response.data["items"][0]["attributes"]["session.status"] == "ok"
        assert set(response.data["counts"]) == {"session"}

    @with_feature(FEATURE)
    def test_limit(self) -> None:
        session = self.store_session(status="exited", errors=2)
        response = self.client.get(self.url(session.session_id), {"limit": 2})
        assert response.status_code == 200, response.data
        assert len(response.data["items"]) == 2
        assert response.data["truncated"] is True
