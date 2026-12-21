import signal
import time
from types import FrameType
from unittest import mock

import pytest
import sentry_sdk
from django.db import connection, connections, transaction
from django.db.utils import DataError, InterfaceError, OperationalError
from django.http import HttpRequest
from django.test import override_settings
from django.urls import resolve
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.app import env
from sentry.constants import MAX_CULPRIT_LENGTH
from sentry.db.postgres import savepoint_overflow
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.taskworker.timeout import timeout_alarm
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.testutils.pytest.fixtures import django_db_all


class CursorWrapperTestCase(TestCase):
    def test_null_byte(self) -> None:
        cursor = connection.cursor()
        cursor.execute("SELECT %s", [b"Ma\x00tt"])
        assert bytes(cursor.fetchone()[0]) == b"Ma\x00tt"

        cursor = connection.cursor()
        cursor.execute("SELECT %(name)s", {"name": b"Ma\x00tt"})
        assert bytes(cursor.fetchone()[0]) == b"Ma\x00tt"

    def test_null_character(self) -> None:
        cursor = connection.cursor()

        cursor.execute("SELECT %s", ["Ma\x00tt"])
        assert cursor.fetchone()[0] == "Matt"

        cursor.execute("SELECT %(name)s", {"name": "Ma\x00tt"})
        assert cursor.fetchone()[0] == "Matt"

    def test_null_byte_at_max_len_bytes(self) -> None:
        cursor = connection.cursor()

        long_bytes = (b"a" * (MAX_CULPRIT_LENGTH - 1)) + b"\x00"

        cursor.execute("SELECT %s", [long_bytes])
        long_bytes_from_db = bytes(cursor.fetchone()[0])
        assert long_bytes_from_db == long_bytes

        cursor.execute("SELECT %(long_bytes)s", {"long_bytes": long_bytes})
        long_bytes_from_db = bytes(cursor.fetchone()[0])
        assert long_bytes_from_db == long_bytes

    def test_null_character_at_max_len_str(self) -> None:
        cursor = connection.cursor()

        long_str = ("a" * (MAX_CULPRIT_LENGTH - 1)) + "\x00"

        cursor.execute("SELECT %s", [long_str])
        long_str_from_db = cursor.fetchone()[0]
        assert long_str_from_db == ("a" * (MAX_CULPRIT_LENGTH - 1))

        cursor.execute("SELECT %(long_str)s", {"long_str": long_str})
        long_str_from_db = cursor.fetchone()[0]
        assert long_str_from_db == ("a" * (MAX_CULPRIT_LENGTH - 1))

    def test_lone_surrogates(self) -> None:
        cursor = connection.cursor()

        bad_str = "Hello\ud83dWorld🇦🇹!"
        cursor.execute("SELECT %s", [bad_str])
        bad_str_from_db = cursor.fetchone()[0]
        assert bad_str_from_db == "HelloWorld🇦🇹!"

        cursor.execute("SELECT %(bad_str)s", {"bad_str": bad_str})
        bad_str_from_db = cursor.fetchone()[0]
        assert bad_str_from_db == "HelloWorld🇦🇹!"


def _open_savepoints(count: int) -> None:
    for _ in range(count):
        with transaction.atomic(using="default"):
            pass


def _raise_deadline_exceeded(signum: int, frame: FrameType | None) -> None:
    raise ProcessingDeadlineExceeded


def _request_resolved_to(path: str) -> HttpRequest:
    request = HttpRequest()
    request.resolver_match = resolve(path)
    return request


class SavepointMetricsTest(TransactionTestCase):
    @override_settings(
        SENTRY_SAVEPOINT_OVERFLOW_DSN="https://public@o1.ingest.example.com/1",
        SENTRY_LOCAL_CELL="us",
    )
    @mock.patch.object(savepoint_overflow, "_overflow_scope", None)
    @mock.patch("sentry.db.postgres.base.current_task")
    @mock.patch("sentry.db.postgres.base.metrics")
    def test_reports_savepoints_per_transaction(
        self, metrics: mock.MagicMock, current_task: mock.MagicMock
    ) -> None:
        current_task.return_value = mock.Mock(taskname="sentry.tasks.example")
        metrics.distribution.side_effect = RuntimeError
        tags = {
            "taskname": "sentry.tasks.example",
            "view": "none",
            "consumer_name": "none",
            "alias": "default",
        }
        api_tags = {**tags, "view": "sentry-api-0-organization-teams"}
        rpc_tags = {**tags, "view": "rpc:organization.get_organization_by_id"}
        api_request = _request_resolved_to("/api/0/organizations/example/teams/")
        rpc_request = _request_resolved_to(
            "/api/0/internal/rpc/organization/get_organization_by_id/"
        )
        overflow = mock.call("db.transaction.savepoint_overflow", tags=tags, sample_rate=1.0)
        savepoint_overflow.setup_overflow_client()
        overflow_scope = savepoint_overflow._overflow_scope
        assert overflow_scope is not None
        overflow_client = overflow_scope.client
        assert isinstance(overflow_client, sentry_sdk.Client)
        transport = mock.Mock()
        overflow_client.transport = transport
        overflow_client.capture_event({"message": "an unrelated error"})

        with sentry_sdk.isolation_scope() as request_scope:
            request_scope.set_user({"email": "user@example.com"})
            request_scope.set_tag("organization.slug", "org-slug")
            request_scope.add_event_processor(
                lambda event, hint: {**event, "request": {"url": "https://example.com/"}}
            )
            active_trace = sentry_sdk.get_current_scope().get_trace_context()
            with transaction.atomic(using="default"):
                _open_savepoints(64)
                assert metrics.incr.call_args_list == []
                _open_savepoints(1)
                assert metrics.incr.call_args_list == [overflow]
                _open_savepoints(5)

        [envelope] = [call.args[0] for call in transport.capture_envelope.call_args_list]
        event = envelope.get_event()
        frames = event["threads"]["values"][0]["stacktrace"]["frames"]
        functions = {frame["function"] for frame in frames}
        in_app_modules = {frame["module"] for frame in frames if frame.get("in_app")}
        assert event["tags"] == {**tags, "sentry_region": "us"}
        assert event["transaction"] == "sentry.tasks.example"
        assert event["contexts"]["trace"] == {
            "trace_id": active_trace["trace_id"],
            "span_id": active_trace["span_id"],
        }
        assert "test_reports_savepoints_per_transaction" in functions
        assert "sentry.db.postgres.base" in in_app_modules
        assert not any("vars" in frame for frame in frames)
        assert "user" not in event
        assert "request" not in event

        with mock.patch(
            "sentry.db.postgres.base.report_savepoint_overflow", side_effect=RuntimeError
        ):
            with transaction.atomic(using="default"):
                _open_savepoints(65)

        with transaction.atomic(using="default"):
            _open_savepoints(9)

        with transaction.atomic(using="default"):
            with transaction.atomic(using="default"):
                _open_savepoints(40)
                transaction.set_rollback(True, using="default")
            for _ in range(70):
                with pytest.raises(ValueError):
                    with transaction.atomic(using="default"):
                        raise ValueError
            _open_savepoints(40)

        with env.active_request(api_request), pytest.raises(ValueError):
            with transaction.atomic(using="default"):
                _open_savepoints(10)
                raise ValueError

        with env.active_request(rpc_request):
            transaction.set_autocommit(False, using="default")
            for _ in range(10):
                transaction.savepoint(using="default")
            connection.close()

        assert metrics.incr.call_args_list == [overflow, overflow]
        assert transport.capture_envelope.call_count == 1
        assert metrics.distribution.call_args_list == [
            mock.call("db.transaction.savepoints", 70, tags=tags, sample_rate=1.0),
            mock.call("db.transaction.savepoints", 65, tags=tags, sample_rate=1.0),
            mock.call("db.transaction.savepoints", 41, tags=tags, sample_rate=1.0),
            mock.call("db.transaction.savepoints", 10, tags=api_tags, sample_rate=1.0),
            mock.call("db.transaction.savepoints", 10, tags=rpc_tags, sample_rate=1.0),
        ]

    @override_settings(SENTRY_SAVEPOINT_OVERFLOW_DSN="https://public@o1.ingest.example.com/1")
    @mock.patch.object(savepoint_overflow, "_overflow_scope", None)
    def test_names_the_consumer_an_overflow_happens_in(self) -> None:
        savepoint_overflow.setup_overflow_client()
        overflow_scope = savepoint_overflow._overflow_scope
        assert overflow_scope is not None
        overflow_client = overflow_scope.client
        assert isinstance(overflow_client, sentry_sdk.Client)
        transport = mock.Mock()
        overflow_client.transport = transport

        with (
            mock.patch.dict("os.environ", {"SENTRY_CONSUMER_NAME": "ingest-occurrences"}),
            transaction.atomic(using="default"),
        ):
            _open_savepoints(65)

        [envelope] = [call.args[0] for call in transport.capture_envelope.call_args_list]
        event = envelope.get_event()
        assert event["transaction"] == "ingest-occurrences"
        assert event["tags"]["consumer_name"] == "ingest-occurrences"

    @override_settings(SENTRY_SAVEPOINT_OVERFLOW_DSN="https://public@o1.ingest.example.com/1")
    @mock.patch.object(savepoint_overflow, "_overflow_scope", None)
    def test_task_deadline_during_an_overflow_report_still_fires(self) -> None:
        savepoint_overflow.setup_overflow_client()
        overflow_scope = savepoint_overflow._overflow_scope
        assert overflow_scope is not None
        overflow_client = overflow_scope.client
        assert isinstance(overflow_client, sentry_sdk.Client)
        overflow_client.transport = mock.Mock()

        def reach_deadline(**kwargs: object) -> None:
            signal.setitimer(signal.ITIMER_REAL, 0.001)
            time.sleep(1)

        with (
            mock.patch("sentry_sdk.client.current_stacktrace", side_effect=reach_deadline),
            timeout_alarm(60, _raise_deadline_exceeded),
            pytest.raises(ProcessingDeadlineExceeded),
            transaction.atomic(using="default"),
        ):
            _open_savepoints(65)


def _drop_the_connection_from_the_server(alias: str = "default") -> None:
    connection = connections[alias]
    connection.ensure_connection()
    assert connection.connection is not None
    backend_pid = connection.connection.info.backend_pid

    killer = connection.get_new_connection(connection.get_connection_params())
    try:
        killer.autocommit = True
        with killer.cursor() as cursor:
            cursor.execute("SELECT pg_terminate_backend(%s)", [backend_pid])
            assert cursor.fetchone() == (True,)
    finally:
        killer.close()


def _select_one(alias: str = "default") -> int:
    with connections[alias].cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone()[0]


class DroppedConnectionTest(TransactionTestCase):
    def _drop_and_fail_one_query(self, alias: str = "default") -> object:
        _drop_the_connection_from_the_server(alias)
        with pytest.raises((OperationalError, InterfaceError)):
            _select_one(alias)
        dead_connection = connections[alias].connection
        assert dead_connection is not None
        assert dead_connection.closed
        return dead_connection

    def test_query_after_drop_reconnects(self) -> None:
        dead_connection = self._drop_and_fail_one_query()

        assert _select_one() == 1
        assert connection.connection is not dead_connection

    def test_atomic_after_drop_reconnects(self) -> None:
        dead_connection = self._drop_and_fail_one_query()

        with transaction.atomic(using="default"):
            assert _select_one() == 1
        assert connection.connection is not dead_connection

    def test_drop_inside_atomic_is_not_replaced(self) -> None:
        with pytest.raises((OperationalError, InterfaceError)):
            with transaction.atomic(using="default"):
                dead_connection = self._drop_and_fail_one_query()
                try:
                    _select_one()
                finally:
                    assert connection.connection is dead_connection

        assert _select_one() == 1

    def test_atomic_on_another_alias_reconnects_inside_an_open_atomic(self) -> None:
        with transaction.atomic(using="default"):
            # Using a second db inside another db's transaction is what this test is about.
            with in_test_hide_transaction_boundary():
                dead_connection = self._drop_and_fail_one_query("secondary")

                with transaction.atomic(using="secondary"):
                    assert _select_one("secondary") == 1
            assert connections["secondary"].connection is not dead_connection
            assert _select_one() == 1


@django_db_all
def test_sql_note() -> None:
    with pytest.raises(DataError) as excinfo:
        connection.cursor().execute("select 1/0")
    assert excinfo.value.__notes__ == ["SQL: select 1/0"]
