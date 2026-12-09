from __future__ import annotations

import logging
import random
import threading
import uuid
from collections import defaultdict
from collections.abc import Mapping
from concurrent.futures import Future, wait
from concurrent.futures import TimeoutError as FuturesTimeoutError
from copy import deepcopy
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal, NotRequired, TypedDict

import sentry_sdk
from arroyo.backends.kafka.consumer import KafkaPayload
from arroyo.processing.strategies.abstract import ProcessingStrategy, ProcessingStrategyFactory
from arroyo.processing.strategies.batching import BatchStep, ValuesBatch
from arroyo.processing.strategies.commit import CommitOffsets
from arroyo.processing.strategies.run_task import RunTask
from arroyo.types import BrokerValue, Commit, FilteredPayload, Message, Partition
from django.conf import settings
from django.db import IntegrityError, router, transaction
from rest_framework import serializers
from sentry_kafka_schemas.codecs import Codec
from sentry_kafka_schemas.schema_types.ingest_monitors_v1 import IngestMonitorMessage
from sentry_sdk import traces
from sentry_sdk.scope import Scope
from sentry_sdk.traces import StreamedSpan

from sentry import options, quotas, ratelimits
from sentry.conf.types.kafka_definition import Topic, get_topic_codec
from sentry.constants import DataCategory, ObjectStatus
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.killswitches import killswitch_matches_context
from sentry.models.project import Project
from sentry.monitors.clock_dispatch import record_pulse_partitions, try_monitor_clock_tick
from sentry.monitors.constants import MAX_MARGIN, MAX_TIMEOUT, PermitCheckInStatus
from sentry.monitors.logic.checkin_config import get_checkin_config_id
from sentry.monitors.logic.mark_failed import mark_failed
from sentry.monitors.logic.mark_ok import mark_ok
from sentry.monitors.logic.missing_monitor import (
    clear_monitor_missing,
    is_monitor_marked_missing,
    mark_monitor_missing,
)
from sentry.monitors.logic.monitor_environment import (
    monitor_has_newer_status_affecting_checkins,
    update_monitor_environment,
)
from sentry.monitors.logic.monitor_status import update_monitor_status
from sentry.monitors.models import (
    CheckInStatus,
    Monitor,
    MonitorCheckIn,
    MonitorEnvironment,
    MonitorEnvironmentLimitsExceeded,
    MonitorEnvironmentValidationFailed,
    MonitorLimitsExceeded,
)
from sentry.monitors.processing_errors.errors import (
    CheckinEnvironmentMismatch,
    CheckinFinished,
    CheckinGuidProjectMismatch,
    CheckinInvalidDuration,
    CheckinInvalidGuid,
    CheckinValidationFailed,
    MonitorDisabled,
    MonitorDisabledNoQuota,
    MonitorEnviromentRateLimited,
    MonitorEnvironmentLimitExceeded,
    MonitorInvalidConfig,
    MonitorInvalidEnvironment,
    MonitorLimitExceeded,
    MonitorNotFound,
    MonitorOverQuota,
    OrganizationKillswitchEnabled,
    ProcessingError,
    ProcessingErrorsException,
    ProcessingErrorType,
)
from sentry.monitors.processing_errors.manager import handle_processing_errors
from sentry.monitors.system_incidents import update_check_in_volume
from sentry.monitors.types import CheckinItem
from sentry.monitors.utils import (
    ensure_cron_detector,
    get_max_timeout_at,
    get_new_timeout_at,
    get_timeout_at,
    signal_first_checkin,
    signal_monitor_created,
    valid_duration,
)
from sentry.monitors.validators import ConfigValidator, MonitorCheckInValidator
from sentry.options.rollout import in_rollout_group
from sentry.types.actor import parse_and_validate_actor
from sentry.utils import json, metrics
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.dates import to_datetime
from sentry.utils.outcomes import Outcome, track_outcome

logger = logging.getLogger(__name__)

MONITOR_CODEC: Codec[IngestMonitorMessage] = get_topic_codec(Topic.INGEST_MONITORS)

DROP_LOG_SAMPLE_RATE = 0.01

# Shared pool for timing out quotas seat checks without creating an executor
# per check-in. The check itself is expected to be cheap (Redis/local cache);
# this only exists so a hung backend cannot block the consumer indefinitely.
#
# `future.result(timeout=...)` only stops waiting; timed-out work keeps running
# until the backend returns. Bound outstanding hand-offs so a prolonged hang
# cannot grow an unbounded queue of stale seat checks (and eventually OOM).
_CHECK_ACCEPT_MAX_IN_FLIGHT = 1000
_CHECK_ACCEPT_EXECUTOR = ContextPropagatingThreadPoolExecutor(
    max_workers=8,
    thread_name_prefix="monitors.check_accept",
)
_CHECK_ACCEPT_SLOTS = threading.BoundedSemaphore(_CHECK_ACCEPT_MAX_IN_FLIGHT)


def _check_accept_monitor_checkin_with_timeout(
    project_id: int,
    monitor_slug: str,
    metric_kwargs: dict[str, str],
) -> PermitCheckInStatus:
    """
    Call quotas seat acceptance, optionally with a wall-clock timeout.

    The timeout path is gated by
    ``crons.check_accept_monitor_checkin.timeout_rollout_rate`` (deterministic
    per project). Outside the rollout group the backend is called directly.

    If the backend does not respond in time, or too many seat checks are already
    in flight, fail open and ACCEPT the check-in so a slow or hung quotas path
    cannot stall crons ingest or accumulate unbounded pending work.

    Note: a timed-out worker keeps running until the underlying call returns;
    the wait bound only limits how long ingest blocks before failing open. The
    in-flight slot bound limits how many of those late calls can pile up.
    """
    if not in_rollout_group("crons.check_accept_monitor_checkin.timeout_rollout_rate", project_id):
        return quotas.backend.check_accept_monitor_checkin(project_id, monitor_slug)

    timeout_sec = options.get("crons.check_accept_monitor_checkin.timeout_sec")
    if not timeout_sec or timeout_sec <= 0:
        return quotas.backend.check_accept_monitor_checkin(project_id, monitor_slug)

    if not _CHECK_ACCEPT_SLOTS.acquire(blocking=False):
        metrics.incr(
            "monitors.checkin.check_accept_shed",
            tags=metric_kwargs,
        )
        logger.warning(
            "monitors.consumer.check_accept_shed",
            extra={
                "project_id": project_id,
                "slug": monitor_slug,
                "max_in_flight": _CHECK_ACCEPT_MAX_IN_FLIGHT,
            },
        )
        return PermitCheckInStatus.ACCEPT

    def _done(f: Future[PermitCheckInStatus]) -> None:
        _CHECK_ACCEPT_SLOTS.release()
        # Drain late results/errors after we stop waiting so timed-out futures
        # do not log "exception was never retrieved".
        f.exception()

    handed_off = False
    try:
        future = _CHECK_ACCEPT_EXECUTOR.submit(
            quotas.backend.check_accept_monitor_checkin,
            project_id,
            monitor_slug,
        )
        # From here the future owns the permit and _done will release it.
        future.add_done_callback(_done)
        handed_off = True
    finally:
        if not handed_off:
            _CHECK_ACCEPT_SLOTS.release()

    try:
        return future.result(timeout=timeout_sec)
    except FuturesTimeoutError:
        metrics.incr(
            "monitors.checkin.check_accept_timeout",
            tags=metric_kwargs,
        )
        logger.warning(
            "monitors.consumer.check_accept_timeout",
            extra={
                "project_id": project_id,
                "slug": monitor_slug,
                "timeout_sec": timeout_sec,
            },
        )
        # Fail open: prefer accepting a check-in over blocking ingest.
        return PermitCheckInStatus.ACCEPT


def _ensure_monitor_with_config(
    project: Project,
    monitor_slug: str,
    config: dict[str, Any] | None,
    monitor: Monitor | None = None,
) -> tuple[Monitor | None, ProcessingErrorsException | None]:
    non_fatal_errors: list[ProcessingError] = []
    if monitor is None:
        try:
            monitor = Monitor.objects.get(
                slug=monitor_slug,
                project_id=project.id,
                organization_id=project.organization_id,
            )
        except Monitor.DoesNotExist:
            monitor = None

    if not config:
        return (monitor, None)

    # The upsert payload doesn't quite match the api one. Pop out the owner here since
    # it's not part of the monitor config
    owner = config.pop("owner", None)
    owner_user_id = None
    owner_team_id = None
    try:
        owner_actor = parse_and_validate_actor(owner, project.organization_id)
    except serializers.ValidationError as e:
        validation_error = CheckinValidationFailed(
            {
                "type": ProcessingErrorType.CHECKIN_VALIDATION_FAILED,
                "errors": {str(owner): [str(e.detail)]},
            }
        )
        non_fatal_errors.append(validation_error)
    except Exception:
        logger.exception(
            "Error attempting to resolve owner",
            extra={
                "slug": monitor_slug,
                "owner": owner,
            },
        )
    else:
        if owner_actor and owner_actor.is_user:
            owner_user_id = owner_actor.id
        elif owner_actor and owner_actor.is_team:
            owner_team_id = owner_actor.id

    # Clamp instead of rejecting so upserts sent with values above the limits
    # still create and update the monitor.
    for key, limit in (("max_runtime", MAX_TIMEOUT), ("checkin_margin", MAX_MARGIN)):
        value = config.get(key)
        if isinstance(value, (int, float)) and value > limit:
            config[key] = limit

    validator = ConfigValidator(data=config)

    if not validator.is_valid():
        extra = {
            "slug": monitor_slug,
            "config": config,
            "errors": validator.errors,
        }
        logger.info("monitors.consumer.invalid_config", extra=extra)
        if not monitor:
            error: MonitorInvalidConfig = {
                "type": ProcessingErrorType.MONITOR_INVALID_CONFIG,
                "errors": validator.errors,
            }
            raise ProcessingErrorsException([error])
        return (monitor, _non_fatal_exception(non_fatal_errors, monitor))

    validated_config = validator.validated_data
    created = False

    # Create monitor
    if not monitor:
        monitor, created = Monitor.objects.update_or_create(
            organization_id=project.organization_id,
            project_id=project.id,
            slug=monitor_slug,
            defaults={
                "name": monitor_slug,
                "status": ObjectStatus.ACTIVE,
                "config": validated_config,
                "owner_user_id": owner_user_id,
                "owner_team_id": owner_team_id,
                "is_upserting": True,
            },
        )
        if created:
            ensure_cron_detector(monitor)
            signal_monitor_created(project, None, True, monitor, None)

    # Update existing monitor
    if monitor and not created:
        monitor.update_config(config, validated_config)
        if not monitor.is_upserting:
            monitor.update(is_upserting=True)
        if (owner_user_id or owner_team_id) and (
            owner_user_id != monitor.owner_user_id or owner_team_id != monitor.owner_team_id
        ):
            monitor.update(owner_user_id=owner_user_id, owner_team_id=owner_team_id)

    return (monitor, _non_fatal_exception(non_fatal_errors, monitor))


def _non_fatal_exception(
    errors: list[ProcessingError], monitor: Monitor | None
) -> ProcessingErrorsException | None:
    return ProcessingErrorsException(errors, monitor) if errors else None


def check_killswitch(
    metric_kwargs: dict[str, str],
    project: Project,
) -> bool:
    """
    Enforce organization level monitor kill switch. Returns true if the
    killswitch is enforced.
    """
    is_blocked = killswitch_matches_context(
        "crons.organization.disable-check-in", {"organization_id": project.organization_id}
    )
    if is_blocked:
        metrics.incr(
            "monitors.checkin.dropped.blocked",
            tags={**metric_kwargs},
        )
    return is_blocked


def check_ratelimit(metric_kwargs: dict[str, str], item: CheckinItem) -> bool:
    """
    Enforce check-in rate limits. Returns True if rate limit is enforced.

    Rate limits are typically already enforced by quotas in relay, however
    relay cron monitor quotas are limited at the project level (see
    sentry.monitors.rate_limit for more details), so it is possible in
    some scenarios that we still need to accurately enforce rate-limits at the
    monitor level in the consumer here.
    """
    # Use the kafka message timestamp as part of the key to ensure we do not
    # rate-limit during backlog processing.
    ts = item.ts.replace(second=0, microsecond=0)

    ratelimit_key = f"{item.processing_key}:{ts}"

    is_blocked = ratelimits.backend.is_limited(
        f"monitor-checkins:{ratelimit_key}",
        limit=options.get("crons.per_monitor_rate_limit"),
        window=60,
    )

    if is_blocked:
        metrics.incr(
            "monitors.checkin.dropped.ratelimited",
            tags={**metric_kwargs},
        )
    return is_blocked


class _CheckinUpdateKwargs(TypedDict):
    status: NotRequired[int]
    duration: NotRequired[int]
    timeout_at: NotRequired[datetime | None]
    date_updated: NotRequired[datetime]
    date_in_progress: NotRequired[datetime]


def transform_checkin_uuid(
    span: StreamedSpan,
    metric_kwargs: dict[str, str],
    monitor_slug: str,
    check_in_id: str,
) -> tuple[uuid.UUID, bool] | tuple[None, Literal[False]]:
    """
    Extracts the `UUID` object from the provided check_in_id. Failures will be logged.
    Returns the UUID object and a boolean indicating if the provided GUID
    signals usage of "the latest" check-in.
    When the provided GUID is `0` use_latest_checkin will be True, indicating
    that we should try and update the most recent check-in instead. A new UUID
    will still be returned for use in the scenario where there is no latest
    check-in.
    """
    check_in_guid: uuid.UUID | None = None

    try:
        check_in_guid = uuid.UUID(check_in_id)
    except ValueError:
        pass

    if check_in_guid is None:
        span.set_attribute("result", "failed_guid_validation")
        logger.info(
            "monitors.consumer.guid_validation_failed",
            extra={"guid": check_in_id, "slug": monitor_slug},
        )
        return None, False

    # When the UUID is empty we will default to looking for the most
    # recent check-in which is not in a terminal state.
    use_latest_checkin = check_in_guid.int == 0

    # If the UUID is unset (zero value) generate a new UUID
    if use_latest_checkin:
        check_in_guid = uuid.uuid4()

    return check_in_guid, use_latest_checkin


def update_existing_check_in(
    span: StreamedSpan,
    metric_kwargs: dict[str, str],
    project_id: int,
    monitor_environment: MonitorEnvironment,
    start_time: datetime,
    existing_check_in: MonitorCheckIn,
    updated_status: int,
    updated_duration: int | None,
) -> None:
    monitor = monitor_environment.monitor
    processing_errors: list[ProcessingError] = []

    if existing_check_in.monitor_environment_id != monitor_environment.id:
        mismatch_error: CheckinGuidProjectMismatch = {
            "type": ProcessingErrorType.CHECKIN_GUID_PROJECT_MISMATCH,
            "guid": existing_check_in.guid.hex,
        }
        processing_errors.append(mismatch_error)

        metrics.incr(
            "monitors.checkin.result",
            tags={"source": "consumer", "status": "guid_mismatch"},
        )
        span.set_attribute("result", "guid_mismatch")
        logger.info(
            "monitors.consumer.guid_exists",
            extra={
                "guid": existing_check_in.guid.hex,
                "slug": existing_check_in.monitor_environment.monitor.slug,
                "payload_slug": monitor.slug,
            },
        )

    # Check-in has already reached a user terminal status sent by a previous
    # closing check-in.
    already_user_complete = existing_check_in.status in CheckInStatus.USER_TERMINAL_VALUES

    # This check allows timeout check-ins to be updated by a
    # user complete check-in. See the later logic for how existing TIMEOUT
    # check-ins are handled.
    updated_duration_only = (
        existing_check_in.status == CheckInStatus.TIMEOUT
        and updated_status in CheckInStatus.USER_TERMINAL_VALUES
    )

    # If we receive an in-progress check-in after a user-terminal value it
    # could likely be due to the user's job running very quickly and events
    # coming in slightly out of order. In this case we want to
    # and also return to not update the duration
    is_out_of_order_in_progress = (
        already_user_complete and updated_status == CheckInStatus.IN_PROGRESS
    )

    # Check-ins can not change once they are older than MAX_TIMEOUT
    is_past_max_timeout = start_time >= get_max_timeout_at(existing_check_in)

    # In-progress updates can not reopen a timed out check-in
    is_reopening_timeout = (
        existing_check_in.status == CheckInStatus.TIMEOUT
        and updated_status == CheckInStatus.IN_PROGRESS
    )

    if (
        (already_user_complete and not updated_duration_only and not is_out_of_order_in_progress)
        or is_past_max_timeout
        or is_reopening_timeout
    ):
        finished_error: CheckinFinished = {
            "type": ProcessingErrorType.CHECKIN_FINISHED,
        }
        processing_errors.append(finished_error)

        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "checkin_finished"},
        )
        span.set_attribute("result", "checkin_finished")
        logger.info(
            "monitors.consumer.check_in_closed",
            extra={
                "guid": existing_check_in.guid.hex,
                "slug": monitor.slug,
                "status": existing_check_in.status,
                "updated_status": updated_status,
            },
        )

    # Only compute a new duration if there isn't already an existing duration
    # set, and a duration hasn't been explicitly provided in this update.
    if updated_duration is None and existing_check_in.duration is None:
        # We use abs here because in some cases we might end up having checkins arrive
        # slightly out of order due to race conditions in relay. In cases like this,
        # we're happy to just assume that the duration is the absolute difference between
        # the two dates.
        updated_duration = abs(
            int((start_time - existing_check_in.date_added).total_seconds() * 1000)
        )

    if not valid_duration(updated_duration):
        duration_error: CheckinInvalidDuration = {
            "type": ProcessingErrorType.CHECKIN_INVALID_DURATION,
            "duration": str(updated_duration),
        }
        processing_errors.append(duration_error)
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_duration_check"},
        )
        span.set_attribute("result", "failed_duration_check")
        logger.info(
            "monitors.consumer.invalid_implicit_duration",
            extra={
                "guid": existing_check_in.guid.hex,
                "slug": monitor.slug,
                "duration": updated_duration,
            },
        )

    if processing_errors:
        raise ProcessingErrorsException(processing_errors, monitor=monitor)

    updated_checkin: _CheckinUpdateKwargs = {}

    if updated_duration:
        updated_checkin["duration"] = updated_duration

    # When processing an out-of-order in-progress check-in we ONLY need to set
    # the date_in_progress. We do NOT update the duration, since it's likely
    # we want to actually calculate this
    if is_out_of_order_in_progress:
        updated_checkin["date_in_progress"] = start_time
        existing_check_in.update(**updated_checkin)
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "out_of_order_in_progress"},
        )
        return

    updated_checkin["status"] = updated_status
    updated_checkin["date_updated"] = start_time

    # XXX(epurkhiser): We currently allow a existing timed-out check-in to
    # have it's duration updated. This helps users understand that a check-in
    # DID complete. However we will NOT currently transition the status away
    # from TIMEOUT.
    #
    # In the future we will likely revisit this by adding as `substatus` to
    # check-ins which can help in the scenario where a TIMEOUT check-in
    # transitions to a USER_TERMINAL_VALUES late value.
    if updated_duration_only:
        del updated_checkin["status"]

    # IN_PROGRESS heartbeats bump the timeout, terminal staus's set None
    updated_checkin["timeout_at"] = get_new_timeout_at(
        existing_check_in,
        updated_status,
        start_time,
    )
    metrics.incr(
        "monitors.checkin.result",
        tags={**metric_kwargs, "status": "updated_existing_checkin"},
    )

    # XXX(epurkhiser): Tracking metrics on updating the date_updated since
    # we may want to remove this 'heart-beat' feature at some point.
    if updated_status == CheckInStatus.IN_PROGRESS:
        metrics.incr("monitors.in_progress_heart_beat", tags=metric_kwargs)

    existing_check_in.update(**updated_checkin)


def _cache_checkin_relations(
    check_in: MonitorCheckIn, monitor_environment: MonitorEnvironment
) -> None:
    # Avoid re-fetching already loaded objects; only when the ids match
    if check_in.monitor_environment_id == monitor_environment.id:
        check_in.monitor_environment = monitor_environment


def _process_checkin(item: CheckinItem, span: StreamedSpan) -> None:
    params = item.payload

    # XXX: The start_time is when relay received the original envelope store
    # request sent by the SDK.
    start_time = to_datetime(float(item.message["start_time"]))

    project_id = int(item.message["project_id"])
    source_sdk = item.message["sdk"]

    monitor_slug = item.valid_monitor_slug
    environment = params.get("environment")

    # XXX(epurkhiser): Adding VERY early logging specific to a sentry monitor
    # that we're seeing have intermittent missed in-progress check-ins. We
    # would like to verify that these check-ins truley are NOT being received
    # at all (and not being drooped somewhere in this consumer)
    if project_id == 1 and monitor_slug == "monitors-clock-pulse":
        clock_time = item.ts.replace(second=0, microsecond=0, tzinfo=UTC)
        logger.info(
            "monitors.consumer.sentry_clock_pulse_debug_entry",
            extra={
                "clock_time": clock_time,
                "item_ts": item.ts,
                "start_time": start_time,
                **params,
            },
        )

    project = Project.objects.get_from_cache(id=project_id)

    # Strip sdk version to reduce metric cardinality
    sdk_platform = source_sdk.split("/")[0] if source_sdk else "none"

    metric_kwargs = {
        "source": "consumer",
        "sdk_platform": sdk_platform,
    }

    if check_killswitch(metric_kwargs, project):
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "organization_killswitch_enabled"},
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.ABUSE,
            reason="killswitch",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        killswitch_error: OrganizationKillswitchEnabled = {
            "type": ProcessingErrorType.ORGANIZATION_KILLSWITCH_ENABLED,
        }
        raise ProcessingErrorsException([killswitch_error])

    if check_ratelimit(metric_kwargs, item):
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "monitor_environment_ratelimited"},
        )
        if random.random() < DROP_LOG_SAMPLE_RATE:
            logger.info(
                "monitors.consumer.monitor_environment_ratelimited",
                extra={
                    "organization_id": project.organization_id,
                    "project": project.id,
                    "slug": monitor_slug,
                    "environment": environment,
                },
            )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.RATE_LIMITED,
            reason="rate_limited",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        ratelimit_error: MonitorEnviromentRateLimited = {
            "type": ProcessingErrorType.MONITOR_ENVIRONMENT_RATELIMITED,
        }
        raise ProcessingErrorsException([ratelimit_error])

    # Does quotas allow for this check-in to be accepted?
    # Bound the wait so a hung quotas backend cannot stall the consumer poll.
    quotas_outcome: PermitCheckInStatus = _check_accept_monitor_checkin_with_timeout(
        project.id, monitor_slug, metric_kwargs
    )

    if quotas_outcome == PermitCheckInStatus.DROP:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "monitor_over_quota"},
        )
        if random.random() < DROP_LOG_SAMPLE_RATE:
            logger.info(
                "monitors.consumer.monitor_over_quota",
                extra={
                    "organization_id": project.organization_id,
                    "project": project.id,
                    "slug": monitor_slug,
                    "environment": environment,
                },
            )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.RATE_LIMITED,
            reason="over_quota",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        overquota_error: MonitorOverQuota = {
            "type": ProcessingErrorType.MONITOR_OVER_QUOTA,
        }
        raise ProcessingErrorsException([overquota_error])

    guid, use_latest_checkin = transform_checkin_uuid(
        span,
        metric_kwargs,
        monitor_slug,
        params["check_in_id"],
    )

    if guid is None:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "checkin_invalid_guid"},
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="invalid_guid",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        guid_error: CheckinInvalidGuid = {
            "type": ProcessingErrorType.CHECKIN_INVALID_GUID,
        }
        raise ProcessingErrorsException([guid_error])

    monitor_config = params.pop("monitor_config", None)

    if params.get("duration") is not None:
        # Duration is specified in seconds from the client, it is
        # stored in the checkin model as milliseconds
        params["duration"] = int(params["duration"] * 1000)

    validator = MonitorCheckInValidator(
        data=params,
        partial=True,
        context={
            "project": project,
        },
    )

    if not validator.is_valid():
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_checkin_validation"},
        )
        span.set_attribute("result", "failed_checkin_validation")
        logger.info(
            "monitors.consumer.checkin_validation_failed",
            extra={"guid": guid.hex, "payload": params},
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="invalid_check_in",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        validation_error: CheckinValidationFailed = {
            "type": ProcessingErrorType.CHECKIN_VALIDATION_FAILED,
            "errors": validator.errors,
        }
        raise ProcessingErrorsException([validation_error])

    validated_params = validator.validated_data

    non_fatal_processing_errors = None
    ensure_config_errors: list[ProcessingError] = []
    monitor = None
    # 01
    # Retrieve or upsert monitor for this check-in
    # An upsert always does the lookups, so it can create the monitor.
    marked_missing = not monitor_config and is_monitor_marked_missing(project.id, monitor_slug)
    existing_monitor_environment = (
        None
        if marked_missing
        else MonitorEnvironment.objects.get_existing(project, monitor_slug, environment)
    )
    try:
        if existing_monitor_environment and not monitor_config:
            monitor = existing_monitor_environment.monitor
        elif not marked_missing:
            (monitor, non_fatal_processing_errors) = _ensure_monitor_with_config(
                project,
                monitor_slug,
                monitor_config,
                existing_monitor_environment.monitor if existing_monitor_environment else None,
            )
    except ProcessingErrorsException as e:
        ensure_config_errors = list(e.processing_errors)
    except MonitorLimitsExceeded as e:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_monitor_limits"},
        )
        span.set_attribute("result", "failed_monitor_limits")
        logger.info(
            "monitors.consumer.monitor_limit_exceeded",
            extra={"guid": guid.hex, "project": project.id, "slug": monitor_slug},
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="monitor_limit_exceeded",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        limit_error: MonitorLimitExceeded = {
            "type": ProcessingErrorType.MONITOR_LIMIT_EXCEEDED,
            "reason": str(e),
        }
        raise ProcessingErrorsException([limit_error])

    # When accepting for upsert attempt to assign a seat for the monitor,
    # otherwise the monitor is marked as disabled. A disabled monitor gets its
    # seat when it is enabled.
    seat_refused = False
    if (
        monitor
        and monitor.status != ObjectStatus.DISABLED
        and quotas_outcome == PermitCheckInStatus.ACCEPTED_FOR_UPSERT
    ):
        seat_outcome = quotas.backend.assign_seat(seat_object=monitor)
        if seat_outcome != Outcome.ACCEPTED:
            update_monitor_status(monitor, ObjectStatus.DISABLED)
            seat_refused = True

    if not monitor:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_validation"},
        )
        span.set_attribute("result", "failed_validation")
        if marked_missing:
            metrics.incr("monitors.checkin.skipped_missing_monitor", tags={**metric_kwargs})
        else:
            logger.info(
                "monitors.consumer.monitor_validation_failed",
                extra={"guid": guid.hex, "project": project.id, "payload": params},
            )
            if not monitor_config:
                mark_monitor_missing(project.id, monitor_slug)
                # A monitor created since the lookup cleared the marker before it was set.
                if Monitor.objects.filter(project_id=project.id, slug=monitor_slug).exists():
                    clear_monitor_missing(project.id, monitor_slug)
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="invalid_monitor",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        monitor_missing_error: MonitorNotFound = {
            "type": ProcessingErrorType.MONITOR_NOT_FOUND,
        }
        ensure_config_errors.append(monitor_missing_error)
        raise ProcessingErrorsException(ensure_config_errors)

    # When a monitor was accepted for upsert but we were unable to assign a
    # seat, discard the check-in.
    if seat_refused:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "monitor_disabled_no_quota"},
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.RATE_LIMITED,
            reason="over_quota",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        quota_disabled_error: MonitorDisabledNoQuota = {
            "type": ProcessingErrorType.MONITOR_DISABLED_NO_QUOTA,
        }
        raise ProcessingErrorsException([quota_disabled_error], monitor)

    # Discard check-ins if the monitor is disabled
    #
    # Typically a disabled monitor will result in a PermitCheckInStatus.DROP
    # and we'll have dropped the check in earlier during processing. This check
    # is here for the on-premise version of Sentry where quotas always accepts
    # check-ins, even when the monitor is disabled.
    if monitor.status == ObjectStatus.DISABLED:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "monitor_disabled"},
        )
        span.set_attribute("result", "monitor_disabled")
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.FILTERED,
            reason="monitor_disabled",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        disabled_error: MonitorDisabled = {
            "type": ProcessingErrorType.MONITOR_DISABLED,
        }
        raise ProcessingErrorsException([disabled_error], monitor)

    # 02
    # Retrieve or upsert monitor environment for this check-in
    try:
        if existing_monitor_environment:
            # Use the monitor the upsert may have just updated
            existing_monitor_environment.monitor = monitor
            monitor_environment = existing_monitor_environment
        else:
            monitor_environment = MonitorEnvironment.objects.ensure_environment(
                project, monitor, environment
            )
    except MonitorEnvironmentLimitsExceeded as e:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_monitor_environment_limits"},
        )
        span.set_attribute("result", "failed_monitor_environment_limits")
        logger.info(
            "monitors.consumer.monitor_environment_limit_exceeded",
            extra={
                "guid": guid.hex,
                "project": project.id,
                "slug": monitor_slug,
                "environment": environment,
            },
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="monitor_environment_limit_exceeded",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        env_limit_error: MonitorEnvironmentLimitExceeded = {
            "type": ProcessingErrorType.MONITOR_ENVIRONMENT_LIMIT_EXCEEDED,
            "reason": str(e),
        }
        raise ProcessingErrorsException([env_limit_error], monitor)
    except MonitorEnvironmentValidationFailed as e:
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "failed_monitor_environment_name_length"},
        )
        span.set_attribute("result", "failed_monitor_environment_name_length")
        logger.info(
            "monitors.consumer.monitor_environment_validation_failed",
            extra={
                "guid": guid.hex,
                "project": project.id,
                "slug": monitor_slug,
                "environment": environment,
            },
        )
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.INVALID,
            reason="invalid_monitor_environment",
            timestamp=start_time,
            category=DataCategory.MONITOR,
        )
        invalid_env_error: MonitorInvalidEnvironment = {
            "type": ProcessingErrorType.MONITOR_INVALID_ENVIRONMENT,
            "reason": str(e),
        }
        raise ProcessingErrorsException([invalid_env_error], monitor)

    # 03
    # Create or update check-in

    # Outside the transaction, so a rolled back config row is never cached
    checkin_config_id = get_checkin_config_id(monitor.get_validated_config())

    try:
        with transaction.atomic(router.db_for_write(Monitor)):
            status: int = getattr(CheckInStatus, validated_params["status"].upper())
            trace_id: str = validated_params.get("contexts", {}).get("trace", {}).get("trace_id")
            duration: int = validated_params.get("duration")

            # 03-A
            # Retrieve existing check-in for update
            try:
                if use_latest_checkin:
                    check_in = (
                        MonitorCheckIn.objects.select_for_update()
                        .filter(
                            monitor_environment=monitor_environment,
                            status=CheckInStatus.IN_PROGRESS,
                        )
                        .order_by("-date_added")[:1]
                        .get()
                    )
                else:
                    check_in = MonitorCheckIn.objects.select_for_update().get(
                        guid=guid,
                    )

                    if check_in.monitor_environment_id != monitor_environment.id:
                        metrics.incr(
                            "monitors.checkin.result",
                            tags={
                                **metric_kwargs,
                                "status": "failed_monitor_environment_guid_match",
                            },
                        )
                        span.set_attribute("result", "failed_monitor_environment_guid_match")
                        logger.info(
                            "monitors.consumer.monitor_environment_mismatch",
                            extra={
                                "guid": guid.hex,
                                "slug": monitor_slug,
                                "organization_id": project.organization_id,
                                "environment": monitor_environment.id,
                                "payload_environment": check_in.monitor_environment_id,
                            },
                        )
                        track_outcome(
                            org_id=project.organization_id,
                            project_id=project.id,
                            key_id=None,
                            outcome=Outcome.INVALID,
                            reason="monitor_environment_mismatch",
                            timestamp=start_time,
                            category=DataCategory.MONITOR,
                        )

                        existing_env = check_in.monitor_environment.get_environment().name

                        env_mismatch_error: CheckinEnvironmentMismatch = {
                            "type": ProcessingErrorType.CHECKIN_ENVIRONMENT_MISMATCH,
                            "existingEnvironment": str(existing_env),
                        }
                        raise ProcessingErrorsException([env_mismatch_error], monitor)

                _cache_checkin_relations(check_in, monitor_environment)
                span.set_attribute("outcome", "process_existing_checkin")
                update_existing_check_in(
                    span,
                    metric_kwargs,
                    project_id,
                    monitor_environment,
                    start_time,
                    check_in,
                    status,
                    duration,
                )

            # 03-B
            # Create a brand new check-in object
            except MonitorCheckIn.DoesNotExist:
                # When was this check-in expected to have happened?
                expected_time = monitor_environment.next_checkin

                # denormalize the monitor configration into the check-in.
                # Useful to show details about the configuration of the
                # monitor at the time of the check-in
                checkin_monitor_config = monitor.get_validated_config()
                timeout_at = get_timeout_at(checkin_monitor_config, status, start_time)

                # The "date_clock" is recorded as the "clock time" of when the
                # check-in was processed. The clock time is derived from the
                # kafka item timestamps (which are monotonic, thus why they
                # drive our clock).
                #
                # XXX: They are NOT timezone aware date times, set the timezone
                # to UTC
                clock_time = item.ts.replace(second=0, microsecond=0, tzinfo=UTC)

                # Record the reported in_progress time when the check is in progress
                date_in_progress = start_time if status == CheckInStatus.IN_PROGRESS else None

                lookup = {
                    "guid": guid,
                    "monitor_environment": monitor_environment,
                }
                # The guid lookup above found nothing, so create directly
                # rather than repeat the lookup with get_or_create.
                try:
                    with transaction.atomic(router.db_for_write(MonitorCheckIn)):
                        check_in = MonitorCheckIn.objects.create(
                            **lookup,
                            duration=duration,
                            status=status,
                            date_added=start_time,
                            date_updated=start_time,
                            date_clock=clock_time,
                            date_in_progress=date_in_progress,
                            expected_time=expected_time,
                            timeout_at=timeout_at,
                            checkin_config_id=checkin_config_id,
                            trace_id=trace_id,
                        )
                    created = True
                except IntegrityError:
                    existing = MonitorCheckIn.objects.select_for_update().get_or_none(**lookup)
                    if existing is None:
                        raise
                    check_in = existing
                    created = False

                # Race condition. The check-in was created (such as an
                # in_progress) while this check-in was being processed.
                # Create a new one now.
                #
                # XXX(epurkhiser): Is this needed since we're already
                # locking this entire process?
                if not created:
                    _cache_checkin_relations(check_in, monitor_environment)
                    span.set_attribute("outcome", "process_existing_checkin_race_condition")
                    update_existing_check_in(
                        span,
                        metric_kwargs,
                        project_id,
                        monitor_environment,
                        start_time,
                        check_in,
                        status,
                        duration,
                    )
                else:
                    span.set_attribute("outcome", "create_new_checkin")
                    with in_test_hide_transaction_boundary():
                        signal_first_checkin(project, monitor)
                    metrics.incr(
                        "monitors.checkin.result",
                        tags={**metric_kwargs, "status": "created_new_checkin"},
                    )

            track_outcome(
                org_id=project.organization_id,
                project_id=project.id,
                key_id=None,
                outcome=Outcome.ACCEPTED,
                reason=None,
                timestamp=start_time,
                category=DataCategory.MONITOR,
            )

            # 04
            # Update monitor status
            if check_in.status == CheckInStatus.ERROR:
                # Note: We use `start_time` for received here since it's the time that this
                # checkin was received by relay. Potentially, `ts` should be the client
                # timestamp. If we change that, leave `received` the same.
                if not monitor_has_newer_status_affecting_checkins(
                    monitor_environment, check_in.date_added
                ):
                    update_monitor_environment(monitor_environment, check_in.date_added, start_time)
                    mark_failed(check_in, failed_at=start_time, received=start_time)
            else:
                mark_ok(check_in, start_time)

            # track how much time it took for the message to make it through
            # relay into kafka. This should help us understand when missed
            # check-ins may be slipping in, since we use the `item.ts` to click
            # the clock forward, if that is delayed it's possible for the
            # check-in to come in late
            kafka_delay = item.ts - start_time.replace(tzinfo=None)
            metrics.timing("monitors.checkin.relay_kafka_delay", kafka_delay.total_seconds())

            # how long in wall-clock time did it take for us to process this
            # check-in. This records from when the message was first appended
            # into the Kafka topic until we just completed processing.
            #
            # XXX: We are ONLY recording this metric for completed check-ins.
            delay = datetime.now() - item.ts
            metrics.timing("monitors.checkin.completion_time", delay.total_seconds())
    except Exception as e:
        if isinstance(e, ProcessingErrorsException):
            raise
        # Skip this message and continue processing in the consumer.
        metrics.incr(
            "monitors.checkin.result",
            tags={**metric_kwargs, "status": "error"},
        )
        span.set_attribute("result", "error")
        logger.exception("Failed to process check-in")

    if non_fatal_processing_errors:
        raise non_fatal_processing_errors


def process_checkin(item: CheckinItem) -> None:
    """
    Process an individual check-in
    """
    traces.new_trace()
    propagation_context = sentry_sdk.get_current_scope().get_active_propagation_context()
    prev_sampling_context = propagation_context.custom_sampling_context
    Scope.set_custom_sampling_context(
        {"sample_rate": settings.SENTRY_MONITORS_CHECKIN_APM_SAMPLING}
    )
    try:
        span = traces.start_span(
            name="monitors.monitor_consumer",
            attributes={"sentry.op": "_process_checkin"},
            parent_span=None,
        )
    finally:
        propagation_context = sentry_sdk.get_current_scope().get_active_propagation_context()
        propagation_context.custom_sampling_context = prev_sampling_context
    with span:
        try:
            # Deepcopy the checkin here so that it's not modified. We need the original when we get a
            # `ProcessingErrorsException`
            _process_checkin(deepcopy(item), span)
        except ProcessingErrorsException as e:
            handle_processing_errors(item, e)
        except Exception:
            logger.exception("Failed to process check-in")


def process_checkin_group(items: list[CheckinItem]) -> None:
    """
    Process a group of related check-ins (all part of the same monitor)
    completely serially.
    """
    for item in items:
        process_checkin(item)


def process_batch(
    executor: ContextPropagatingThreadPoolExecutor, message: Message[ValuesBatch[KafkaPayload]]
) -> None:
    """
    Receives batches of check-in messages. This function will take the batch
    and group them together by monitor ID (ensuring order is preserved) and
    execute each group using a ThreadPoolWorker.

    By batching we're able to process check-ins in parallel while guaranteeing
    that no check-ins are processed out of order per monitor environment.
    """
    batch = message.payload

    latest_partition_ts: dict[int, datetime] = {}
    checkin_mapping: dict[str, list[CheckinItem]] = defaultdict(list)

    for item in batch:
        assert isinstance(item, BrokerValue)

        try:
            wrapper: IngestMonitorMessage = MONITOR_CODEC.decode(item.payload.value)
        except Exception:
            logger.exception("Failed to unpack message payload")
            continue

        latest_partition_ts[item.partition.index] = item.timestamp

        # A clock pulse only tells us the partition list, we will have
        # already stored the latest_partition_ts to be used to tick the clock
        # at the end of this batch if necessary
        if wrapper["message_type"] == "clock_pulse":
            record_pulse_partitions(wrapper)
            continue

        checkin_item = CheckinItem(
            ts=item.timestamp,
            partition=item.partition.index,
            message=wrapper,
            payload=json.loads(wrapper["payload"]),
        )
        checkin_mapping[checkin_item.processing_key].append(checkin_item)

    # Number of check-ins that are being processed in this batch
    metrics.gauge("monitors.checkin.parallel_batch_count", len(batch))

    # Number of check-in groups we've collected to be processed in parallel
    metrics.gauge("monitors.checkin.parallel_batch_groups", len(checkin_mapping))

    # Submit check-in groups for processing
    traces.new_trace()
    propagation_context = sentry_sdk.get_current_scope().get_active_propagation_context()
    prev_sampling_context = propagation_context.custom_sampling_context
    Scope.set_custom_sampling_context(
        {"sample_rate": settings.SENTRY_MONITORS_CHECKIN_APM_SAMPLING}
    )
    try:
        span = traces.start_span(
            name="monitors.monitor_consumer",
            attributes={"sentry.op": "process_batch"},
            parent_span=None,
        )
    finally:
        propagation_context = sentry_sdk.get_current_scope().get_active_propagation_context()
        propagation_context.custom_sampling_context = prev_sampling_context
    with span:
        futures = [
            executor.submit(process_checkin_group, group) for group in checkin_mapping.values()
        ]
        wait(futures)

    # Update check in volume for the entire batch we've just processed
    update_check_in_volume(item.timestamp for item in batch if item.timestamp is not None)

    # Attempt to trigger monitor tasks across processed partitions
    for partition, ts in latest_partition_ts.items():
        try:
            try_monitor_clock_tick(ts, partition)
        except Exception:
            logger.exception("Failed to trigger monitor tasks")


def process_single(message: Message[KafkaPayload | FilteredPayload]) -> None:
    assert not isinstance(message.payload, FilteredPayload)
    assert isinstance(message.value, BrokerValue)

    try:
        wrapper: IngestMonitorMessage = MONITOR_CODEC.decode(message.payload.value)
        ts = message.value.timestamp
        partition = message.value.partition.index

        update_check_in_volume([ts])

        if wrapper["message_type"] == "clock_pulse":
            record_pulse_partitions(wrapper)

        try:
            try_monitor_clock_tick(ts, partition)
        except Exception:
            logger.exception("Failed to trigger monitor tasks")

        # Nothing else to do with clock pulses
        if wrapper["message_type"] == "clock_pulse":
            return

        item = CheckinItem(
            ts=ts,
            partition=partition,
            message=wrapper,
            payload=json.loads(wrapper["payload"]),
        )
        process_checkin(item)
    except Exception:
        logger.exception("Failed to process message payload")


class StoreMonitorCheckInStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    parallel_executor: ContextPropagatingThreadPoolExecutor | None = None

    batched_parallel = False
    """
    Does the consumer process unrelated check-ins in parallel?
    """

    max_batch_size = 500
    """
    How many messages will be batched at once when in parallel mode.
    """

    max_batch_time = 10
    """
    The maximum time in seconds to accumulate a bach of check-ins.
    """

    def __init__(
        self,
        mode: Literal["batched-parallel", "serial"] | None = None,
        max_batch_size: int | None = None,
        max_batch_time: int | None = None,
        max_workers: int | None = None,
    ) -> None:
        if mode == "batched-parallel":
            self.batched_parallel = True
            self.parallel_executor = ContextPropagatingThreadPoolExecutor(max_workers=max_workers)

        if max_batch_size is not None:
            self.max_batch_size = max_batch_size
        if max_batch_time is not None:
            self.max_batch_time = max_batch_time

    def shutdown(self) -> None:
        if self.parallel_executor:
            self.parallel_executor.shutdown()

    def create_parallel_worker(self, commit: Commit) -> ProcessingStrategy[KafkaPayload]:
        assert self.parallel_executor is not None
        batch_processor = RunTask(
            function=partial(process_batch, self.parallel_executor),
            next_step=CommitOffsets(commit),
        )
        return BatchStep(
            max_batch_size=self.max_batch_size,
            max_batch_time=self.max_batch_time,
            next_step=batch_processor,
        )

    def create_synchronous_worker(self, commit: Commit) -> ProcessingStrategy[KafkaPayload]:
        return RunTask(
            function=process_single,
            next_step=CommitOffsets(commit),
        )

    def create_with_partitions(
        self,
        commit: Commit,
        partitions: Mapping[Partition, int],
    ) -> ProcessingStrategy[KafkaPayload]:
        if self.batched_parallel:
            return self.create_parallel_worker(commit)
        else:
            return self.create_synchronous_worker(commit)
