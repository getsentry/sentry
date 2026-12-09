from __future__ import annotations

import contextlib
import logging
import random
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from time import time
from typing import TYPE_CHECKING, Any, cast

import meteorjson as orjson
from sentry_relay.processing import StoreNormalizer
from sentry_sdk import traces
from taskbroker_client.constants import CompressionType
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task

from sentry import features, options, reprocessing2
from sentry.attachments import delete_cached_and_ratelimited_attachments, get_attachments_for_event
from sentry.constants import DEFAULT_STORE_NORMALIZER_ARGS
from sentry.event_preprocessors import get_event_preprocessors
from sentry.feedback.usecases.ingest.save_event_feedback import (
    save_event_feedback as save_event_feedback_impl,
)
from sentry.ingest.event_payload import (
    get_event_payload_transport,
    load_event_payload,
    prepare_submit,
)
from sentry.ingest.types import ConsumerType
from sentry.killswitches import killswitch_matches_context
from sentry.lang.native.symbolicator import SymbolicatorTaskKind
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.options.rollout import in_rollout_group
from sentry.relay.datascrubbing import scrub_data
from sentry.services.eventstore import processing
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.symbolication import get_symbolication_functions
from sentry.taskworker.namespaces import (
    ingest_attachments_tasks,
    ingest_errors_tasks,
    ingest_transactions_tasks,
    issues_tasks,
)
from sentry.utils import metrics
from sentry.utils.cache import cache_key_for_event
from sentry.utils.event import track_event_since_received
from sentry.utils.event_tracker import TransactionStageStatus, track_sampled_event
from sentry.utils.kvstore.bigtable import BigtableTransientError, cap_bigtable_operation_timeout
from sentry.utils.safe import safe_execute
from sentry.utils.sdk import set_current_event_project
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

if TYPE_CHECKING:
    from sentry.event_manager import PersistRetryState, TransactionPersistRetryState

error_logger = logging.getLogger("sentry.errors.events")
info_logger = logging.getLogger("sentry.store")

# Nodestore operations during save stop retrying after 25s. An in-flight
# attempt may overrun that by up to ~5s, keeping one operation within ~30s,
# well within the 65s processing deadline of the save tasks.
SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS = 25.0

# `retry_persist_error_event` and `retry_persist_transaction_event` run up to 3 times,
# 5 minutes apart, starting 5 minutes after the failed save: about 5, 10 and 15 minutes
# in. Bigtable write outages have lasted more than 10 minutes.
PERSIST_RETRY_ATTEMPTS = 3
PERSIST_RETRY_DELAY_SECONDS = 5 * 60

# Shorter than `SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS` on purpose: each retry attempt
# gets about one 5s nodestore attempt. A retry that runs while Bigtable is still down
# then gives up quickly and frees its worker, which it shares with fresh events, and
# waits for the next retry.
PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS = 5.0


class RetryProcessing(Exception):
    pass


def should_process(data: Mapping[str, Any]) -> bool:
    """Quick check if processing is needed at all."""
    if data.get("type") == "transaction":
        return False

    if get_event_preprocessors(data):
        return True

    return False


def submit_process(
    from_reprocessing: bool,
    cache_key: str | None,
    event_id: str | None,
    start_time: float | None,
    data_has_changed: bool = False,
    from_symbolicate: bool = False,
    has_attachments: bool = False,
    data: MutableMapping[str, Any] | None = None,
    unprocessed: MutableMapping[str, Any] | None = None,
) -> None:
    data, cache_key = prepare_submit(data, cache_key, event_id)
    if from_reprocessing:
        task = process_event_from_reprocessing
    else:
        task = process_event
    task.delay(
        cache_key=cache_key,
        start_time=start_time,
        event_id=event_id,
        data_has_changed=data_has_changed,
        from_symbolicate=from_symbolicate,
        has_attachments=has_attachments,
        data=data,
        unprocessed=unprocessed,
    )


@dataclass(frozen=True)
class SaveEventTaskKind:
    has_attachments: bool = False
    from_reprocessing: bool = False


def submit_save_event(
    task_kind: SaveEventTaskKind,
    project_id: int,
    cache_key: str | None,
    event_id: str | None,
    start_time: float | None,
    data: MutableMapping[str, Any] | None,
    inline: bool = False,
    unprocessed: MutableMapping[str, Any] | None = None,
) -> None:
    data, cache_key = prepare_submit(data, cache_key, event_id)

    # XXX: honor from_reprocessing
    if task_kind.has_attachments:
        task = save_event_attachments
    else:
        task = save_event

    task_kwargs = {
        "cache_key": cache_key,
        "data": data,
        "start_time": start_time,
        "event_id": event_id,
        "project_id": project_id,
        "unprocessed": unprocessed,
    }

    if inline:
        task(**task_kwargs)  # type: ignore[arg-type]
    else:
        task.delay(**task_kwargs)  # type: ignore[arg-type]


def _do_preprocess_event(
    cache_key: str | None,
    data: MutableMapping[str, Any] | None,
    start_time: float | None,
    event_id: str | None,
    from_reprocessing: bool,
    project: Project | None,
    has_attachments: bool = False,
    inline_save_event: bool = False,
) -> None:
    # Imported here, not at module top, to avoid circular imports back into
    # sentry.tasks (e.g. sentry.tasks.gpu_crash imports this module).
    from sentry.lang.native.utils import is_gpu_crash_event
    from sentry.stacktraces.processing import find_stacktraces_in_data
    from sentry.tasks.gpu_crash import symbolicate_gpu_crash_event
    from sentry.tasks.symbolication import (
        submit_symbolicate,
    )

    data = load_event_payload(data, cache_key, processing.event_processing_store)

    if data is None:
        metrics.incr("events.failed", tags={"reason": "cache", "stage": "pre"}, skip_internal=False)
        error_logger.error("preprocess.failed.empty", extra={"cache_key": cache_key})
        return

    track_event_since_received(
        step="start_preprocess_event",
        event_data=data,
    )

    original_data = data
    event_id = data["event_id"]
    project_id = data["project"]
    set_current_event_project(project_id)

    if project is None:
        project = Project.objects.get_from_cache(id=project_id)
    else:
        assert project.id == project_id, (project.id, project_id)

    project.set_cached_field_value(
        "organization", Organization.objects.get_from_cache(id=project.organization_id)
    )

    # A GPU crash dump is its own native event (Relay split it off the minidump
    # upload) carrying only the `.nv-gpudmp` — no CPU crash report. Route it to
    # teapot in a dedicated isolated task before symbolication/save, so a slow
    # teapot can never back up CPU symbolication. Checked before the stacktrace
    # lookup below — that work is pointless for an event bound for teapot. Only on
    # first ingest (`has_attachments`): teapot enriches once, and we deliberately
    # don't back up the unprocessed payload, so a reprocess keeps the enriched
    # event as-is instead of re-running teapot (the `.nv-gpudmp` isn't reloaded)
    # and dropping the enrichment. The feature flag is checked here (project
    # already loaded), not in the task; the load-shed killswitch drops the routing
    # (event still saves via the normal path) if the pool is overwhelmed. Order
    # matters: this runs on every event, so the cheap `has_attachments` bool, the
    # feature flag, and the killswitch gate first and short-circuit before
    # `is_gpu_crash_event`, which scans the attachment list — that scan only runs
    # for the handful of feature-enabled orgs, not the full ingest firehose.
    if (
        has_attachments
        and features.has("organizations:gpu-crash-symbolication", project.organization)
        and not killswitch_matches_context(
            "store.load-shed-gpu-crash-projects",
            {
                "project_id": project_id,
                "event_id": event_id,
                "platform": data.get("platform") or "null",
            },
        )
        and is_gpu_crash_event(data)
    ):
        task_data, cache_key = prepare_submit(data, cache_key, event_id=event_id)
        symbolicate_gpu_crash_event.delay(
            cache_key=cache_key,
            event_id=event_id,
            start_time=start_time,
            has_attachments=has_attachments,
            from_reprocessing=from_reprocessing,
            data=task_data,
        )
        return

    # Get the list of platforms for which we want to use Symbolicator.
    # Possible values are `js`, `jvm`, and `native`.
    # The event will be submitted to Symbolicator for all returned platforms,
    # one after the other, so we handle mixed stacktraces.
    stacktraces = find_stacktraces_in_data(data)
    symbolicate_functions = get_symbolication_functions(data, stacktraces, project)
    metrics.incr(
        "events.to-symbolicate",
        tags={f.value: True for f in symbolicate_functions},
        skip_internal=False,
    )

    should_symbolicate = len(symbolicate_functions) > 0
    if should_symbolicate:
        symbolication_function = symbolicate_functions.pop(0)
        symbolication_function_name = getattr(symbolication_function.function(), "__name__", "none")

        if not killswitch_matches_context(
            "store.load-shed-symbolicate-event-projects",
            {
                "project_id": project_id,
                "event_id": event_id,
                "platform": data.get("platform") or "null",
                "symbolication_function": symbolication_function_name,
            },
        ):
            # Base the backup on the cache key fixed at ingest, not on current options, so
            # `save_event` can rely on events without a cache key having no Redis backup.
            transport = get_event_payload_transport(event_id)
            if cache_key and transport.cache:
                reprocessing2.backup_unprocessed_event(data=original_data)

            submit_symbolicate(
                SymbolicatorTaskKind(
                    function=symbolication_function,
                    is_reprocessing=from_reprocessing,
                ),
                cache_key=cache_key,
                event_id=event_id,
                start_time=start_time,
                has_attachments=has_attachments,
                symbolicate_functions=symbolicate_functions,
                data=data,
                unprocessed_pending=transport.inline or not cache_key,
            )
            return
        # else: go directly to process, do not go through the symbolicate queue, do not collect 200

    # NOTE: Events considered for symbolication always go through `do_process_event`
    if should_symbolicate or should_process(data):
        submit_process(
            from_reprocessing=from_reprocessing,
            cache_key=cache_key,
            event_id=event_id,
            start_time=start_time,
            data_has_changed=False,
            has_attachments=has_attachments,
            data=data,
        )
        return

    submit_save_event(
        SaveEventTaskKind(
            has_attachments=has_attachments,
            from_reprocessing=from_reprocessing,
        ),
        project_id=project_id,
        cache_key=cache_key,
        event_id=event_id,
        start_time=start_time,
        data=original_data,
        inline=inline_save_event,
    )


def preprocess_event(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    project: Project | None = None,
    has_attachments: bool = False,
    inline_save_event: bool = False,
    **kwargs: Any,
) -> None:
    return _do_preprocess_event(
        cache_key=cache_key,
        data=data,
        start_time=start_time,
        event_id=event_id,
        from_reprocessing=False,
        project=project,
        has_attachments=has_attachments,
        inline_save_event=inline_save_event,
    )


def preprocess_event_from_reprocessing(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    project: Project | None = None,
    **kwargs: Any,
) -> None:
    return _do_preprocess_event(
        cache_key=cache_key,
        data=data,
        start_time=start_time,
        event_id=event_id,
        from_reprocessing=True,
        project=project,
    )


def is_process_disabled(project_id: int, event_id: str, platform: str) -> bool:
    if killswitch_matches_context(
        "store.load-shed-process-event-projects",
        {
            "project_id": project_id,
            "event_id": event_id,
            "platform": platform,
        },
    ):
        return True

    process_project_rollout = options.get("store.load-shed-process-event-projects-gradual")
    rollout_rate = process_project_rollout.get(project_id)
    if not rollout_rate:
        return False

    return random.random() < rollout_rate


@traces.trace
def normalize_event(data: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    normalizer = StoreNormalizer(
        remove_other=False,
        is_renormalize=True,
        json_dumps=orjson.dumps,
        **DEFAULT_STORE_NORMALIZER_ARGS,
    )
    return normalizer.normalize_event(dict(data), json_loads=orjson.loads)


def do_process_event(
    cache_key: str | None,
    start_time: float | None,
    event_id: str | None,
    from_reprocessing: bool,
    data: MutableMapping[str, Any] | None = None,
    data_has_changed: bool = False,
    from_symbolicate: bool = False,
    has_attachments: bool = False,
    unprocessed: MutableMapping[str, Any] | None = None,
) -> None:
    data = load_event_payload(data, cache_key, processing.event_processing_store)

    if data is None:
        metrics.incr(
            "events.failed", tags={"reason": "cache", "stage": "process"}, skip_internal=False
        )
        error_logger.error("process.failed.empty", extra={"cache_key": cache_key})
        return

    track_event_since_received(
        step="start_process_event",
        event_data=data,
    )

    project_id = data["project"]
    set_current_event_project(project_id)

    data_event_id = data["event_id"]

    def _continue_to_save_event() -> None:
        task_kind = SaveEventTaskKind(
            from_reprocessing=from_reprocessing,
            has_attachments=has_attachments,
        )
        submit_save_event(
            task_kind,
            project_id=project_id,
            cache_key=cache_key,
            event_id=data_event_id,
            start_time=start_time,
            data=data,
            unprocessed=unprocessed,
        )

    if is_process_disabled(project_id, data_event_id, data.get("platform") or "null"):
        return _continue_to_save_event()

    # NOTE: This span ranges in the 1-2ms range.
    with traces.start_span(
        name="tasks.store.process_event.get_project_from_cache",
        attributes={"sentry.op": "tasks.store.process_event.get_project_from_cache"},
    ):
        project = Project.objects.get_from_cache(id=project_id)

    project.set_cached_field_value(
        "organization", Organization.objects.get_from_cache(id=project.organization_id)
    )

    has_changed = data_has_changed

    attachments = data.get("_attachments", None)

    # Second round of datascrubbing after symbolication. The first round
    # happened as part of ingest.
    #
    # Symbolication can add sensitive data such as usernames in filepaths.
    #
    # This should run before event preprocessors and re-normalization because
    # it is hard to find sensitive data in partially trimmed strings.
    if has_changed:
        new_data = safe_execute(scrub_data, project=project, event=data)

        # XXX(markus): When datascrubbing is finally "totally stable", we might want
        # to drop the event if it crashes to avoid saving PII
        if new_data is not None:
            data = new_data

    # Default event processors.
    preprocessors = get_event_preprocessors(data)

    with traces.start_span(
        name="task.store.process_event.preprocessors",
        attributes={
            "sentry.op": "task.store.process_event.preprocessors",
            "from_symbolicate": from_symbolicate,
        },
    ):
        for processor in preprocessors:
            try:
                result = processor(data)
            except Exception:
                error_logger.exception("tasks.store.preprocessors.error")
                data.setdefault("_metrics", {})["flag.processing.error"] = True
                has_changed = True
            else:
                if result:
                    data = result
                    has_changed = True

    assert data["project"] == project_id, "Project cannot be mutated by plugins"

    # We cannot persist canonical types in the cache, so we need to
    # downgrade this.
    if not isinstance(data, dict):
        data = dict(data.items())

    if has_changed:
        # Run some of normalization again such that we don't:
        # - persist e.g. incredibly large stacktraces from minidumps
        # - store event timestamps that are older than our retention window
        #   (also happening with minidumps)
        data = normalize_event(data)
        if attachments:
            data["_attachments"] = attachments

    return _continue_to_save_event()


@instrumented_task(
    name="sentry.tasks.store.process_event",
    namespace=ingest_errors_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
)
def process_event(
    cache_key: str | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    data_has_changed: bool = False,
    from_symbolicate: bool = False,
    has_attachments: bool = False,
    data: MutableMapping[str, Any] | None = None,
    unprocessed: MutableMapping[str, Any] | None = None,
    **kwargs: Any,
) -> None:
    """
    Handles event processing (for those events that need it)

    This excludes symbolication via symbolicator service (see symbolicate_event).

    :param string cache_key: the cache key for the event data
    :param int start_time: the timestamp when the event was ingested
    :param string event_id: the event identifier
    :param boolean data_has_changed: set to True if the event data was changed in previous tasks
    """
    return do_process_event(
        cache_key=cache_key,
        start_time=start_time,
        event_id=event_id,
        from_reprocessing=False,
        data_has_changed=data_has_changed,
        from_symbolicate=from_symbolicate,
        has_attachments=has_attachments,
        data=data,
        unprocessed=unprocessed,
    )


@instrumented_task(
    name="sentry.tasks.store.process_event_from_reprocessing",
    namespace=issues_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
)
def process_event_from_reprocessing(
    cache_key: str | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    data_has_changed: bool = False,
    from_symbolicate: bool = False,
    has_attachments: bool = False,
    data: MutableMapping[str, Any] | None = None,
    unprocessed: MutableMapping[str, Any] | None = None,
    **kwargs: Any,
) -> None:
    return do_process_event(
        cache_key=cache_key,
        start_time=start_time,
        event_id=event_id,
        from_reprocessing=True,
        data_has_changed=data_has_changed,
        from_symbolicate=from_symbolicate,
        has_attachments=has_attachments,
        data=data,
        unprocessed=unprocessed,
    )


def _save_event_nodestore_timeout(
    timeout_seconds: float,
) -> contextlib.AbstractContextManager[object]:
    """
    Applies the existing nodestore time limit (`cap_bigtable_operation_timeout`) unless
    its kill switch option is set. Bounds nodestore calls so a stuck write is retried,
    or fails, before the task's processing deadline is exceeded.
    """
    if options.get("store.save-event.bigtable-operation-timeout.disabled"):
        return contextlib.nullcontext()
    return cap_bigtable_operation_timeout(timeout_seconds)


def _processing_store_key(cache_key: str | None, project_id: int, event_id: str) -> str:
    # Events sent inline have no cache key, but may still have an unprocessed
    # backup stored under their event's key.
    return cache_key or cache_key_for_event({"project": project_id, "event_id": event_id})


def _do_save_event(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    project_id: int | None = None,
    has_attachments: bool = False,
    consumer_type: str | None = None,
    unprocessed: MutableMapping[str, Any] | None = None,
    **kwargs: Any,
) -> None:
    """
    Saves an event to the database.
    """

    set_current_event_project(cast("int", project_id))

    from sentry.event_manager import EventManager, PersistFailure, resolve_project
    from sentry.exceptions import HashDiscarded

    if consumer_type and consumer_type == ConsumerType.Transactions:
        processing_store = processing.transaction_processing_store
    else:
        processing_store = processing.event_processing_store

    data = load_event_payload(data, cache_key, processing_store)
    event_type = data and data.get("type") or "none"

    if data:
        data["save_event_start"] = time()

    track_event_since_received(
        step="start_save_event",
        event_data=data,
    )

    with metrics.global_tags(tags={"event_type": event_type}):
        # only when we come from reprocessing we get a project_id sent into
        # the task.
        if project_id is None:
            assert data is not None
            project_id = data.pop("project")
            set_current_event_project(project_id)

        # This covers two cases: where data is None because we did not manage
        # to fetch it from the default cache or the empty dictionary was
        # stored in the default cache.  The former happens if the event
        # expired while being on the queue, the second happens on reprocessing
        # if the raw event was deleted concurrently while we held on to
        # it.  This causes the node store to delete the data and we end up
        # fetching an empty dict.  We could in theory not invoke `save_event`
        # in those cases but it's important that we always clean up the
        # reprocessing reports correctly or they will screw up the UI.  So
        # to future proof this correctly we just handle this case here.
        if not data:
            metrics.incr(
                "events.failed", tags={"reason": "cache", "stage": "post"}, skip_internal=False
            )
            return

        cleanup_event_id = data["event_id"]

        all_attachments = []
        attachments = []
        project = None
        persist_failure = PersistFailure()
        persist_retry_scheduled = False
        try:
            if has_attachments:
                # Attachment cache keys are carried in _attachments, independently
                # of whether the event payload itself is in the processing store.
                all_attachments = list(get_attachments_for_event(data))
                # we won’t be needing the transient attachments after this anymore
                data.pop("_attachments", None)
                attachments = [a for a in all_attachments if not a.rate_limited]
            project = resolve_project(project_id)

            with viewer_context_scope(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM),
                    organization_id=project.organization_id,
                    project_id=project.id,
                )
            ):
                if killswitch_matches_context(
                    "store.load-shed-save-event-projects",
                    {
                        "project_id": project_id,
                        "event_type": event_type,
                        "platform": data.get("platform") or "none",
                    },
                ):
                    raise HashDiscarded("Load shedding save_event")

                with _save_event_nodestore_timeout(SAVE_EVENT_NODESTORE_TIMEOUT_SECONDS):
                    try:
                        # event.project.organization is populated after this statement.
                        EventManager(data).save(
                            project=project,
                            assume_normalized=True,
                            start_time=start_time,
                            cache_key=cache_key,
                            attachments=attachments,
                            unprocessed=unprocessed,
                            persist_failure=persist_failure,
                        )
                    except BigtableTransientError:
                        # Only a failed nodestore write fills in `persist_failure`.
                        if persist_failure.state is not None:
                            rollout_option = "store.save-event-error.persist-retry.rollout"
                        elif persist_failure.transaction_state is not None:
                            rollout_option = "store.save-event-transaction.persist-retry.rollout"
                        else:
                            raise
                        # The retry doesn't carry attachments. Events outside the rollout
                        # would be retried once it reaches 100%.
                        if all_attachments or not in_rollout_group(
                            rollout_option, cleanup_event_id
                        ):
                            metrics.incr(
                                "events.save_event.persist_retry.skipped",
                                tags={"reason": "attachments" if all_attachments else "rollout"},
                            )
                            raise
                        if persist_failure.state is not None:
                            retry_persist_error_event.apply_async(
                                kwargs={"state": persist_failure.state},
                                countdown=PERSIST_RETRY_DELAY_SECONDS,
                            )
                        else:
                            retry_persist_transaction_event.apply_async(
                                kwargs={"state": persist_failure.transaction_state},
                                countdown=PERSIST_RETRY_DELAY_SECONDS,
                            )
                        metrics.incr("events.save_event.persist_retry.scheduled")
                        persist_retry_scheduled = True
        except HashDiscarded:
            # Mark all the attachments as `rate_limited`, so they are being properly cleaned up in the `finally` block:
            for attachment in all_attachments:
                attachment.rate_limited = True
        except Exception:
            metrics.incr("events.save_event.exception", tags={"event_type": event_type})
            raise

        finally:
            # The retry still needs the unprocessed backup, and cleans up once it's done.
            if not persist_retry_scheduled:
                # Keep the combined deletion until unprocessed payloads migrate.
                # Inline-only events incur an unnecessary working-payload delete,
                # but still need their :u backup cleaned up, including on save failure.
                processing_store.delete_by_key(
                    _processing_store_key(cache_key, project_id, cleanup_event_id)
                )

                if consumer_type == ConsumerType.Transactions and cache_key:
                    track_sampled_event(
                        cleanup_event_id,
                        ConsumerType.Transactions,
                        TransactionStageStatus.REDIS_DELETED,
                    )

                reprocessing2.mark_event_reprocessed(data)
            if all_attachments and project:
                delete_cached_and_ratelimited_attachments(project, all_attachments)

            track_event_since_received(
                step="end_save_event",
                event_data=data,
            )


@instrumented_task(
    name="sentry.tasks.store.save_event",
    namespace=ingest_errors_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
)
def save_event(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    project_id: int | None = None,
    **kwargs: Any,
) -> None:
    _do_save_event(
        cache_key,
        data,
        start_time,
        project_id,
        consumer_type=ConsumerType.Events,
        **kwargs,
    )


@instrumented_task(
    name="sentry.tasks.store.retry_persist_error_event",
    namespace=ingest_errors_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
    retry=Retry(
        times=PERSIST_RETRY_ATTEMPTS,
        delay=PERSIST_RETRY_DELAY_SECONDS,
        on=(BigtableTransientError,),
    ),
)
def retry_persist_error_event(state: PersistRetryState, **kwargs: Any) -> None:
    """
    Finishes saving an error event whose nodestore write failed with a transient
    Bigtable error in `save_event`, without grouping it again. If the write fails the
    same way and attempts remain, taskworker retries the task.
    """
    from sentry.event_manager import resolve_project, resume_persist_error_event

    project_id = state["project_id"]
    set_current_event_project(project_id)

    task = current_task()
    retrying = False
    result = "failure"
    try:
        if options.get("store.save-event-error.persist-retry.disabled"):
            result = "killswitched"
            return

        project = resolve_project(project_id)
        with (
            viewer_context_scope(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM),
                    organization_id=project.organization_id,
                    project_id=project.id,
                )
            ),
            _save_event_nodestore_timeout(PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS),
        ):
            resume_persist_error_event(project, state)
        result = "success"
    except BigtableTransientError:
        # Taskworker retries this error while attempts remain (see `Retry(on=...)`).
        # Then `finally` leaves cleanup to the last attempt.
        retrying = task is not None and task.retries_remaining
        raise
    except (Organization.DoesNotExist, Project.DoesNotExist, Group.DoesNotExist):
        # Deleted while the retry waited (a merged group is followed instead). Had the
        # write succeeded, the event would have been deleted with it, so drop it.
        result = "deleted"
    finally:
        # Clean up once, after the last attempt: a retry still needs the unprocessed
        # backup, and reprocessing shouldn't count the event as done before then.
        if not retrying:
            metrics.incr(
                "events.save_event.persist_retry.result",
                tags={
                    "result": result,
                    "attempt": task.attempt + 1 if task else 1,
                    "event_type": state["data"].get("type") or "none",
                },
            )
            processing.event_processing_store.delete_by_key(
                _processing_store_key(state["cache_key"], project_id, state["data"]["event_id"])
            )
            reprocessing2.mark_event_reprocessed(state["data"])


@instrumented_task(
    name="sentry.tasks.store.retry_persist_transaction_event",
    namespace=ingest_transactions_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
    retry=Retry(
        times=PERSIST_RETRY_ATTEMPTS,
        delay=PERSIST_RETRY_DELAY_SECONDS,
        on=(BigtableTransientError,),
    ),
)
def retry_persist_transaction_event(state: TransactionPersistRetryState, **kwargs: Any) -> None:
    """
    Finishes saving a transaction whose nodestore write failed with a transient Bigtable
    error in `save_event_transaction`, without preparing it again. If the write fails the
    same way and attempts remain, taskworker retries the task.
    """
    from sentry.event_manager import resolve_project, resume_persist_transaction_event

    project_id = state["project_id"]
    event_id = state["data"]["event_id"]
    set_current_event_project(project_id)

    task = current_task()
    retrying = False
    result = "failure"
    try:
        if options.get("store.save-event-transaction.persist-retry.disabled"):
            result = "killswitched"
            return

        project = resolve_project(project_id)
        with (
            viewer_context_scope(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM),
                    organization_id=project.organization_id,
                    project_id=project.id,
                )
            ),
            _save_event_nodestore_timeout(PERSIST_RETRY_NODESTORE_TIMEOUT_SECONDS),
        ):
            resume_persist_transaction_event(project, state)
        result = "success"
    except BigtableTransientError:
        # Taskworker retries this error while attempts remain (see `Retry(on=...)`).
        # Then `finally` leaves cleanup to the last attempt.
        retrying = task is not None and task.retries_remaining
        raise
    except (Organization.DoesNotExist, Project.DoesNotExist):
        # Deleted while the retry waited. Had the write succeeded, the transaction would
        # have been deleted with it, so drop it.
        result = "deleted"
    finally:
        # Clean up once, after the last attempt: a retry still needs the processing store
        # payload.
        if not retrying:
            metrics.incr(
                "events.save_event.persist_retry.result",
                tags={
                    "result": result,
                    "attempt": task.attempt + 1 if task else 1,
                    "event_type": "transaction",
                },
            )
            processing.transaction_processing_store.delete_by_key(
                _processing_store_key(state["cache_key"], project_id, event_id)
            )
            if state["cache_key"]:
                track_sampled_event(
                    event_id, ConsumerType.Transactions, TransactionStageStatus.REDIS_DELETED
                )


@instrumented_task(
    name="sentry.tasks.store.save_event_transaction",
    namespace=ingest_transactions_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
)
def save_event_transaction(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    project_id: int | None = None,
    **kwargs: Any,
) -> None:
    if event_id:
        track_sampled_event(
            event_id, ConsumerType.Transactions, TransactionStageStatus.SAVE_TXN_STARTED
        )
    _do_save_event(
        cache_key,
        data,
        start_time,
        project_id,
        consumer_type=ConsumerType.Transactions,
        **kwargs,
    )
    if event_id:
        track_sampled_event(
            event_id, ConsumerType.Transactions, TransactionStageStatus.SAVE_TXN_FINISHED
        )


@instrumented_task(
    name="sentry.tasks.store.save_event_feedback",
    namespace=issues_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
)
@metrics.wraps("feedback_consumer.save_event_feedback_task")
def save_event_feedback(
    cache_key: str | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    *,
    data: Mapping[str, Any],
    project_id: int,
    **kwargs: Any,
) -> None:
    save_event_feedback_impl(data, project_id)


@instrumented_task(
    name="sentry.tasks.store.save_event_attachments",
    namespace=ingest_attachments_tasks,
    processing_deadline_duration=65,
    silo_mode=SiloMode.CELL,
    compression_type=CompressionType.ZSTD,
)
def save_event_attachments(
    cache_key: str | None = None,
    data: MutableMapping[str, Any] | None = None,
    start_time: float | None = None,
    event_id: str | None = None,
    project_id: int | None = None,
    **kwargs: Any,
) -> None:
    _do_save_event(
        cache_key,
        data,
        start_time,
        project_id,
        consumer_type=ConsumerType.Attachments,
        has_attachments=True,
        **kwargs,
    )
