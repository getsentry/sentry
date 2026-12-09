from collections.abc import Iterator
from time import time
from typing import Any
from unittest import mock
from unittest.mock import MagicMock

import meteorjson as orjson
import pytest
from django.test import override_settings
from taskbroker_client.state import CurrentTaskState
from urllib3.response import HTTPResponse

from sentry import nodestore, options, quotas
from sentry.db.models.fields.node import NodeData
from sentry.event_manager import EventManager
from sentry.exceptions import HashDiscarded
from sentry.ingest.types import ConsumerType
from sentry.models.group import Group
from sentry.models.groupredirect import GroupRedirect
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.services.eventstore.models import Event
from sentry.services.eventstore.processing import (
    event_processing_store,
    transaction_processing_store,
)
from sentry.tasks.store import (
    PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS,
    SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS,
    is_process_disabled,
    preprocess_event,
    process_event,
    retry_persist_error_event,
    retry_persist_transaction_event,
    save_event,
    save_event_attachments,
    save_event_transaction,
    should_process,
)
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.task_runner import BurstTaskRunner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils.cache import cache_key_for_event
from sentry.utils.event_tracker import TransactionStageStatus
from sentry.utils.kvstore.bigtable import BigtableTransientError, _bigtable_operation_timeout
from sentry.viewer_context import (
    ActorType,
    ViewerContext,
    decode_viewer_context,
    get_viewer_context,
)

EVENT_ID = "cc3e6c2bb6b6498097f336d1e6979f4b"
# Queued tasks are recorded by name: `instrumented_task` returns a wrapper, not the task.
RETRY_TASK_NAME = "sentry.tasks.store.retry_persist_error_event"
TRANSACTION_RETRY_TASK_NAME = "sentry.tasks.store.retry_persist_transaction_event"


def _remove_extra(data: dict[str, Any]) -> Any:
    del data["extra"]
    return data


def _noop(data: dict[str, Any]) -> Any:
    return None


def _put_on_hold(data: dict[str, Any]) -> Any:
    data["unprocessed"] = True
    return data


@pytest.fixture
def mock_save_event() -> Iterator[MagicMock]:
    with mock.patch("sentry.tasks.store.save_event") as m:
        yield m


@pytest.fixture
def mock_save_event_transaction() -> Iterator[MagicMock]:
    with mock.patch("sentry.tasks.store.save_event_transaction") as m:
        yield m


@pytest.fixture
def mock_process_event() -> Iterator[MagicMock]:
    with mock.patch("sentry.tasks.store.process_event") as m:
        yield m


@pytest.fixture
def mock_symbolicate_event() -> Iterator[MagicMock]:
    with mock.patch("sentry.tasks.symbolication.symbolicate_event") as m:
        yield m


@pytest.fixture
def mock_event_processing_store() -> Iterator[MagicMock]:
    with mock.patch("sentry.services.eventstore.processing.event_processing_store") as m:
        m.store.return_value = "e:1"
        yield m


@pytest.fixture
def mock_transaction_processing_store() -> Iterator[MagicMock]:
    with mock.patch("sentry.services.eventstore.processing.transaction_processing_store") as m:
        yield m


@pytest.fixture
def mock_refund() -> Iterator[MagicMock]:
    with mock.patch.object(quotas, "refund") as m:
        yield m


@pytest.fixture
def mock_get_preprocessors() -> Iterator[MagicMock]:
    with mock.patch("sentry.tasks.store.get_event_preprocessors") as m:
        yield m


@django_db_all
def test_move_to_process_event(
    default_project: Project,
    mock_process_event: MagicMock,
    mock_save_event: MagicMock,
    mock_symbolicate_event: MagicMock,
    mock_get_preprocessors: MagicMock,
) -> None:
    mock_get_preprocessors.return_value = [_remove_extra, _noop]
    data = {
        "project": default_project.id,
        "platform": "mattlang",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    preprocess_event(cache_key="", data=data)

    assert mock_symbolicate_event.delay.call_count == 0
    assert mock_process_event.delay.call_count == 1
    assert mock_save_event.delay.call_count == 0


@django_db_all
def test_move_to_process_event_inline_save_event_still_submits_process_event(
    default_project: Project,
    mock_process_event: MagicMock,
    mock_save_event: MagicMock,
    mock_symbolicate_event: MagicMock,
    mock_get_preprocessors: MagicMock,
) -> None:
    mock_get_preprocessors.return_value = [_noop]
    data = {
        "project": default_project.id,
        "platform": "noop",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    preprocess_event(cache_key="e:1", data=data, event_id=EVENT_ID, inline_save_event=True)

    assert mock_symbolicate_event.delay.call_count == 0
    mock_process_event.delay.assert_called_once_with(
        cache_key=cache_key_for_event(data),
        start_time=None,
        event_id=EVENT_ID,
        data_has_changed=False,
        from_symbolicate=False,
        has_attachments=False,
        data=None,
        unprocessed=None,
    )
    assert mock_save_event.call_count == 0
    assert mock_save_event.delay.call_count == 0


@django_db_all
def test_move_to_save_event(
    default_project: Project,
    mock_process_event: MagicMock,
    mock_save_event: MagicMock,
    mock_symbolicate_event: MagicMock,
) -> None:
    data = {
        "project": default_project.id,
        "platform": "NOTMATTLANG",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    preprocess_event(cache_key="", data=data)

    assert mock_symbolicate_event.delay.call_count == 0
    assert mock_process_event.delay.call_count == 0
    assert mock_save_event.delay.call_count == 1


@django_db_all
def test_move_to_save_event_inline(
    default_project: Project,
    mock_process_event: MagicMock,
    mock_save_event: MagicMock,
    mock_symbolicate_event: MagicMock,
) -> None:
    data = {
        "project": default_project.id,
        "platform": "NOTMATTLANG",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    preprocess_event(cache_key="e:1", data=data, event_id=EVENT_ID, inline_save_event=True)

    assert mock_symbolicate_event.delay.call_count == 0
    assert mock_process_event.delay.call_count == 0
    mock_save_event.assert_called_once_with(
        cache_key=cache_key_for_event(data),
        data=None,
        start_time=None,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )
    assert mock_save_event.delay.call_count == 0


@django_db_all
@pytest.mark.parametrize("cache_key,expected_writes", [("e:1", 1), (None, 0)])
def test_process_event_mutate_and_save(
    default_project: Project,
    mock_event_processing_store: MagicMock,
    mock_save_event: MagicMock,
    mock_get_preprocessors: MagicMock,
    cache_key: str,
    expected_writes: int,
) -> None:
    mock_get_preprocessors.return_value = [_remove_extra, _noop]

    data = {
        "project": default_project.id,
        "platform": "mattlang",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
        "_attachments": [{"id": 0, "key": "attachment-key", "name": "dump.dmp"}],
    }

    mock_event_processing_store.get.return_value = data
    mock_event_processing_store.store.return_value = cache_key

    attachments = data["_attachments"]
    inline_data = data if cache_key is None else None
    process_event(cache_key=cache_key, data=inline_data, start_time=1)

    assert "extra" not in data
    assert data["_attachments"] == attachments
    assert mock_event_processing_store.store.call_args_list == [mock.call(data)] * expected_writes
    assert mock_event_processing_store.get.call_count == expected_writes

    mock_save_event.delay.assert_called_once_with(
        cache_key=cache_key,
        data=inline_data,
        start_time=1,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )


@django_db_all
def test_process_event_no_mutate_and_save(
    default_project: Project,
    mock_event_processing_store: MagicMock,
    mock_save_event: MagicMock,
    mock_get_preprocessors: MagicMock,
) -> None:
    mock_get_preprocessors.return_value = [_noop]

    data = {
        "project": default_project.id,
        "platform": "noop",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    mock_event_processing_store.get.return_value = data

    with override_options(
        {"store.enable-inline-payloads": 0.0, "store.disable-processing-store": True}
    ):
        process_event(cache_key="e:1", start_time=1)

    mock_event_processing_store.get.assert_called_once_with("e:1")

    # A working key always causes a write, including unchanged payloads.
    mock_event_processing_store.store.assert_called_once_with(data)

    mock_save_event.delay.assert_called_once_with(
        cache_key="e:1",
        data=None,
        start_time=1,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )


@django_db_all
@pytest.mark.parametrize(
    "cache_key,expected_writes,send_inline", [(None, 0, True), ("e:working", 1, False)]
)
@pytest.mark.parametrize("load_shed", (False, True))
def test_process_event_payload_transport(
    default_project: Project,
    mock_event_processing_store: MagicMock,
    mock_save_event: MagicMock,
    mock_get_preprocessors: MagicMock,
    cache_key: str,
    expected_writes: int,
    send_inline: bool,
    load_shed: bool,
) -> None:
    data = {"project": default_project.id, "event_id": EVENT_ID, "platform": "python"}
    mock_get_preprocessors.return_value = [_noop]
    mock_event_processing_store.store.return_value = cache_key
    with (
        override_options(
            {
                "store.enable-inline-payloads": float(send_inline),
                "store.disable-processing-store": send_inline,
            }
        ),
        mock.patch("sentry.tasks.store.is_process_disabled", return_value=load_shed),
    ):
        process_event(cache_key=cache_key, data=data)

    mock_event_processing_store.get.assert_not_called()
    assert mock_event_processing_store.store.call_count == expected_writes
    assert mock_save_event.delay.call_args.kwargs["data"] == (data if send_inline else None)
    assert mock_save_event.delay.call_args.kwargs["cache_key"] == cache_key


@django_db_all
def test_process_event_unprocessed(
    default_project: Project,
    mock_event_processing_store: MagicMock,
    mock_save_event: MagicMock,
    mock_get_preprocessors: MagicMock,
) -> None:
    mock_get_preprocessors.return_value = [_put_on_hold]

    data = {
        "project": default_project.id,
        "platform": "holdmeclose",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    mock_event_processing_store.get.return_value = data
    mock_event_processing_store.store.return_value = "e:1"

    process_event(cache_key="e:1", start_time=1)

    ((_, (event,), _),) = mock_event_processing_store.store.mock_calls
    assert event["unprocessed"] is True

    mock_save_event.delay.assert_called_once_with(
        cache_key="e:1",
        data=None,
        start_time=1,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )


@django_db_all
def test_hash_discarded_raised(default_project: Project, mock_refund: MagicMock) -> None:
    data = {
        "project": default_project.id,
        "platform": "NOTMATTLANG",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    now = time()
    mock_save = mock.Mock()
    mock_save.side_effect = HashDiscarded
    with mock.patch.object(EventManager, "save", mock_save):
        save_event(data=data, start_time=now)
        # should be caught


@django_db_all
@pytest.mark.parametrize("inline", [False, True])
def test_save_event_start_is_persisted_before_grouping(
    default_project: Project, inline: bool
) -> None:
    manager = EventManager(
        {
            "project": default_project.id,
            "platform": "python",
            "event_id": EVENT_ID,
            "logentry": {"formatted": "test save start"},
        }
    )
    manager.normalize()
    data = manager.get_data()
    data["project"] = default_project.id
    data["save_event_start"] = 1
    cache_key = event_processing_store.store(data)
    saved_events = []
    original_save = EventManager.save

    with freeze_time() as clock:
        save_started = time()

        def slow_save(manager: Any, **kwargs: Any) -> Any:
            assert manager.get_data()["save_event_start"] == save_started
            clock.shift(5)
            event = original_save(manager, **kwargs)
            saved_events.append(event)
            return event

        with mock.patch.object(EventManager, "save", autospec=True, side_effect=slow_save):
            save_event(
                data=data if inline else None,
                cache_key=cache_key,
                project_id=default_project.id,
            )

    assert len(saved_events) == 1
    persisted = nodestore.backend.get(saved_events[0].data.id)
    assert persisted is not None
    assert persisted["save_event_start"] == save_started
    # nodestore_insert comes from datetime.now(), which has microsecond precision, while
    # time() returns the float of the frozen nanoseconds. About 7% of start times round
    # differently, so compare to the microsecond.
    assert persisted["nodestore_insert"] == pytest.approx(save_started + 5, abs=1e-6)


@django_db_all
def test_save_event_sets_viewer_context(default_project: Project) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
    }

    captured_vc = None

    def capture_vc(*args: Any, **kwargs: Any) -> None:
        nonlocal captured_vc
        captured_vc = get_viewer_context()
        raise HashDiscarded("stop after capturing")

    with mock.patch.object(EventManager, "save", side_effect=capture_vc):
        save_event(data=data, start_time=time())

    assert isinstance(captured_vc, ViewerContext)
    assert captured_vc.organization_id == default_project.organization_id
    assert captured_vc.project_id == default_project.id
    assert captured_vc.actor.type == ActorType.SYSTEM


@django_db_all
@pytest.mark.parametrize(
    ("disabled", "expected_timeout"), [(False, SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS), (True, None)]
)
def test_save_event_bigtable_operation_timeout(
    default_project: Project, disabled: bool, expected_timeout: float | None
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
    }

    captured_timeout = None

    def capture_timeout(*args: Any, **kwargs: Any) -> None:
        nonlocal captured_timeout
        captured_timeout = _bigtable_operation_timeout.get()
        raise HashDiscarded("stop after capturing")

    with (
        override_options({"store.save-event.bigtable-operation-timeout.disabled": disabled}),
        mock.patch.object(EventManager, "save", side_effect=capture_timeout),
    ):
        save_event(data=data, start_time=time())

    assert captured_timeout == expected_timeout


@django_db_all
def test_save_event_bigtable_operation_timeout_is_on_by_default() -> None:
    assert options.get("store.save-event.bigtable-operation-timeout.disabled") is False


@django_db_all
@with_feature("projects:first-event-severity-calculation")
@with_feature("organizations:seer-based-priority")
@override_settings(SEER_API_SHARED_SECRET="viewer-context-test-secret")
@mock.patch(
    "sentry.event_manager.severity_connection_pool.urlopen",
    return_value=HTTPResponse(body=orjson.dumps({"severity": 0.1231}), status=200),
)
def test_save_event_passes_system_viewer_context_to_seer(
    mock_urlopen: MagicMock, default_project: Project
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "event_id": EVENT_ID,
        "timestamp": time(),
        "level": "error",
        "exception": {
            "values": [
                {
                    "type": "NopeError",
                    "value": "Nopey McNopeface",
                    "mechanism": {"type": "generic", "handled": True},
                }
            ]
        },
    }

    manager = EventManager(data)
    manager.normalize()
    normalized_data = manager.get_data()
    normalized_data["project"] = default_project.id

    save_event(data=normalized_data, start_time=time())

    viewer_context = decode_viewer_context(
        mock_urlopen.call_args.kwargs["headers"]["X-Viewer-Context"],
        key="viewer-context-test-secret",
    )
    assert isinstance(viewer_context, ViewerContext)
    assert viewer_context.organization_id == default_project.organization_id
    assert viewer_context.project_id == default_project.id
    assert viewer_context.actor.actor_id is None
    assert viewer_context.actor.type == ActorType.SYSTEM


@django_db_all
def test_save_event_deletes_processing_store_at_end(
    default_project: Project, mock_event_processing_store: MagicMock
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
    }
    cache_key = "e:test"
    mock_event_processing_store.get.return_value = data
    calls = []

    with (
        mock.patch.object(EventManager, "save", side_effect=lambda **kwargs: calls.append("save")),
        mock.patch(
            "sentry.tasks.store.reprocessing2.mark_event_reprocessed",
            side_effect=lambda data: calls.append("reprocessing_cleanup"),
        ),
        mock.patch(
            "sentry.tasks.store.track_event_since_received",
            side_effect=lambda **kwargs: calls.append(kwargs["step"]),
        ),
    ):
        mock_event_processing_store.delete_by_key.side_effect = lambda key: calls.append("delete")
        save_event(cache_key=cache_key, event_id=EVENT_ID, project_id=default_project.id)

    assert calls == [
        "start_save_event",
        "save",
        "delete",
        "reprocessing_cleanup",
        "end_save_event",
    ]
    mock_event_processing_store.store.assert_not_called()
    mock_event_processing_store.delete_by_key.assert_called_once_with(cache_key)


@django_db_all
def test_inline_save_persists_then_cleans_up_backup_without_working_key(
    default_project: Project,
) -> None:
    data = {"project": default_project.id, "event_id": EVENT_ID, "platform": "python"}
    key = event_processing_store.store(dict(data), unprocessed=True)
    working_key = cache_key_for_event(data)
    assert key == working_key + ":u"
    assert event_processing_store.get(working_key) is None

    def check_backup(**kwargs: Any) -> None:
        assert kwargs["cache_key"] is None
        backup = event_processing_store.get(working_key, unprocessed=True)
        assert backup is not None
        assert backup["event_id"] == EVENT_ID

    with mock.patch.object(EventManager, "save", side_effect=check_backup):
        save_event(data=data, project_id=default_project.id)

    assert event_processing_store.get(working_key, unprocessed=True) is None


@django_db_all
@pytest.mark.parametrize("cache_key", (None, "e:test"))
def test_save_event_deletes_processing_store_on_failure(
    default_project: Project, mock_event_processing_store: MagicMock, cache_key: str
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
    }

    mock_event_processing_store.get.return_value = data

    with (
        mock.patch.object(EventManager, "save", side_effect=RuntimeError("save failed")),
        pytest.raises(RuntimeError, match="save failed"),
    ):
        save_event(
            cache_key=cache_key,
            data=data if cache_key is None else None,
            event_id=EVENT_ID,
            project_id=default_project.id,
        )

    mock_event_processing_store.delete_by_key.assert_called_once_with(
        cache_key or cache_key_for_event(data)
    )


def _store_error_event(project: Project) -> str:
    manager = EventManager(
        {"event_id": EVENT_ID, "platform": "python", "logentry": {"formatted": "test"}}
    )
    manager.normalize()
    data = dict(manager.get_data())
    data["project"] = project.id
    event_processing_store.store(data, unprocessed=True)
    return event_processing_store.store(data)


def _time_out_write(*args: Any, **kwargs: Any) -> None:
    raise BigtableTransientError("Timed out mutating row")


def _task_state(retries_remaining: bool, taskname: str = RETRY_TASK_NAME) -> CurrentTaskState:
    return CurrentTaskState(
        id="test",
        namespace="ingest.errors",
        taskname=taskname,
        attempt=0,
        processing_deadline_duration=65,
        retries_remaining=retries_remaining,
    )


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_save_event_retries_transient_nodestore_failure(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            save_event(cache_key=cache_key, start_time=time())

        mock_insert.assert_not_called()
        assert event_processing_store.get(cache_key, unprocessed=True) is not None

        burst()

    group = Group.objects.get(project=default_project)
    mock_insert.assert_called_once()
    assert mock_insert.call_args.kwargs["is_new"] is True
    assert mock_insert.call_args.kwargs["group_states"][0]["id"] == group.id

    node_id = Event.generate_node_id(default_project.id, EVENT_ID)
    assert nodestore.backend.get(node_id)["event_id"] == EVENT_ID
    assert nodestore.backend.get(node_id, subkey="unprocessed") is not None
    assert event_processing_store.get(cache_key) is None
    assert event_processing_store.get(cache_key, unprocessed=True) is None


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_error_event_follows_merged_group(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            save_event(cache_key=cache_key, start_time=time())

        # The event's group is merged away before the retry runs, as `merge_groups` does it.
        group = Group.objects.get(project=default_project)
        destination = Factories.create_group(project=default_project)
        GroupRedirect.create_for_group(group, destination)
        group.delete()

        burst()

    mock_insert.assert_called_once()
    assert mock_insert.call_args.kwargs["group_states"][0]["id"] == destination.id
    node_id = Event.generate_node_id(default_project.id, EVENT_ID)
    assert nodestore.backend.get(node_id)["event_id"] == EVENT_ID


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_error_event_drops_event_of_deleted_group(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            save_event(cache_key=cache_key, start_time=time())

        Group.objects.get(project=default_project).delete()

        # The retry finishes without raising.
        burst()

    mock_insert.assert_not_called()
    assert not nodestore.backend.get(Event.generate_node_id(default_project.id, EVENT_ID))
    assert event_processing_store.get(cache_key) is None
    assert event_processing_store.get(cache_key, unprocessed=True) is None


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 1.0})
@mock.patch("sentry.tasks.store.metrics.incr")
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_error_event_drops_queued_event_when_killswitched(
    mock_insert: MagicMock, mock_incr: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            save_event(cache_key=cache_key, start_time=time())

        # The killswitch is set after the retry was queued.
        with override_options({"store.save-event-error.persist-retry.disabled": True}):
            burst()

    mock_insert.assert_not_called()
    mock_incr.assert_any_call(
        "events.save_event.persist_retry.result",
        tags={"result": "killswitched", "attempt": 1, "event_type": "default"},
    )
    assert not nodestore.backend.get(Event.generate_node_id(default_project.id, EVENT_ID))
    assert event_processing_store.get(cache_key) is None
    assert event_processing_store.get(cache_key, unprocessed=True) is None


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_error_event_retries_until_attempts_run_out(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)
    write_timeouts = []

    def time_out(*args: Any, **kwargs: Any) -> None:
        write_timeouts.append(_bigtable_operation_timeout.get())
        _time_out_write()

    with (
        mock.patch.object(NodeData, "save", side_effect=time_out),
        BurstTaskRunner() as burst,
    ):
        save_event(cache_key=cache_key, start_time=time())
        [queued_kwargs] = [
            kwargs for task, _, kwargs in burst.queue if task.name == RETRY_TASK_NAME
        ]

        # Attempts remain: taskbroker runs the task again later, with the same arguments.
        with (
            mock.patch(
                "sentry.tasks.store.current_task", return_value=_task_state(retries_remaining=True)
            ),
            pytest.raises(BigtableTransientError),
        ):
            retry_persist_error_event(**queued_kwargs)
        assert event_processing_store.get(cache_key, unprocessed=True) is not None

        # The last attempt cleans up.
        with (
            mock.patch(
                "sentry.tasks.store.current_task", return_value=_task_state(retries_remaining=False)
            ),
            pytest.raises(BigtableTransientError),
        ):
            retry_persist_error_event(**queued_kwargs)

    assert write_timeouts == [
        SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS,
        PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS,
        PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS,
    ]
    mock_insert.assert_not_called()
    assert event_processing_store.get(cache_key) is None
    assert event_processing_store.get(cache_key, unprocessed=True) is None


@django_db_all
@override_options({"store.save-event-error.persist-retry.rollout": 0.0})
@mock.patch("sentry.tasks.store.metrics.incr")
def test_save_event_raises_nodestore_failure_outside_retry_rollout(
    mock_incr: MagicMock, default_project: Project
) -> None:
    cache_key = _store_error_event(default_project)

    with (
        mock.patch.object(NodeData, "save", side_effect=_time_out_write),
        BurstTaskRunner() as burst,
        pytest.raises(BigtableTransientError),
    ):
        save_event(cache_key=cache_key, start_time=time())

    assert not any(task.name == RETRY_TASK_NAME for task, _, _ in burst.queue)
    mock_incr.assert_any_call("events.save_event.persist_retry.skipped", tags={"reason": "rollout"})
    assert event_processing_store.get(cache_key) is None
    assert event_processing_store.get(cache_key, unprocessed=True) is None


def _store_transaction(project: Project) -> str:
    manager = EventManager(
        {
            "event_id": EVENT_ID,
            "type": "transaction",
            "transaction": "wait",
            "contexts": {
                "trace": {
                    "trace_id": "a0fa8803753e40fd8124b21eeb2986b5",
                    "span_id": "bf5be759039ede9a",
                    "op": "foobar",
                }
            },
            "spans": [],
            "timestamp": before_now(seconds=1).isoformat(),
            "start_timestamp": before_now(seconds=2).isoformat(),
        }
    )
    manager.normalize()
    data = dict(manager.get_data())
    data["project"] = project.id
    return transaction_processing_store.store(data)


def _save_transaction(cache_key: str, project: Project) -> None:
    save_event_transaction(
        cache_key=cache_key, start_time=time(), event_id=EVENT_ID, project_id=project.id
    )


@django_db_all
@override_options({"store.save-event-transaction.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_save_event_transaction_retries_transient_nodestore_failure(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_transaction(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            _save_transaction(cache_key, default_project)

        mock_insert.assert_not_called()
        assert transaction_processing_store.get(cache_key) is not None

        burst()

    mock_insert.assert_called_once()
    node_id = Event.generate_node_id(default_project.id, EVENT_ID)
    assert nodestore.backend.get(node_id)["event_id"] == EVENT_ID
    assert transaction_processing_store.get(cache_key) is None


@django_db_all
@override_options({"store.save-event-transaction.persist-retry.rollout": 1.0})
@mock.patch("sentry.tasks.store.metrics.incr")
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_transaction_event_drops_queued_transaction_when_killswitched(
    mock_insert: MagicMock, mock_incr: MagicMock, default_project: Project
) -> None:
    cache_key = _store_transaction(default_project)

    with BurstTaskRunner() as burst:
        with mock.patch.object(NodeData, "save", side_effect=_time_out_write):
            _save_transaction(cache_key, default_project)

        # The killswitch is set after the retry was queued.
        with override_options({"store.save-event-transaction.persist-retry.disabled": True}):
            burst()

    mock_insert.assert_not_called()
    mock_incr.assert_any_call(
        "events.save_event.persist_retry.result",
        tags={"result": "killswitched", "attempt": 1, "event_type": "transaction"},
    )
    assert not nodestore.backend.get(Event.generate_node_id(default_project.id, EVENT_ID))
    assert transaction_processing_store.get(cache_key) is None


@django_db_all
@override_options({"store.save-event-transaction.persist-retry.rollout": 1.0})
@mock.patch("sentry.event_manager.eventstream.backend.insert")
def test_retry_persist_transaction_event_retries_until_attempts_run_out(
    mock_insert: MagicMock, default_project: Project
) -> None:
    cache_key = _store_transaction(default_project)
    write_timeouts = []

    def time_out(*args: Any, **kwargs: Any) -> None:
        write_timeouts.append(_bigtable_operation_timeout.get())
        _time_out_write()

    with (
        mock.patch.object(NodeData, "save", side_effect=time_out),
        BurstTaskRunner() as burst,
    ):
        _save_transaction(cache_key, default_project)
        [queued_kwargs] = [
            kwargs for task, _, kwargs in burst.queue if task.name == TRANSACTION_RETRY_TASK_NAME
        ]

        # Attempts remain: taskbroker runs the task again later, with the same arguments.
        with (
            mock.patch(
                "sentry.tasks.store.current_task",
                return_value=_task_state(True, taskname=TRANSACTION_RETRY_TASK_NAME),
            ),
            pytest.raises(BigtableTransientError),
        ):
            retry_persist_transaction_event(**queued_kwargs)
        assert transaction_processing_store.get(cache_key) is not None

        # The last attempt cleans up.
        with (
            mock.patch(
                "sentry.tasks.store.current_task",
                return_value=_task_state(False, taskname=TRANSACTION_RETRY_TASK_NAME),
            ),
            pytest.raises(BigtableTransientError),
        ):
            retry_persist_transaction_event(**queued_kwargs)

    assert write_timeouts == [
        SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS,
        PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS,
        PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS,
    ]
    mock_insert.assert_not_called()
    assert transaction_processing_store.get(cache_key) is None


@django_db_all
@override_options({"store.save-event-transaction.persist-retry.rollout": 0.0})
@mock.patch("sentry.tasks.store.metrics.incr")
def test_save_event_transaction_raises_nodestore_failure_outside_retry_rollout(
    mock_incr: MagicMock, default_project: Project
) -> None:
    cache_key = _store_transaction(default_project)

    with (
        mock.patch.object(NodeData, "save", side_effect=_time_out_write),
        BurstTaskRunner() as burst,
        pytest.raises(BigtableTransientError),
    ):
        _save_transaction(cache_key, default_project)

    assert not any(task.name == TRANSACTION_RETRY_TASK_NAME for task, _, _ in burst.queue)
    mock_incr.assert_any_call("events.save_event.persist_retry.skipped", tags={"reason": "rollout"})
    assert transaction_processing_store.get(cache_key) is None


@django_db_all
@pytest.mark.parametrize("cache_key", (None, "", "e:working-event"))
def test_discard_event_cleans_up_attachments_with_optional_cache_key(
    default_project: Project, cache_key: str
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "event_id": EVENT_ID,
        "_attachments": [
            {
                "key": "e:attachment-event",
                "id": 0,
                "name": "attachment.txt",
                "stored_id": "stored-attachment",
            }
        ],
    }

    with (
        mock.patch.object(EventManager, "save", side_effect=HashDiscarded("discarded")),
        mock.patch("sentry.attachments.get_session") as get_session,
        mock.patch.object(event_processing_store, "delete_by_key") as delete,
    ):
        save_event_attachments(
            cache_key=cache_key,
            data=data,
            project_id=default_project.id,
            start_time=time(),
        )

    get_session.return_value.delete.assert_called_once_with("stored-attachment")
    delete.assert_called_once_with(cache_key or cache_key_for_event(data))
    assert "_attachments" not in data


@pytest.fixture(params=["org", "project"])
def options_model(
    request: pytest.FixtureRequest, default_organization: Organization, default_project: Project
) -> Any:
    if request.param == "org":
        return default_organization
    elif request.param == "project":
        return default_project
    else:
        raise AssertionError(request.param)


@django_db_all
@pytest.mark.parametrize("setting_method", ["datascrubbers", "piiconfig"])
def test_scrubbing_after_processing(
    default_project: Project,
    default_organization: Organization,
    mock_save_event: MagicMock,
    mock_get_preprocessors: MagicMock,
    mock_event_processing_store: MagicMock,
    setting_method: str,
    options_model: Any,
) -> None:
    def more_extra(data: dict[str, Any]) -> Any:
        data["extra"]["ooo2"] = "event preprocessor"
        return data

    mock_get_preprocessors.return_value = [more_extra]

    if setting_method == "datascrubbers":
        options_model.update_option("sentry:sensitive_fields", ["o"])
        options_model.update_option("sentry:scrub_data", True)
    elif setting_method == "piiconfig":
        options_model.update_option(
            "sentry:relay_pii_config", '{"applications": {"extra.ooo": ["@anything:replace"]}}'
        )
    else:
        raise AssertionError(setting_method)

    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"ooo": "remove me"},
    }

    mock_event_processing_store.get.return_value = data
    mock_event_processing_store.store.return_value = "e:1"

    # We pass data_has_changed=True to pretend that we've added "extra" attribute
    # to "data" shortly before (e.g. during symbolication).
    process_event(cache_key="e:1", start_time=1, data_has_changed=True)

    ((_, (event,), _),) = mock_event_processing_store.store.mock_calls
    assert event["extra"] == {"ooo": "[Filtered]", "ooo2": "event preprocessor"}

    mock_save_event.delay.assert_called_once_with(
        cache_key="e:1",
        data=None,
        start_time=1,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )


@django_db_all
def test_killswitch() -> None:
    assert not is_process_disabled(1, "asdasdasd", "null")
    options.set("store.load-shed-process-event-projects-gradual", {1: 0.0})
    assert not is_process_disabled(1, "asdasdasd", "null")
    options.set("store.load-shed-process-event-projects-gradual", {1: 1.0})
    assert is_process_disabled(1, "asdasdasd", "null")
    options.set("store.load-shed-process-event-projects-gradual", {})


@django_db_all
def test_transactions_store(
    default_project: Project, mock_transaction_processing_store: MagicMock
) -> None:
    data = {
        "project": default_project.id,
        "platform": "transaction",
        "event_id": EVENT_ID,
        "type": "transaction",
        "transaction": "minimal_transaction",
        "timestamp": time(),
        "start_timestamp": time() - 1,
    }

    mock_transaction_processing_store.store.return_value = "e:1"
    mock_transaction_processing_store.get.return_value = data
    with mock.patch("sentry.event_manager.EventManager.save", return_value=None):
        save_event_transaction(
            cache_key="e:1",
            data=None,
            start_time=1,
            event_id=EVENT_ID,
            project_id=default_project.id,
        )

    mock_transaction_processing_store.get.assert_called_once_with("e:1")


@django_db_all
@pytest.mark.parametrize(
    ("cache_key", "expected_stages"),
    (
        (
            None,
            [TransactionStageStatus.SAVE_TXN_STARTED, TransactionStageStatus.SAVE_TXN_FINISHED],
        ),
        (
            "e:1",
            [
                TransactionStageStatus.SAVE_TXN_STARTED,
                TransactionStageStatus.REDIS_DELETED,
                TransactionStageStatus.SAVE_TXN_FINISHED,
            ],
        ),
    ),
)
def test_inline_transaction_tracks_redis_deletion_only_with_cache_key(
    default_project: Project,
    mock_transaction_processing_store: MagicMock,
    cache_key: str,
    expected_stages: list[str],
) -> None:
    data = {"project": default_project.id, "event_id": EVENT_ID, "type": "transaction"}

    with (
        mock.patch.object(EventManager, "save"),
        mock.patch("sentry.tasks.store.track_sampled_event") as track,
    ):
        save_event_transaction(
            cache_key=cache_key,
            data=data,
            event_id=EVENT_ID,
            project_id=default_project.id,
        )

    assert track.call_args_list == [
        mock.call(EVENT_ID, ConsumerType.Transactions, stage) for stage in expected_stages
    ]
    mock_transaction_processing_store.get.assert_not_called()
    mock_transaction_processing_store.delete_by_key.assert_called_once_with(
        cache_key or cache_key_for_event(data)
    )


@django_db_all
def test_store_consumer_type(
    default_project: Project,
    mock_save_event: MagicMock,
    mock_save_event_transaction: MagicMock,
    mock_event_processing_store: MagicMock,
    mock_transaction_processing_store: MagicMock,
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
        "timestamp": time(),
    }

    mock_event_processing_store.get.return_value = data
    mock_event_processing_store.store.return_value = "e:2"

    process_event(cache_key="e:2", start_time=1)

    mock_event_processing_store.get.assert_called_once_with("e:2")

    mock_save_event.delay.assert_called_once_with(
        cache_key="e:2",
        data=None,
        start_time=1,
        event_id=EVENT_ID,
        project_id=default_project.id,
        unprocessed=None,
    )

    transaction_data = {
        "project": default_project.id,
        "platform": "transaction",
        "event_id": EVENT_ID,
        "extra": {"foo": "bar"},
        "timestamp": time(),
        "start_timestamp": time() - 1,
    }

    mock_transaction_processing_store.get.return_value = transaction_data
    mock_transaction_processing_store.store.return_value = "tx:3"

    with mock.patch("sentry.event_manager.EventManager.save", return_value=None):
        save_event_transaction(
            cache_key="tx:3",
            data=None,
            start_time=1,
            event_id=EVENT_ID,
            project_id=default_project.id,
        )

    mock_transaction_processing_store.get.assert_called_once_with("tx:3")
    mock_transaction_processing_store.delete_by_key.assert_called_once_with("tx:3")
    mock_transaction_processing_store.store.assert_not_called()


@django_db_all
def test_should_process_new_path_js(default_project: Project) -> None:
    data = {
        "project": default_project.id,
        "platform": "javascript",
        "event_id": EVENT_ID,
    }
    assert should_process(data) is True


@django_db_all
def test_should_process_new_path_java_proguard(default_project: Project) -> None:
    data = {
        "project": default_project.id,
        "platform": "java",
        "event_id": EVENT_ID,
        "debug_meta": {"images": [{"type": "proguard", "uuid": "1234-abcd"}]},
    }
    assert should_process(data) is True


@django_db_all
def test_should_process_new_path_no_preprocessor(default_project: Project) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "event_id": EVENT_ID,
    }
    assert should_process(data) is False


@django_db_all
def test_process_event_new_path_js(
    default_project: Project, mock_event_processing_store: MagicMock, mock_save_event: MagicMock
) -> None:
    data = {
        "project": default_project.id,
        "platform": "javascript",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
    }

    mock_event_processing_store.get.return_value = data
    mock_event_processing_store.store.return_value = "e:1"

    process_event(cache_key="e:1", start_time=1)

    mock_save_event.delay.assert_called_once()


@django_db_all
def test_preprocess_routes_to_save_new_path_python(
    default_project: Project,
    mock_process_event: MagicMock,
    mock_save_event: MagicMock,
    mock_symbolicate_event: MagicMock,
) -> None:
    data = {
        "project": default_project.id,
        "platform": "python",
        "logentry": {"formatted": "test"},
        "event_id": EVENT_ID,
    }

    preprocess_event(cache_key="", data=data)

    assert mock_process_event.delay.call_count == 0
    assert mock_save_event.delay.call_count == 1
