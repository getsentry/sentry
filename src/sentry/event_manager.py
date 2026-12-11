from __future__ import annotations

import ipaddress
import logging
import random
import uuid
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict, overload

import meteorjson as orjson
import psycopg2.errors
import sentry_sdk
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, router, transaction
from django.db.models import Max, Q
from django.utils.encoding import force_str
from sentry_sdk import traces
from urllib3.connectionpool import HTTPConnectionPool
from urllib3.exceptions import MaxRetryError, TimeoutError
from urllib3.response import BaseHTTPResponse
from usageaccountant import UsageUnit

from sentry import (
    analytics,
    audit_log,
    eventstore,
    eventstream,
    eventtypes,
    features,
    options,
    quotas,
    reprocessing2,
)
from sentry.analytics.events.event_processing_error_recorded import EventProcessingErrorRecorded
from sentry.attachments import CachedAttachment, MissingAttachmentChunks
from sentry.constants import (
    DEFAULT_STORE_NORMALIZER_ARGS,
    MAX_TAG_VALUE_LENGTH,
    PLACEHOLDER_EVENT_TITLES,
    VALID_PLATFORMS,
    DataCategory,
    InsightModules,
    parse_log_level,
)
from sentry.culprit import generate_culprit
from sentry.dynamic_sampling import record_latest_release
from sentry.event_manager_auto_tags import get_enabled_derivers
from sentry.eventstream.base import GroupState
from sentry.eventtypes.base import BaseEvent as EventType
from sentry.eventtypes.transaction import TransactionEvent
from sentry.exceptions import HashDiscarded
from sentry.grouping.api import (
    NULL_GROUPHASH_INFO,
    GroupHashInfo,
    GroupingConfig,
    get_grouping_config_dict_for_project,
)
from sentry.grouping.enhancer import get_enhancements_version
from sentry.grouping.grouptype import ErrorGroupType
from sentry.grouping.ingest.config import is_in_transition, update_or_set_grouping_config_if_needed
from sentry.grouping.ingest.hashing import (
    find_grouphash_with_group,
    get_or_create_grouphashes,
    maybe_run_secondary_grouping,
    run_primary_grouping,
)
from sentry.grouping.ingest.metrics import record_hash_calculation_metrics, record_new_group_metrics
from sentry.grouping.ingest.seer import (
    maybe_check_seer_for_matching_grouphash,
    maybe_send_seer_for_new_model_training,
)
from sentry.grouping.ingest.utils import (
    add_group_id_to_grouphashes,
    check_for_group_creation_load_shed,
    is_non_error_type_group,
)
from sentry.grouping.variants import BaseVariant
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.ingest.inbound_filters import FilterStatKeys
from sentry.ingest.transaction_clusterer.datasource.redis import (
    record_transaction_name as record_transaction_name_for_clustering,
)
from sentry.insights import FilterSpan
from sentry.insights import modules as insights_modules
from sentry.integrations.tasks.kick_off_status_syncs import kick_off_status_syncs
from sentry.issue_detection.performance_detection import detect_performance_problems
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.action_log import (
    SYSTEM_ACTOR,
    ActionSource,
    action_context_scope,
    publish_action,
)
from sentry.issues.action_log.types import FirstSeenAction, first_seen_idempotency_key
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.producer import PayloadType, produce_occurrence_to_kafka
from sentry.killswitches import killswitch_matches_context
from sentry.lang.native.utils import STORE_CRASH_REPORTS_ALL, convert_crashreport_count
from sentry.metrics.base import TagValue
from sentry.models.activity import Activity
from sentry.models.environment import Environment
from sentry.models.event import EventDict
from sentry.models.eventattachment import (
    CRASH_REPORT_TYPES,
    EventAttachment,
    PendingEventAttachment,
    get_crashreport_key,
)
from sentry.models.group import Group, GroupStatus, get_group_with_redirect
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouphash import GroupHash
from sentry.models.grouphistory import GroupHistoryStatus, record_group_history
from sentry.models.grouplink import GroupLink
from sentry.models.groupopenperiod import create_open_period
from sentry.models.grouprelease import GroupRelease
from sentry.models.groupresolution import GroupResolution
from sentry.models.metric_tags import DATA_ACCESS_TAG, DataAccessTagValues
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey
from sentry.models.pullrequest import PullRequest
from sentry.models.release import Release, follows_semver_versioning_scheme
from sentry.models.releasecommit import ReleaseCommit
from sentry.models.releaseenvironment import ReleaseEnvironment
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.releases.release_project import ReleaseProject
from sentry.net.http import connection_from_url
from sentry.quotas.base import index_data_category
from sentry.receivers.features import record_event_processed
from sentry.receivers.onboarding import record_release_received
from sentry.releases.auto_creation import should_auto_create_releases
from sentry.reprocessing2 import is_reprocessed_event
from sentry.seer.signed_seer_api import SeerViewerContext, make_signed_seer_api_request
from sentry.services.eventstore.processing import event_processing_store
from sentry.signals import (
    first_event_received,
    first_event_with_minified_stack_trace_received,
    first_insight_span_received,
    first_transaction_received,
    issue_unresolved,
)
from sentry.tasks.process_buffer import buffer_incr
from sentry.types.activity import ActivityType
from sentry.types.group import GroupSubStatus, PriorityLevel
from sentry.usage_accountant import record
from sentry.utils import metrics
from sentry.utils.audit import create_system_audit_entry
from sentry.utils.circuit_breaker import (
    ERROR_COUNT_CACHE_KEY,
    CircuitBreakerPassthrough,
    circuit_breaker_activated,
)
from sentry.utils.dates import to_datetime
from sentry.utils.event import has_event_minified_stack_trace, has_stacktrace, is_handled
from sentry.utils.eventuser import EventUser
from sentry.utils.kvstore.bigtable import BigtableTransientError
from sentry.utils.metrics import MutableTags
from sentry.utils.outcomes import Outcome, OutcomeAggregator, track_outcome
from sentry.utils.projectflags import set_project_flag_and_signal
from sentry.utils.safe import get_path, safe_execute, setdefault_path, trim
from sentry.utils.tag_normalization import normalized_sdk_tag_from_event
from sentry.workflow_engine.processors.detector import (
    associate_new_group_with_detector,
    ensure_association_with_detector,
)

from .utils.event_tracker import TransactionStageStatus, track_sampled_event

if TYPE_CHECKING:
    from sentry.services.eventstore.models import BaseEvent, Event

logger = logging.getLogger("sentry.events")

outcome_aggregator = OutcomeAggregator()

SECURITY_REPORT_INTERFACES = ("csp", "hpkp", "expectct", "expectstaple", "nel")

# Timeout for cached group crash report counts
CRASH_REPORT_TIMEOUT = 24 * 3600  # one day


HIGH_SEVERITY_THRESHOLD = 0.1

SEER_ERROR_COUNT_KEY = ERROR_COUNT_CACHE_KEY("sentry.seer.severity-failures")


# How long attachments may live if their corresponding event is not ingested.
PENDING_ATTACHMENT_TTL = timedelta(hours=1)


@dataclass
class GroupInfo:
    group: Group
    is_new: bool
    is_regression: bool
    group_release: GroupRelease | None = None
    is_new_group_environment: bool = False


def pop_tag(data: MutableMapping[str, Any], key: str) -> None:
    if "tags" not in data:
        return

    data["tags"] = [kv for kv in data["tags"] if kv is None or kv[0] != key]


def set_tag(data: MutableMapping[str, Any], key: str, value: Any) -> None:
    pop_tag(data, key)
    if value is not None:
        data.setdefault("tags", []).append((key, trim(value, MAX_TAG_VALUE_LENGTH)))


def get_tag(data: dict[str, Any], key: str) -> Any | None:
    for k, v in get_path(data, "tags", filter=True) or ():
        if k == key:
            return v
    return None


def sdk_metadata_from_event(event: Event) -> Mapping[str, Any]:
    """
    Returns a metadata dictionary with "sdk" field populated, including a normalized name
    Returns {} when event type of event is known to not be SDK generated.
    """

    if event.get_event_type() in SECURITY_REPORT_INTERFACES:
        return {}

    if not (sdk_metadata := event.data.get("sdk")):
        return {}

    try:
        return {
            "sdk": {
                "name": sdk_metadata.get("name") or "unknown",
                "name_normalized": normalized_sdk_tag_from_event(event.data),
            }
        }
    except Exception:
        logger.warning("failed to set normalized SDK name", exc_info=True)
        return {}


def has_pending_commit_resolution(group: Group) -> bool:
    """
    Checks that the most recent commit that fixes a group has had a chance to release
    """
    latest_issue_commit_resolution = (
        GroupLink.objects.filter(
            group_id=group.id,
            linked_type=GroupLink.LinkedType.commit,
            relationship=GroupLink.Relationship.resolves,
        )
        .order_by("-datetime")
        .first()
    )
    if latest_issue_commit_resolution is None:
        return False

    # commit has been released and is not in pending commit state
    if ReleaseCommit.objects.filter(commit__id=latest_issue_commit_resolution.linked_id).exists():
        return False
    else:
        # check if this commit is a part of a PR
        pr_ids = PullRequest.objects.filter(
            pullrequestcommit__commit=latest_issue_commit_resolution.linked_id
        ).values_list("id", flat=True)
        # assume that this commit has been released if any commits in this PR have been released
        if ReleaseCommit.objects.filter(
            commit__pullrequestcommit__pull_request__in=pr_ids
        ).exists():
            return False
        return True


@overload
def get_max_crashreports(model: Project | Organization) -> int: ...


@overload
def get_max_crashreports(
    model: Project | Organization, *, allow_none: Literal[True]
) -> int | None: ...


def get_max_crashreports(model: Project | Organization, *, allow_none: bool = False) -> int | None:
    value = model.get_option("sentry:store_crash_reports")
    return convert_crashreport_count(value, allow_none=allow_none)


def crashreports_exceeded(current_count: int, max_count: int) -> bool:
    if max_count == STORE_CRASH_REPORTS_ALL:
        return False
    return current_count >= max_count


def get_stored_crashreports(cache_key: str | None, event: Event, max_crashreports: int) -> int:
    # There are two common cases: Storing crash reports is disabled, or is
    # unbounded. In both cases, there is no need in caching values or querying
    # the database.
    if max_crashreports in (0, STORE_CRASH_REPORTS_ALL):
        return max_crashreports

    cached_reports = cache.get(cache_key, None)
    if cached_reports is not None and cached_reports >= max_crashreports:
        return cached_reports

    # Fall-through if max_crashreports was bumped to get a more accurate number.
    # We don't need the actual number, but just whether it's more or equal to
    # the currently allowed maximum.
    query = EventAttachment.objects.filter(group_id=event.group_id, type__in=CRASH_REPORT_TYPES)
    stored_reports = query[:max_crashreports].count()

    # The count came from the database. If the limit is reached, remember it so that
    # the cache is refilled after it expires, instead of querying the database for
    # every crash report. This is only done for counts coming from the database, so
    # that groups whose crash reports have since expired can drop below the limit.
    if cache_key is not None and crashreports_exceeded(stored_reports, max_crashreports):
        cache.set(cache_key, max_crashreports, CRASH_REPORT_TIMEOUT)

    return stored_reports


def increment_group_tombstone_hit_counter(tombstone_id: int | None, event: Event) -> None:
    if tombstone_id is None:
        return
    try:
        from sentry.models.grouptombstone import GroupTombstone

        group_tombstone = GroupTombstone.objects.get(id=tombstone_id)
        buffer_incr(
            GroupTombstone,
            {"times_seen": 1},
            {"id": tombstone_id},
            {
                "last_seen": (
                    max(event.datetime, group_tombstone.last_seen)
                    if group_tombstone.last_seen
                    else event.datetime
                )
            },
        )
    except GroupTombstone.DoesNotExist:
        # This can happen due to a race condition with deletion.
        pass
    except Exception:
        logger.exception("Failed to update GroupTombstone count for id: %s", tombstone_id)


ProjectsMapping = Mapping[int, Project]

Job = MutableMapping[str, Any]


def _event_from_job(job: Job) -> Event:
    return job["event"]


def resolve_project(project_id: int) -> Project:
    project = Project.objects.get_from_cache(id=project_id)
    project.set_cached_field_value(
        "organization", Organization.objects.get_from_cache(id=project.organization_id)
    )
    return project


class EventManager:
    """
    Handles normalization in both the store endpoint and the save task. The
    intention is to swap this class out with a reimplementation in Rust.
    """

    def __init__(
        self,
        data: MutableMapping[str, Any],
        version: str = "5",
        project: Project | None = None,
        grouping_config: GroupingConfig | None = None,
        client_ip: str | None = None,
        user_agent: str | None = None,
        auth: Any | None = None,
        key: Any | None = None,
        content_encoding: str | None = None,
        is_renormalize: bool = False,
        remove_other: bool | None = None,
        project_config: Any | None = None,
        sent_at: datetime | None = None,
    ):
        self._data: MutableMapping[str, Any] = data
        self.version = version
        self._project = project
        # if not explicitly specified try to get the grouping from project_config
        if grouping_config is None and project_config is not None:
            config = project_config.config
            grouping_config = config.get("grouping_config")
        # if we still don't have a grouping also try the project
        if grouping_config is None and project is not None:
            grouping_config = get_grouping_config_dict_for_project(project)
        self._grouping_config = grouping_config
        self._client_ip = client_ip
        self._user_agent = user_agent
        self._auth = auth
        self._key = key
        self._is_renormalize = is_renormalize
        self._remove_other = remove_other
        self._normalized = False
        self.project_config = project_config
        self.sent_at = sent_at

    def normalize(self, project_id: int | None = None) -> None:
        with metrics.timer("events.store.normalize.duration"):
            self._normalize_impl(project_id=project_id)

    def _normalize_impl(self, project_id: int | None = None) -> None:
        if self._project and project_id and project_id != self._project.id:
            raise RuntimeError(
                "Initialized EventManager with one project ID and called save() with another one"
            )

        if self._normalized:
            raise RuntimeError("Already normalized")

        self._normalized = True

        from sentry_relay.processing import StoreNormalizer

        rust_normalizer = StoreNormalizer(
            project_id=self._project.id if self._project else project_id,
            client_ip=self._client_ip,
            client=self._auth.client if self._auth else None,
            key_id=str(self._key.id) if self._key else None,
            grouping_config=self._grouping_config,
            protocol_version=str(self.version) if self.version is not None else None,
            is_renormalize=self._is_renormalize,
            remove_other=self._remove_other,
            normalize_user_agent=True,
            sent_at=self.sent_at.isoformat() if self.sent_at is not None else None,
            json_dumps=orjson.dumps,
            **DEFAULT_STORE_NORMALIZER_ARGS,
        )

        pre_normalize_type = self._data.get("type")
        self._data = rust_normalizer.normalize_event(dict(self._data), json_loads=orjson.loads)

        # XXX: This is a hack to make generic events work (for now?). I'm not sure whether we should
        # include this in the rust normalizer, since we don't want people sending us these via the
        # sdk.
        if pre_normalize_type in ("generic", "feedback"):
            self._data["type"] = pre_normalize_type

    def get_data(self) -> MutableMapping[str, Any]:
        return self._data

    @traces.trace
    def save(
        self,
        project_id: int | None = None,
        project: Project | None = None,
        raw: bool = False,
        assume_normalized: bool = False,
        start_time: float | None = None,
        cache_key: str | None = None,
        skip_send_first_transaction: bool = False,
        attachments: list[CachedAttachment] | None = None,
        unprocessed: MutableMapping[str, Any] | None = None,
        persist_failure: PersistFailure | None = None,
    ) -> Event:
        """
        After normalizing and processing an event, save adjacent models such as
        releases and environments to postgres and write the event into
        eventstream. From there it will be picked up by Snuba and
        post-processing.

        If an error event's nodestore write fails with `BigtableTransientError`, the error
        is raised as usual, and `persist_failure.state` holds what
        `resume_persist_error_event` needs to finish saving the event later. For a
        transaction, it holds what `resume_persist_transaction_event` needs.

        We re-insert events with duplicate IDs into Snuba, which is responsible
        for deduplicating events. Since deduplication in Snuba is on the primary
        key (based on event ID, project ID and day), events with same IDs are only
        deduplicated if their timestamps fall on the same day. The latest event
        always wins and overwrites the value of events received earlier in that day.

        Since we increment counters and frequencies here before events get inserted
        to eventstream these numbers may be larger than the total number of
        events if we receive duplicate event IDs that fall on the same day
        (that do not hit cache first).
        """

        if project is None:
            assert project_id is not None
            project = resolve_project(project_id)
        projects = {project.id: project}

        # Normalize if needed
        if not self._normalized:
            if not assume_normalized:
                self.normalize(project_id=project.id)
            self._normalized = True

        job: dict[str, Any] = {
            "data": self._data,
            "project_id": project.id,
            "raw": raw,
            "start_time": start_time,
            "unprocessed": unprocessed,
            "cache_key": cache_key,
        }

        # After calling _pull_out_data we get some keys in the job like the platform
        _pull_out_data([job], projects)

        # Sometimes projects get created without a platform (e.g. through the API), in which case we
        # attempt to set it based on the first event
        _set_project_platform_if_needed(project, job["event"])

        event_type = self._data.get("type")
        if event_type == "transaction":
            job["data"]["project"] = project.id
            jobs = save_transaction_events(
                [job], projects, skip_send_first_transaction, persist_failure
            )
            return _event_from_job(jobs[0])
        elif event_type == "generic":
            job["data"]["project"] = project.id
            jobs = save_generic_events([job], projects)
            return _event_from_job(jobs[0])
        else:
            project = job["event"].project
            job["in_grouping_transition"] = is_in_transition(project)
            metric_tags = {
                "platform": job["event"].platform or "unknown",
                "sdk": normalized_sdk_tag_from_event(job["event"].data),
                "in_transition": job["in_grouping_transition"],
                "split_enhancements": get_enhancements_version(project) == 3,
            }
            # This metric allows differentiating from all calls to the `event_manager.save` metric
            # and adds support for differentiating based on platforms
            with metrics.timer("event_manager.save_error_events", tags=metric_tags):
                return self.save_error_events(
                    project,
                    job,
                    projects,
                    metric_tags,
                    attachments or [],
                    raw,
                    cache_key,
                    persist_failure,
                )

    @traces.trace
    def save_error_events(
        self,
        project: Project,
        job: Job,
        projects: ProjectsMapping,
        metric_tags: MutableTags,
        attachments: list[CachedAttachment],
        raw: bool = False,
        cache_key: str | None = None,
        persist_failure: PersistFailure | None = None,
    ) -> Event:
        jobs = [job]

        is_reprocessed = is_reprocessed_event(job["data"])

        _get_or_create_release_many(jobs, projects)
        _get_event_user_many(jobs, projects)

        job["project_key"] = None
        if job["key_id"] is not None:
            try:
                job["project_key"] = ProjectKey.objects.get_from_cache(id=job["key_id"])
            except ProjectKey.DoesNotExist:
                pass

        _derive_tags_many(jobs, projects)
        _derive_interface_tags_many(jobs)
        _derive_client_error_sampling_rate(jobs, projects)

        try:
            group_info = assign_event_to_group(event=job["event"], job=job, metric_tags=metric_tags)

        except HashDiscarded as e:
            increment_group_tombstone_hit_counter(getattr(e, "tombstone_id", None), job["event"])
            discard_event(job, attachments)
            raise

        if not group_info:
            return _event_from_job(job)

        # store a reference to the group id to guarantee validation of isolation
        # XXX(markus): No clue what this does
        job["event"].data.bind_ref(job["event"])

        _get_or_create_environment_many(jobs, projects)
        _get_or_create_group_environment_many(jobs)
        _get_or_create_release_associated_models(jobs, projects)
        _increment_release_associated_counts_many(jobs, projects)
        _get_or_create_group_release_many(jobs)

        if attachments:
            attachments = filter_attachments_for_group(attachments, job)

        # XXX: DO NOT MUTATE THE EVENT PAYLOAD AFTER THIS POINT
        _materialize_event_metrics(jobs)

        for attachment in attachments:
            key = f"bytes.stored.{attachment.type}"
            old_bytes = job["event_metrics"].get(key) or 0
            job["event_metrics"][key] = old_bytes + attachment.size

        event = _persist_error_event(
            project=project,
            job=job,
            group_info=group_info,
            attachments=attachments,
            is_reprocessed=is_reprocessed,
            raw=raw,
            cache_key=cache_key,
            persist_failure=persist_failure,
        )

        self._data = event.data.data

        return event


class PersistRetryState(TypedDict):
    """
    What `resume_persist_error_event` needs to store and publish an error event that was
    already assigned to a group. It's sent as task arguments, so every value is serializable.
    """

    project_id: int
    # The finalized event payload.
    data: dict[str, Any]
    group_id: int
    is_new: bool
    is_regression: bool
    is_new_group_environment: bool
    key_id: int | None
    category: int
    start_time: float | None
    received_timestamp: float
    recorded_timestamp: float | None
    cache_key: str | None
    unprocessed: MutableMapping[str, Any] | None


class TransactionPersistRetryState(TypedDict):
    """
    What `resume_persist_transaction_event` needs to store and publish a transaction that
    was already prepared. It's sent as task arguments, so every value is serializable.
    """

    project_id: int
    # The finalized event payload.
    data: dict[str, Any]
    key_id: int | None
    category: int
    start_time: float | None
    received_timestamp: float
    cache_key: str | None
    skip_send_first_transaction: bool


@dataclass
class PersistFailure:
    """
    Filled in when an event's nodestore write fails with `BigtableTransientError`. Nothing
    after the write ran, so the event can be saved later from `state` without being
    prepared again. An error event's state includes the group it was assigned to.
    """

    state: PersistRetryState | TransactionPersistRetryState | None = None


def _persist_retry_state(job: Job, group_info: GroupInfo) -> PersistRetryState:
    return {
        "project_id": job["project_id"],
        "data": dict(job["data"]),
        "group_id": group_info.group.id,
        "is_new": group_info.is_new,
        "is_regression": group_info.is_regression,
        "is_new_group_environment": group_info.is_new_group_environment,
        "key_id": job["key_id"],
        "category": int(job["category"]),
        "start_time": job["start_time"],
        "received_timestamp": job["received_timestamp"],
        "recorded_timestamp": job["recorded_timestamp"],
        "cache_key": job["cache_key"],
        "unprocessed": job["unprocessed"],
    }


@traces.trace
def resume_persist_error_event(project: Project, state: PersistRetryState) -> Event:
    """
    Store and publish an error event whose earlier nodestore write failed, using the group
    it was assigned to then. If that group has since been merged, the event goes to the
    group it was merged into, as in post_process.
    """
    group, _ = get_group_with_redirect(
        state["group_id"], queryset=Group.objects.filter(project_id=project.id)
    )
    group_info = GroupInfo(
        group=group,
        is_new=state["is_new"],
        is_regression=state["is_regression"],
        is_new_group_environment=state["is_new_group_environment"],
    )

    event = _get_event_instance(state["data"], project_id=project.id)
    event._project_cache = project
    event.group = group

    job: Job = {
        "event": event,
        "data": event.data.data,
        "project_id": project.id,
        "key_id": state["key_id"],
        "category": DataCategory(state["category"]),
        "start_time": state["start_time"],
        "received_timestamp": state["received_timestamp"],
        "recorded_timestamp": state["recorded_timestamp"],
        "event_metrics": event.data["_metrics"],
        "groups": [group_info],
        "cache_key": state["cache_key"],
        "unprocessed": state["unprocessed"],
    }

    return _persist_error_event(
        project=project,
        job=job,
        group_info=group_info,
        attachments=[],
        is_reprocessed=is_reprocessed_event(job["data"]),
        cache_key=state["cache_key"],
    )


@traces.trace
def _persist_error_event(
    project: Project,
    job: Job,
    group_info: GroupInfo,
    attachments: list[CachedAttachment],
    is_reprocessed: bool,
    raw: bool = False,
    cache_key: str | None = None,
    persist_failure: PersistFailure | None = None,
) -> Event:
    """
    Store and publish an error event whose payload and group have already been finalized.

    Writes the event to nodestore, updates project flags, inserts the event into the
    eventstream, saves its attachments and tracks the accepted outcome. The event payload
    must not be mutated by this point.

    If the nodestore write fails with `BigtableTransientError`, fills in `persist_failure`
    before re-raising (see `EventManager.save`).
    """
    jobs = [job]
    try:
        _nodestore_save_many(jobs=jobs, app_feature="errors")
    except BigtableTransientError:
        if persist_failure is not None:
            persist_failure.state = _persist_retry_state(job, group_info)
        raise

    if not raw:
        if not project.first_event:
            project.update(first_event=job["event"].datetime)
            first_event_received.send_robust(project=project, event=job["event"], sender=Project)

        if has_event_minified_stack_trace(job["event"]):
            set_project_flag_and_signal(
                project,
                "has_minified_stack_trace",
                first_event_with_minified_stack_trace_received,
                event=job["event"],
            )

    if is_reprocessed:
        safe_execute(
            reprocessing2.buffered_delete_old_primary_hash,
            project_id=job["event"].project_id,
            group_id=reprocessing2.get_original_group_id(job["event"]),
            event_id=job["event"].event_id,
            datetime=job["event"].datetime,
            old_primary_hash=reprocessing2.get_original_primary_hash(job["event"]),
            current_primary_hash=job["event"].get_primary_hash(),
        )

    _eventstream_insert_many(jobs)

    # Do this last to ensure signals get emitted even if connection to the
    # file store breaks temporarily.
    #
    # We do not need this for reprocessed events as for those we update the
    # group_id on existing models in post_process_group, which already does
    # this because of indiv. attachments.
    if not is_reprocessed and attachments:
        save_attachments(cache_key, attachments, job)

    # Attachments that were ingested before this event became a pending attachment;
    # now that the event exists, they can be promoted to real attachments.
    #
    # NOTE: this might work with is_reprocessed, but let's be conservative for now.
    # Reprocessed events keep their existing attachments and have their `group_id`
    # fixed up in `post_process_group` instead.
    if not is_reprocessed:
        safe_execute(
            save_pending_attachments,
            project=project,
            event_id=job["event"].event_id,
            group_id=group_info.group.id,
            source="event_manager",
        )

    metric_tags = {"from_relay": str("_relay_processed" in job["data"])}

    metrics.timing(
        "events.latency",
        job["received_timestamp"] - job["recorded_timestamp"],
        tags=metric_tags,
    )
    metrics.distribution(
        "events.size.data.post_save", job["event"].size, tags=metric_tags, unit="byte"
    )
    metrics.incr(
        "events.post_save.normalize.errors",
        amount=len(job["data"].get("errors") or ()),
        tags=metric_tags,
    )

    _track_outcome_accepted_many(jobs)

    return _event_from_job(job)


@traces.trace
def _pull_out_data(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    """
    Update every job in the list with required information and store it in the nodestore.

    A bunch of (probably) CPU bound stuff.
    """

    for job in jobs:
        job["project_id"] = int(job["project_id"])

        data = job["data"]

        # Pull the toplevel data we're interested in

        transaction_name = data.get("transaction")
        if transaction_name:
            transaction_name = force_str(transaction_name)
        job["transaction"] = transaction_name

        key_id = None if data is None else data.get("key_id")
        if key_id is not None:
            key_id = int(key_id)
        job["key_id"] = key_id

        job["logger_name"] = logger_name = data.get("logger")
        job["level"] = level = data.get("level")
        job["release"] = data.get("release")
        job["dist"] = data.get("dist")
        job["environment"] = environment = data.get("environment")
        job["recorded_timestamp"] = data.get("timestamp")
        # Stores the event in the nodestore
        job["event"] = event = _get_event_instance(job["data"], project_id=job["project_id"])
        # Overwrite the data key with the event's updated data
        job["data"] = data = event.data.data

        event._project_cache = project = projects[job["project_id"]]
        job["category"] = index_data_category(data.get("type"), project.organization)
        job["platform"] = event.platform

        # Some of the data that are toplevel attributes are duplicated
        # into tags (logger, level, environment, transaction).  These are
        # different from legacy attributes which are normalized into tags
        # ahead of time (site, server_name).
        setdefault_path(data, "tags", value=[])
        set_tag(data, "level", level)
        if logger_name:
            set_tag(data, "logger", logger_name)
        if environment:
            set_tag(data, "environment", environment)
        if transaction_name:
            set_tag(data, "transaction", transaction_name)

        job["received_timestamp"] = job["event"].data.get("received") or float(
            job["event"].datetime.strftime("%s")
        )
        job["groups"] = []


def _set_project_platform_if_needed(project: Project, event: Event) -> None:
    if project.platform:
        return

    if event.platform not in VALID_PLATFORMS or event.get_tag("sample_event") == "yes":
        return

    try:
        updated = Project.objects.filter(
            Q(id=project.id) & (Q(platform__isnull=True) | Q(platform=""))
        ).update(platform=event.platform)

        if updated:
            create_system_audit_entry(
                organization=project.organization,
                target_object=project.id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
                data={**project.get_audit_log_data(), "platform": event.platform},
            )
            metrics.incr(
                "issues.infer_project_platform.success",
                sample_rate=1.0,
                tags={
                    "reason": "new_project" if not project.first_event else "backfill",
                    "platform": event.platform,
                },
            )

    except Exception:
        logger.exception("Failed to infer and set project platform")


# How often each cache-fronted model lookup on the save path reached Postgres.
# `data_access` is set by the model: cache_hit, db_read, db_create, or db_update.
def _record_resolve_model(model: str, tags: Mapping[str, TagValue]) -> None:
    metrics.incr(
        "save_event.resolve_model",
        tags={
            "model": model,
            DATA_ACCESS_TAG: tags.get(DATA_ACCESS_TAG, DataAccessTagValues.UNKNOWN.value),
        },
    )


@traces.trace
def _get_or_create_release_many(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        data = job["data"]
        if not data.get("release"):
            continue

        project = projects[job["project_id"]]
        date = job["event"].datetime

        create_release = should_auto_create_releases(project)

        try:
            resolve_tags: dict[str, TagValue] = {}
            release = Release.get_or_create(
                project=project,
                version=data["release"],
                date_added=date,
                create=create_release,
                metrics_tags=resolve_tags,
            )
            _record_resolve_model("release", resolve_tags)
        except ValidationError:
            logger.exception(
                "Failed creating Release due to ValidationError",
                extra={"project": project, "version": data["release"]},
            )
            release = None

        job["release"] = release
        if not release:
            if not create_release:
                metrics.incr("event_manager.release_autocreation_skipped")
            continue

        # Don't allow a conflicting 'release' tag
        pop_tag(data, "release")
        set_tag(data, "sentry:release", release.version)

        if data.get("dist"):
            job["dist"] = release.add_dist(data["dist"], date)

            # don't allow a conflicting 'dist' tag
            pop_tag(job["data"], "dist")
            set_tag(job["data"], "sentry:dist", job["dist"].name)


@traces.trace
def _get_event_user_many(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        data = job["data"]
        user = _get_event_user(projects[job["project_id"]], data)

        if user:
            pop_tag(data, "user")
            set_tag(data, "sentry:user", user.tag_value)

        job["user"] = user


@traces.trace
def _derive_tags_many(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    derivers = get_enabled_derivers()
    for job in jobs:
        data = job["data"]
        for deriver in derivers:
            try:
                for key, value in deriver.get_tags(job["event"]):
                    if get_tag(data, key) is None:
                        set_tag(data, key, value)
            except Exception:
                logger.exception("auto_tag.derive_error")


def _derive_interface_tags_many(jobs: Sequence[Job]) -> None:
    # XXX: We ought to inline or remove this one for sure
    for job in jobs:
        data = job["data"]
        for path, iface in job["event"].interfaces.items():
            for k, v in iface.iter_tags():
                set_tag(data, k, v)

            # Get rid of ephemeral interface data
            if iface.ephemeral:
                data.pop(iface.path, None)


def _derive_client_error_sampling_rate(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        if job["project_id"] in options.get("issues.client_error_sampling.project_allowlist"):
            try:
                client_sample_rate = (
                    job["data"]
                    .get("contexts", {})
                    .get("error_sampling", {})
                    .get("client_sample_rate")
                )

                if client_sample_rate is not None and isinstance(client_sample_rate, (int, float)):
                    if 0 < client_sample_rate <= 1:
                        job["data"]["sample_rate"] = client_sample_rate
                    else:
                        logger.warning(
                            "Client sent invalid error sample_rate outside valid range (0-1)",
                            extra={
                                "project_id": job["project_id"],
                                "client_sample_rate": client_sample_rate,
                            },
                        )
                        metrics.incr("issues.client_error_sampling.invalid_range")
            except (KeyError, TypeError, AttributeError):
                pass


def _materialize_metadata_many(jobs: Sequence[Job]) -> None:
    for job in jobs:
        # we want to freeze not just the metadata and type in but also the
        # derived attributes.  The reason for this is that we push this
        # data into kafka for snuba processing and our postprocessing
        # picks up the data right from the snuba topic.  For most usage
        # however the data is dynamically overridden by Event.title and
        # Event.location (See Event.as_dict)
        #
        # We also need to ensure the culprit is accurately reflected at
        # the point of metadata materialization as we need to ensure that
        # processing happens before.
        data = job["data"]
        event_type = get_event_type(data)
        event_metadata = event_type.get_metadata(data)
        job["event_metadata"] = dict(event_metadata)

        data.update(materialize_metadata(data, event_type, event_metadata))
        job["culprit"] = data["culprit"]


def _get_group_processing_kwargs(job: Job) -> dict[str, Any]:
    """
    Pull together all the metadata used when creating a group or updating a group's metadata based
    on a new event.

    Note: Must be called *after* grouping has run, because the grouping process can affect the title
    (by setting `main_exception_id` or by setting the title directly using a custom fingerprint
    rule).
    """
    _materialize_metadata_many([job])

    event_data = job["event"].data
    event_metadata = job["event_metadata"]

    group_metadata = materialize_metadata(
        event_data,
        # In principle the group gets the same metadata as the event, so common
        # attributes can be defined in eventtypes.
        get_event_type(event_data),
        event_metadata,
    )
    group_metadata["last_received"] = job["received_timestamp"]

    kwargs = {
        "data": group_metadata,
        "platform": job["platform"],
        "message": job["event"].search_message,
        "logger": job["logger_name"],
        "level": parse_log_level(job["level"]),
        "last_seen": job["event"].datetime,
        "first_seen": job["event"].datetime,
        "active_at": job["event"].datetime,
        "culprit": job["culprit"],
    }

    if job["release"]:
        kwargs["first_release"] = job["release"]

    return kwargs


@traces.trace
def _get_or_create_environment_many(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        resolve_tags: dict[str, str] = {}
        envproj_tags: dict[str, str] = {}
        job["environment"] = Environment.get_or_create(
            project=projects[job["project_id"]],
            name=job["environment"],
            metrics_tags=resolve_tags,
            project_metrics_tags=envproj_tags,
        )
        _record_resolve_model("environment", resolve_tags)
        _record_resolve_model("environmentproject", envproj_tags)


@traces.trace
def _get_or_create_group_environment_many(jobs: Sequence[Job]) -> None:
    for job in jobs:
        _get_or_create_group_environment(
            job["environment"], job["release"], job["groups"], job["event"].datetime
        )


def _get_or_create_group_environment(
    environment: Environment,
    release: Release | None,
    groups: Sequence[GroupInfo],
    event_datetime: datetime,
) -> None:
    for group_info in groups:
        resolve_tags: dict[str, str | int] = {}
        group_info.is_new_group_environment = GroupEnvironment.get_or_create(
            group_id=group_info.group.id,
            environment_id=environment.id,
            defaults={"first_release": release or None, "first_seen": event_datetime},
            metrics_tags=resolve_tags,
        )[1]
        _record_resolve_model("groupenvironment", resolve_tags)


def _get_or_create_release_associated_models(
    jobs: Sequence[Job], projects: ProjectsMapping
) -> None:
    # XXX: This is possibly unnecessarily detached from
    # _get_or_create_release_many, but we do not want to destroy order of
    # execution right now
    for job in jobs:
        release = job["release"]
        if not release:
            continue

        project = projects[job["project_id"]]
        environment = job["environment"]
        date = job["event"].datetime

        release_env_tags: MutableTags = {}
        ReleaseEnvironment.get_or_create(
            project=project,
            release=release,
            environment=environment,
            datetime=date,
            metrics_tags=release_env_tags,
        )
        _record_resolve_model("releaseenvironment", release_env_tags)

        release_project_env_tags: MutableTags = {}
        ReleaseProjectEnvironment.get_or_create(
            project=project,
            release=release,
            environment=environment,
            datetime=date,
            metrics_tags=release_project_env_tags,
        )
        _record_resolve_model("releaseprojectenvironment", release_project_env_tags)


def _increment_release_associated_counts_many(
    jobs: Sequence[Job], projects: ProjectsMapping
) -> None:
    for job in jobs:
        _increment_release_associated_counts(
            projects[job["project_id"]], job["environment"], job["release"], job["groups"]
        )


def _increment_release_associated_counts(
    project: Project,
    environment: Environment,
    release: Release | None,
    groups: Sequence[GroupInfo],
) -> None:
    if not release:
        return

    rp_new_groups = 0
    rpe_new_groups = 0
    for group_info in groups:
        if group_info.is_new:
            rp_new_groups += 1
        if group_info.is_new_group_environment:
            rpe_new_groups += 1
    if rp_new_groups:
        buffer_incr(
            ReleaseProject,
            {"new_groups": rp_new_groups},
            {"release_id": release.id, "project_id": project.id},
        )
    if rpe_new_groups:
        buffer_incr(
            ReleaseProjectEnvironment,
            {"new_issues_count": rpe_new_groups},
            {
                "project_id": project.id,
                "release_id": release.id,
                "environment_id": environment.id,
            },
        )


def _get_or_create_group_release_many(jobs: Sequence[Job]) -> None:
    for job in jobs:
        _get_or_create_group_release(
            job["environment"], job["release"], job["event"], job["groups"]
        )


def _get_or_create_group_release(
    environment: Environment,
    release: Release | None,
    event: BaseEvent,
    groups: Sequence[GroupInfo],
) -> None:
    if release:
        for group_info in groups:
            resolve_tags: dict[str, str | int | float | None] = {}
            group_info.group_release = GroupRelease.get_or_create(
                group=group_info.group,
                release=release,
                environment=environment,
                datetime=event.datetime,
                metrics_tags=resolve_tags,
            )
            _record_resolve_model("grouprelease", resolve_tags)


def _nodestore_save_many(jobs: Sequence[Job], app_feature: str) -> None:
    inserted_time = datetime.now(timezone.utc).timestamp()
    for job in jobs:
        # Write the event to Nodestore
        subkeys = {}
        unprocessed_source = "inline"

        event = job["event"]
        # We only care about `unprocessed` for error events
        if event.get_event_type() not in ("transaction", "generic") and job["groups"]:
            unprocessed = job.get("unprocessed")
            # Clean up after `store.enable-inline-payloads` is 1.0 and
            # `store.disable-processing-store` is `True`
            cache_key = job.get("cache_key")
            if unprocessed is None and cache_key:
                unprocessed_source = "processing_store"
                unprocessed = event_processing_store.get(cache_key, unprocessed=True)
            if unprocessed is not None:
                subkeys["unprocessed"] = unprocessed

        job["event"].data["nodestore_insert"] = inserted_time
        job["event"].data.save(subkeys=subkeys)

        if "unprocessed" in subkeys:
            metrics.incr(
                "events.unprocessed_copy.promoted",
                tags={"source": unprocessed_source},
                sample_rate=1.0,
            )

        if app_feature:
            event_size = 0
            event_metrics = job.get("event_metrics")
            if event_metrics:
                event_size = event_metrics.get("bytes.stored.event", 0)
            record(
                resource_id=settings.COGS_EVENT_STORE_LABEL,
                app_feature=app_feature,
                amount=event_size,
                usage_type=UsageUnit.BYTES,
            )


def _eventstream_insert_many(jobs: Sequence[Job]) -> None:
    for job in jobs:
        if job["event"].project_id == settings.SENTRY_PROJECT:
            metrics.incr(
                "internal.captured.eventstream_insert",
                tags={"event_type": job["event"].data.get("type") or "null"},
            )

        # Record processing errors to analytics. Sample at 100% for orgs <30 days old
        # so new-customer cohorts are fully observable; 1% otherwise.
        processing_errors = job["data"].get("errors", [])
        event = job["event"]
        if processing_errors:
            org_age = datetime.now(timezone.utc) - event.project.organization.date_added
            sample_rate = 1.0 if org_age < timedelta(days=30) else 0.01
            if random.random() < sample_rate:
                group_id = job["groups"][0].group.id if job["groups"] else None
                for error in processing_errors:
                    try:
                        error_type = error.get("type", "unknown")
                        error_name = error.get("name")
                        error_value = error.get("value")
                        # Convert non-string values to JSON and truncate
                        if error_value is not None:
                            if not isinstance(error_value, str):
                                error_value = orjson.dumps(error_value).decode()
                            error_value = error_value[:256]
                        analytics.record(
                            EventProcessingErrorRecorded(
                                organization_id=event.project.organization_id,
                                project_id=event.project_id,
                                event_id=event.event_id,
                                group_id=group_id,
                                error_type=error_type,
                                platform=job["data"].get("platform"),
                                sample_rate=sample_rate,
                                name=error_name,
                                value=error_value,
                            )
                        )
                    except Exception:
                        logger.warning("Failed to save EventProcessingErrorRecorded", exc_info=True)

        # XXX: Temporary hack so that we keep this group info working for error issues. We'll need
        # to change the format of eventstream to be able to handle data for multiple groups
        if not job["groups"]:
            group_states: list[GroupState] | None = None
            is_new = False
            is_regression = False
            is_new_group_environment = False
        else:
            # error issues
            group_info = job["groups"][0]
            is_new = group_info.is_new
            is_regression = group_info.is_regression
            is_new_group_environment = group_info.is_new_group_environment

            # performance issues with potentially multiple groups to a transaction
            group_states = [
                {
                    "id": gi.group.id,
                    "is_new": gi.is_new,
                    "is_regression": gi.is_regression,
                    "is_new_group_environment": gi.is_new_group_environment,
                }
                for gi in job["groups"]
                if gi is not None
            ]

        # Skip running grouping for "transaction" events:
        primary_hash = (
            None if job["data"].get("type") == "transaction" else job["event"].get_primary_hash()
        )

        eventstream.backend.insert(
            event=job["event"],
            is_new=is_new,
            is_regression=is_regression,
            is_new_group_environment=is_new_group_environment,
            primary_hash=primary_hash,
            received_timestamp=job["received_timestamp"],
            # We are choosing to skip consuming the event back
            # in the eventstream if it's flagged as raw.
            # This means that we want to publish the event
            # through the event stream, but we don't care
            # about post processing and handling the commit.
            skip_consume=job.get("raw", False),
            group_states=group_states,
        )


def _track_outcome_accepted_many(jobs: Sequence[Job]) -> None:
    for job in jobs:
        event = job["event"]

        outcome_aggregator.track_outcome_aggregated(
            org_id=event.project.organization_id,
            project_id=job["project_id"],
            key_id=job["key_id"],
            outcome=Outcome.ACCEPTED,
            reason=None,
            timestamp=to_datetime(job["start_time"]),
            category=job["category"],
            quantity=1,
        )


def _get_event_instance(data: MutableMapping[str, Any], project_id: int) -> Event:
    return eventstore.backend.create_event(
        project_id=project_id,
        event_id=data["event_id"],
        group_id=None,
        data=EventDict(data, skip_renormalization=True),
    )


def _get_event_user(project: Project, data: Mapping[str, Any]) -> EventUser | None:
    with metrics.timer("event_manager.get_event_user") as metrics_tags:
        return _get_event_user_impl(project, data, metrics_tags)


def _get_event_user_impl(
    project: Project, data: Mapping[str, Any], metrics_tags: MutableTags
) -> EventUser | None:
    user_data = data.get("user")
    if not user_data:
        metrics_tags["event_has_user"] = "false"
        return None

    metrics_tags["event_has_user"] = "true"

    ip_address = user_data.get("ip_address")

    if ip_address:
        try:
            ipaddress.ip_address(str(ip_address))
        except ValueError:
            ip_address = None

    euser = EventUser(
        project_id=project.id,
        user_ident=user_data.get("id"),
        email=user_data.get("email"),
        username=user_data.get("username"),
        ip_address=ip_address,
        name=user_data.get("name"),
    )

    return euser


def get_event_type(data: Mapping[str, Any]) -> EventType:
    return eventtypes.get(data.get("type", "default"))()


EventMetadata = dict[str, Any]


def materialize_metadata(
    data: Mapping[str, Any], event_type: EventType, event_metadata: dict[str, Any]
) -> EventMetadata:
    """Returns the materialized metadata to be merged with group or
    event data.  This currently produces the keys `type`, `culprit`,
    `metadata`, `title` and `location`.
    """

    # XXX(markus): Ideally this wouldn't take data or event_type, and instead
    # calculate culprit + type from event_metadata

    # Don't clobber existing metadata
    try:
        event_metadata.update(data.get("metadata", {}))
    except TypeError:
        # On a small handful of occasions, the line above has errored with `TypeError: 'NoneType'
        # object is not iterable`, even though it's clear from looking at the local variable values
        # in the event in Sentry that this shouldn't be possible.
        logger.exception(
            "Non-None being read as None",
            extra={
                "data is None": data is None,
                "event_metadata is None": event_metadata is None,
                "data.get": data.get,
                "event_metadata.update": event_metadata.update,
                "data.get('metadata', {})": data.get("metadata", {}),
            },
        )

    return {
        "type": event_type.key,
        "culprit": get_culprit(data),
        "metadata": event_metadata,
        "title": event_type.get_title(event_metadata),
        "location": event_type.get_location(event_metadata),
    }


def get_culprit(data: Mapping[str, Any]) -> str:
    """Helper to calculate the default culprit"""
    return str(
        force_str(data.get("culprit") or data.get("transaction") or generate_culprit(data) or "")
    )


@traces.trace
def assign_event_to_group(
    event: Event,
    job: Job,
    metric_tags: MutableTags,
) -> GroupInfo | None:
    project = event.project
    secondary = NULL_GROUPHASH_INFO

    # Try looking for an existing group using the current grouping config
    primary = get_hashes_and_grouphashes(job, run_primary_grouping, metric_tags)

    # If we've found one, great. No need to do any more calculations
    if primary.existing_grouphash:
        group_info = handle_existing_grouphash(job, primary.existing_grouphash, primary.grouphashes)
        result = "found_primary"
        maybe_send_seer_for_new_model_training(event, primary.existing_grouphash, primary.variants)
    # If we haven't, try again using the secondary config. (If there is no secondary config, or
    # we're out of the transition period, we'll get back the empty `NULL_GROUPHASH_INFO`.)
    else:
        secondary = get_hashes_and_grouphashes(job, maybe_run_secondary_grouping, metric_tags)
        all_grouphashes = primary.grouphashes + secondary.grouphashes

        if secondary.existing_grouphash:
            group_info = handle_existing_grouphash(
                job, secondary.existing_grouphash, all_grouphashes
            )
            result = "found_secondary"
            maybe_send_seer_for_new_model_training(
                event, secondary.existing_grouphash, secondary.variants
            )

        # If we still haven't found a group, ask Seer for a match (if enabled for the event's platform)
        else:
            seer_matched_grouphash = maybe_check_seer_for_matching_grouphash(
                event, primary.grouphashes[0], primary.variants, all_grouphashes
            )

            if seer_matched_grouphash:
                group_info = handle_existing_grouphash(job, seer_matched_grouphash, all_grouphashes)
            # If we *still* haven't found a group into which to put the event, create a new group
            else:
                group_info = create_group_with_grouphashes(job, all_grouphashes)
            result = "no_match"

    # From here on out, we're just doing housekeeping

    record_hash_calculation_metrics(
        project, primary.config, primary.hashes, secondary.config, secondary.hashes, result
    )

    # Now that we've used the current and possibly secondary grouping config(s) to calculate the
    # hashes, we're free to perform a config update if needed. Future events will use the new
    # config, but will also be grandfathered into the current config for a set period, so as not to
    # erroneously create new groups.
    update_or_set_grouping_config_if_needed(project, "ingest")

    # The only way there won't be group info is we matched to a performance, cron, replay, or
    # other-non-error-type group because of a hash collision - exceedingly unlikely, and not
    # something we've ever observed, but theoretically possible.
    if group_info:
        event.group = group_info.group
    job["groups"] = [group_info]

    return group_info


@traces.trace
def get_hashes_and_grouphashes(
    job: Job,
    hash_calculation_function: Callable[
        [Project, Job, MutableTags],
        tuple[GroupingConfig, list[str], dict[str, BaseVariant]],
    ],
    metric_tags: MutableTags,
) -> GroupHashInfo:
    """
    Calculate hashes for the job's event, create corresponding `GroupHash` entries if they don't yet
    exist, and determine if there's an existing group associated with any of the hashes.

    If the callback determines that it doesn't need to run its calculations (as may be the case with
    secondary grouping), this will return an empty list of grouphashes (so iteration won't break)
    and Nones for everything else.
    """
    event = job["event"]
    project = event.project

    # These will come back as Nones if the calculation decides it doesn't need to run
    grouping_config, hashes, variants = hash_calculation_function(project, job, metric_tags)

    if hashes:
        grouphashes = get_or_create_grouphashes(
            event, project, variants, hashes, grouping_config["id"]
        )

        existing_grouphash = find_grouphash_with_group(grouphashes)

        return GroupHashInfo(grouping_config, variants, hashes, grouphashes, existing_grouphash)
    else:
        return NULL_GROUPHASH_INFO


@traces.trace
def handle_existing_grouphash(
    job: Job,
    existing_grouphash: GroupHash,
    all_grouphashes: list[GroupHash],
) -> GroupInfo | None:
    """
    Handle the case where an incoming event matches an existing group, by assigning the event to the
    group, updating the group metadata with data from the event, and linking any newly-calculated
    grouphashes to the group.
    """

    # There is a race condition here where two processes could "steal"
    # hashes from each other. In practice this should not be user-visible
    # as group creation is synchronized, meaning the only way hashes could
    # jump between groups is if there were two processes that:
    #
    # 1) have BOTH found an existing group
    #    (otherwise at least one of them would be in the group creation
    #    codepath which has transaction isolation/acquires row locks)
    # 2) AND are looking at the same set, or an overlapping set of hashes
    #    (otherwise they would not operate on the same rows)
    # 3) yet somehow also retrieve different groups here
    #    (otherwise the update would not change anything)
    #
    # We think this is a very unlikely situation. A previous version of
    # this function had races around group creation which made this race
    # more user visible. For more context, see 84c6f75a and d0e22787, as
    # well as GH-5085.
    group = Group.objects.get_from_cache(id=existing_grouphash.group_id, use_replica=False)

    # As far as we know this has never happened, but in theory at least, the error event hashing
    # algorithm and other event hashing algorithms could come up with the same hash value in the
    # same project and our hash could have matched to a non-error group. Just to be safe, we make
    # sure that's not the case before proceeding.
    if is_non_error_type_group(group):
        return None

    # There may still be hashes that we did not use to find an existing
    # group. A classic example is when grouping makes changes to the
    # app-hash (changes to in_app logic), but the system hash stays
    # stable and is used to find an existing group. Associate any new
    # hashes with the group such that event saving continues to be
    # resilient against grouping algorithm changes.
    add_group_id_to_grouphashes(group, all_grouphashes)

    is_regression = _process_existing_aggregate(
        group=group,
        event=job["event"],
        incoming_group_values=_get_group_processing_kwargs(job),
        release=job["release"],
    )

    # Ensure the group has a DetectorGroup association for existing groups
    ensure_association_with_detector(group)

    return GroupInfo(group=group, is_new=False, is_regression=is_regression)


def create_group_with_grouphashes(job: Job, grouphashes: list[GroupHash]) -> GroupInfo | None:
    """
    Create a group from the data in `job` and link it to the given grouphashes.

    In very rare circumstances, we can end up in a race condition with another process trying to
    create the same group. If the current process loses the race, this function will update the
    group the other process just created, rather than creating a group itself.
    """
    event = job["event"]
    project = event.project

    # If the load-shed killswitch is enabled, this will raise a `HashDiscarded` error to pop us out
    # of this function all the way back to `save_error_events`, preventing group creation
    check_for_group_creation_load_shed(project, event)

    # Reserve the short id before opening the group creation transaction. Incrementing the project
    # counter can fall back to an upsert on the `sentry_projectcounter` row, and if that happens
    # inside the transaction below, the row lock is held until the whole group creation commits
    # (including slow work like the severity call), which makes concurrent group creations in the
    # same project hit the counter's statement timeout. If we end up losing the race below, the
    # reserved short id is simply skipped, which is acceptable.
    short_id = _get_next_short_id(project)

    with (
        traces.start_span(
            name="event_manager.create_group_transaction",
            attributes={"sentry.op": "event_manager.create_group_transaction"},
        ) as span,
        metrics.timer("event_manager.create_group_transaction") as metrics_timer_tags,
        transaction.atomic(router.db_for_write(GroupHash)),
    ):
        # These values will get overridden with whatever happens inside the lock if we do manage to
        # acquire it, so it should only end up with `wait-for-lock` if we don't
        span.set_attribute("outcome", "wait_for_lock")
        metrics_timer_tags["outcome"] = "wait_for_lock"

        # If we're in this branch, we checked our grouphashes and didn't find one with a group
        # attached. We thus want to create a new group, but we need to guard against another
        # event with the same hash coming in before we're done here and also thinking it needs
        # to create a new group. To prevent this, we're using double-checked locking
        # (https://en.wikipedia.org/wiki/Double-checked_locking).

        # First, try to lock the relevant rows in the `GroupHash` table. If another (identically
        # hashed) event is also in the process of creating a group and has grabbed the lock
        # before us, we'll block here until it's done. If not, we've now got the lock and other
        # identically-hashed events will have to wait for us.
        grouphashes = list(
            GroupHash.objects.filter(
                id__in=[h.id for h in grouphashes],
            ).select_for_update()
        )

        # Now check again to see if any of our grouphashes have a group. In the first race
        # condition scenario above, we'll have been blocked long enough for the other event to
        # have created the group and updated our grouphashes with a group id, which means this
        # time, we'll find something.
        existing_grouphash = find_grouphash_with_group(grouphashes)

        # If we still haven't found a matching grouphash, we're now safe to go ahead and create
        # the group.
        if existing_grouphash is None:
            span.set_attribute("outcome", "new_group")
            metrics_timer_tags["outcome"] = "new_group"
            record_new_group_metrics(event)

            group = _create_group(
                project, event, short_id=short_id, **_get_group_processing_kwargs(job)
            )
            associate_new_group_with_detector(group)
            add_group_id_to_grouphashes(group, grouphashes)

            return GroupInfo(group=group, is_new=True, is_regression=False)

    # On the other hand, if we did in fact end up on the losing end of a race condition, treat this
    # the same way we would if we'd found a grouphash to begin with (and never landed in this
    # function at all). We do this after the transaction ends, so that the row locks are released
    # and so that the Redis buffer call in `handle_existing_grouphash` does not run inside the
    # transaction.
    # TODO: should we be setting tags here, too?
    return handle_existing_grouphash(job, existing_grouphash, grouphashes)


def _create_group(
    project: Project,
    event: Event,
    *,
    first_release: Release | None = None,
    short_id: int | None = None,
    **group_creation_kwargs: Any,
) -> Group:
    if short_id is None:
        short_id = _get_next_short_id(project)

    # it's possible the release was deleted between
    # when we queried for the release and now, so
    # make sure it still exists
    group_creation_kwargs["first_release_id"] = (
        Release.objects.filter(id=first_release.id).values_list("id", flat=True).get_or_none()
        if first_release
        else None
    )
    group_creation_kwargs["substatus"] = GroupSubStatus.NEW

    group_data = group_creation_kwargs.pop("data", {})

    # add sdk tag to metadata
    group_data.setdefault("metadata", {}).update(sdk_metadata_from_event(event))

    # add severity to metadata for alert filtering
    severity: Mapping[str, Any] = {}
    try:
        group_type = group_creation_kwargs.get("type", None)
        severity = _get_severity_metadata_for_group(event, project.id, group_type)
        group_data["metadata"].update(severity)
    except Exception as e:
        logger.exception(
            "Failed to get severity metadata for group",
            repr(e),
            extra={"event_id": event.event_id},
        )

    # the kwargs only include priority for non-error issue platform events, which takes precedence.
    priority = group_creation_kwargs.get("priority", None)
    if priority is None:
        priority = _get_priority_for_group(severity, group_creation_kwargs)

    group_creation_kwargs["priority"] = priority
    group_data["metadata"]["initial_priority"] = priority
    group_creation_kwargs["data"] = group_data

    # Set initial times_seen
    group_creation_kwargs["times_seen"] = 1

    # If the project is in the allowlist, use the client sample rate to weight the times_seen
    if project.id in options.get("issues.client_error_sampling.project_allowlist"):
        group_creation_kwargs["times_seen"] = _get_error_weighted_times_seen(event)

    try:
        with transaction.atomic(router.db_for_write(Group)):
            # This is the 99.999% path. The rest of the function is all to handle a very rare and
            # very confounding bug which keeps projects from creating new groups.
            group = Group.objects.create(
                project=project,
                short_id=short_id,
                **group_creation_kwargs,
            )

    # Attempt to handle The Mysterious Case of the Stuck Project Counter
    except IntegrityError as err:
        if not _is_stuck_counter_error(err, project, short_id):
            raise

        # Note: There is a potential race condition here, if two events simultaneously try to fix
        # the counter. Our hunch is that the only effect of that would be to over-increment, which
        # shouldn't cause any problems. Nonetheless, if we run into trouble with this workaround,
        # that's one thing to further investigate.
        new_short_id = _handle_stuck_project_counter(project, short_id)

        # Now that we've theoretically unstuck the counter, try again to create the group
        try:
            with transaction.atomic(router.db_for_write(Group)):
                group = Group.objects.create(
                    project=project,
                    short_id=new_short_id,
                    **group_creation_kwargs,
                )

        except Exception:
            # Maybe the stuck counter was hiding some other error
            logger.exception("Error after unsticking project counter")
            raise

    create_open_period(group=group, start_time=group.first_seen, event_id=event.event_id)

    if not options.get("issues.action_log.first_seen_on_create.killswitch"):
        # Group creation is on the ingest hot path, so leave the outbox for the periodic
        # drain rather than flushing on commit.
        with outbox_context(flush=False):
            publish_action(
                FirstSeenAction(first_seen=group.first_seen),
                source=ActionSource.SYSTEM,
                group_id=group.id,
                project=project,
                idempotency_key=first_seen_idempotency_key(group.id),
            )

    return group


def _get_error_weighted_times_seen(event: BaseEvent) -> int:
    if event.get_event_type() in ("error", "default"):
        error_sample_rate = event.data.get("sample_rate")
        if error_sample_rate is not None and error_sample_rate > 0:
            return int(1 / error_sample_rate)
    return 1


def _is_stuck_counter_error(err: Exception, project: Project, short_id: int) -> bool:
    """Decide if this is `UniqueViolation` error on the `Group` table's project and short id values."""

    return isinstance(err.__cause__, psycopg2.errors.UniqueViolation) and any(
        s in err.args[0]
        for s in (
            f"Key (project_id, short_id)=({project.id}, {short_id}) already exists.",
            'duplicate key value violates unique constraint "sentry_groupedmessage_project_id_short_id',
        )
    )


def _handle_stuck_project_counter(project: Project, current_short_id: int) -> int:
    """
    Sometimes, for reasons unknown, a project's `Counter` value falls behind its latest group `short_id` value.
    When that happens, that incorrect counter value leads us to try to create groups with `short_id`s which
    are already taken.

    This handles that case by updating the counter's value to the latest group `short_id`, and then returns
    the new value.
    """
    new_short_id = current_short_id

    # Ordinarily running max on this many rows would be prohibitively expensive, but a) this is
    # a very rare case (< 20 ever that we know of), and b) project and short id are indexed
    # together in order to enforce the unique constraint which got us here in the first place,
    # so it's faster than it otherwise might be. We can time it just in case, though.
    with metrics.timer("stuck_project.max_short_id_query"):
        max_short_id_for_project = Group.objects.filter(project_id=project.id).aggregate(
            Max("short_id")
        )["short_id__max"]

    # Add 1 because we're trying to mimic a value which would already have been incremented
    correct_value = max_short_id_for_project + 1

    if current_short_id < correct_value:
        difference = correct_value - current_short_id
        # `_get_next_short_id` corrects the `Counter` value before it returns the new short_id
        new_short_id = _get_next_short_id(project, delta=difference)

        logger.info(
            "Fixed stuck counter value.", extra={"project": project.id, "difference": difference}
        )
        metrics.incr(
            "stuck_project.fixed_counter", tags={"difference": difference}, sample_rate=1.0
        )

    return new_short_id


def _get_next_short_id(project: Project, delta: int = 1) -> int:
    try:
        short_id = project.next_short_id(delta=delta)
    except OperationalError:
        metrics.incr("next_short_id.timeout")
        sentry_sdk.capture_message("short_id.timeout")
        raise HashDiscarded("Timeout when getting next_short_id", reason="timeout")

    return short_id


def _handle_regression(
    group: Group,
    event: BaseEvent,
    release: Release | None,
    incoming_group_values: Mapping[str, Any] | None = None,
) -> bool | None:
    if not group.is_resolved():
        return None

    # we only mark it as a regression if the event's release is newer than
    # the release which we originally marked this as resolved
    elif GroupResolution.has_resolution(group, release):
        return None

    elif has_pending_commit_resolution(group):
        return None

    # we now think its a regression, rely on the database to validate that
    # no one beat us to this
    date = max(event.datetime, group.last_seen)
    is_regression = bool(
        Group.objects.filter(
            id=group.id,
            # ensure we can't update things if the status has been set to
            # ignored
            status=GroupStatus.RESOLVED,
        )
        .exclude(
            # add to the regression window to account for races here
            active_at__gte=date - timedelta(seconds=5)
        )
        .update(
            active_at=date,
            last_seen=date,
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
        )
    )

    group.active_at = date
    group.status = GroupStatus.UNRESOLVED
    group.substatus = GroupSubStatus.REGRESSED
    # groups may have been updated already from a separate event that groups to the same group
    # only fire these signals the first time the row was actually updated
    if is_regression:
        issue_unresolved.send_robust(
            project=group.project,
            user=None,
            group=group,
            transition_type="automatic",
            sender="handle_regression",
        )

    follows_semver = False
    resolved_in_activity = None
    if is_regression and release:
        resolution = None

        # resolutions are only valid if the state of the group is still
        # resolved -- if it were to change the resolution should get removed
        try:
            resolution = GroupResolution.objects.get(group=group)
        except GroupResolution.DoesNotExist:
            affected = False
        else:
            cursor = connection.cursor()
            # delete() API does not return affected rows
            cursor.execute("DELETE FROM sentry_groupresolution WHERE id = %s", [resolution.id])
            affected = cursor.rowcount > 0

        if affected and resolution:
            # if we had to remove the GroupResolution (i.e. we beat the
            # the queue to handling this) then we need to also record
            # the corresponding event
            try:
                resolved_in_activity = Activity.objects.filter(
                    group=group,
                    type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
                    ident=resolution.id,
                ).order_by("-datetime")[0]
            except IndexError:
                # XXX: handle missing data, as its not overly important
                pass
            else:
                try:
                    # We should only update last activity version prior to the regression in the
                    # case where we have "Resolved in upcoming release" i.e. version == ""
                    # We also should not override the `data` attribute here because it might have
                    # a `current_release_version` for semver releases and we wouldn't want to
                    # lose that
                    if resolved_in_activity.data["version"] == "":
                        resolved_in_activity.update(
                            data={**resolved_in_activity.data, "version": release.version}
                        )
                except KeyError:
                    # Safeguard in case there is no "version" key. However, should not happen
                    resolved_in_activity.update(data={"version": release.version})

            # Record how we compared the two releases
            follows_semver = follows_semver_versioning_scheme(
                project_id=group.project.id,
                org_id=group.organization.id,
                release_version=release.version,
            )

    if is_regression:
        activity_data: dict[str, Any] = {
            "event_id": event.event_id,
            "version": release.version if release else "",
        }
        if incoming_group_values:
            event_data = incoming_group_values.get("data", {})
            activity_data["event_metadata"] = event_data.get("metadata", {})
            activity_data["event_title"] = event_data.get("title", "")
            activity_data["event_type"] = event_data.get("type", "default")
        if resolved_in_activity and release:
            activity_data.update(
                {
                    "follows_semver": follows_semver,
                    "resolved_in_version": resolved_in_activity.data.get(
                        "version", release.version
                    ),
                }
            )

        activity = Activity.objects.create_group_activity(
            group,
            ActivityType.SET_REGRESSION,
            data=activity_data,
        )
        record_group_history(group, GroupHistoryStatus.REGRESSED, actor=None, release=release)

        kick_off_status_syncs.apply_async(
            kwargs={"project_id": group.project_id, "group_id": group.id}
        )
        create_open_period(group, activity.datetime, event.event_id)

    return is_regression


def _is_placeholder_title(title: str | None) -> bool:
    return title in PLACEHOLDER_EVENT_TITLES


def _is_real_title(title: str | None) -> bool:
    return bool(title) and title not in PLACEHOLDER_EVENT_TITLES


def _get_updated_group_title(
    existing_container: Mapping[str, str | None],
    incoming_container: Mapping[str, str | None],
) -> str | None:
    """
    Given either `group.data` or `group.data["metadata"]`, in both existing and incoming forms, pick
    the correct title to use when updating the group. Uses the incoming title (or `None` if there
    isn't one) except in  the case where a placeholder title (`<unlabeled event>`, `<untitled>`,
    etc) would be replacing a non-placeholder title (either `None` or a real title).

    This stems from an incident during which we were interpreting error events as default-type
    events and thereby overwriting good titles with placeholder ones and inserting placeholder
    titles where there shouldn't have been a title at all. (The second case matters because
    default-type and error-type events differ in where they include a `title` attribute, and we
    count on the lack of a `title` attribute in certain cases as well as the presence of one.) This
    prevents that from happening in the future and will delete errant placeholder titles by
    overwriting them with `None`.
    """

    existing_title = existing_container.get("title")
    incoming_title = incoming_container.get("title")

    return (
        incoming_title
        # Real titles beat both placeholder and non-existent titles
        if (
            _is_real_title(incoming_title)
            or
            # Conversely, placeholder titles lose to both real titles and lack of a title (the
            # latter in order to fix the regression caused by error events being interpreted as
            # default-type events)
            _is_placeholder_title(existing_title)
        )
        else existing_title
    )


def _process_existing_aggregate(
    group: Group,
    event: BaseEvent,
    incoming_group_values: Mapping[str, Any],
    release: Release | None,
) -> bool:
    last_seen = max(event.datetime, group.last_seen)
    updated_group_values: dict[str, Any] = {"last_seen": last_seen}
    # Unclear why this is necessary, given that it's also in `updated_group_values`, but removing
    # it causes unrelated tests to fail. Hard to say if that's the tests or the removal, though.
    group.last_seen = updated_group_values["last_seen"]

    if (
        event.search_message
        and event.search_message != group.message
        and not _is_placeholder_title(event.search_message)
        and event.get_event_type() != TransactionEvent.key
    ):
        updated_group_values["message"] = event.search_message
    if group.level != incoming_group_values["level"]:
        updated_group_values["level"] = incoming_group_values["level"]
    if group.culprit != incoming_group_values["culprit"]:
        updated_group_values["culprit"] = incoming_group_values["culprit"]

    # If the new event has a timestamp earlier than our current `fist_seen` value (which can happen,
    # for example because of misaligned internal clocks on two different host machines or because of
    # race conditions) then we want to use the current event's time
    if group.first_seen > event.datetime:
        updated_group_values["first_seen"] = event.datetime

    with action_context_scope(source=ActionSource.SYSTEM, actor=SYSTEM_ACTOR):
        is_regression = _handle_regression(group, event, release, incoming_group_values)

    existing_data = group.data
    existing_metadata = group.data.get("metadata", {})

    incoming_data = incoming_group_values["data"]
    incoming_metadata = incoming_group_values["data"].get("metadata", {})

    # Merge old and new data/metadata, keeping the existing title if the incoming title is a
    # placeholder (`<unlabeled event`, `<untitled>`, etc.) and the existing one isn't. See
    # `_get_updated_group_title` docstring.
    updated_group_values["data"] = {
        **existing_data,
        **incoming_data,
        "title": _get_updated_group_title(existing_data, incoming_data),
    }
    updated_group_values["data"]["metadata"] = {
        **existing_metadata,
        **incoming_metadata,
        "title": _get_updated_group_title(existing_metadata, incoming_metadata),
    }
    initial_priority = updated_group_values["data"]["metadata"].get("initial_priority")
    if initial_priority is not None:
        # cast to an int, as we don't want to pickle enums into task args.
        updated_group_values["data"]["metadata"]["initial_priority"] = int(initial_priority)

    # We pass `times_seen` separately from all of the other columns so that `buffer_inr` knows to
    # increment rather than overwrite the existing value
    times_seen = 1
    if group.project_id in options.get("issues.client_error_sampling.project_allowlist"):
        times_seen = _get_error_weighted_times_seen(event)

    buffer_incr(Group, {"times_seen": times_seen}, {"id": group.id}, updated_group_values)

    return bool(is_regression)


severity_connection_pool = connection_from_url(
    settings.SEER_SUMMARIZATION_URL,
    retries=settings.SEER_SEVERITY_RETRIES,
    timeout=settings.SEER_SEVERITY_TIMEOUT,
)


class SeverityScoreRequest(TypedDict):
    message: str
    has_stacktrace: int
    handled: bool | None
    org_id: int
    project_id: int
    trigger_timeout: NotRequired[bool]
    trigger_error: NotRequired[bool]


def make_severity_score_request(
    body: SeverityScoreRequest,
    connection_pool: HTTPConnectionPool | None = None,
    timeout: int | float | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    payload: SeverityScoreRequest = {**body}
    if options.get("processing.severity-backlog-test.timeout"):
        payload["trigger_timeout"] = True
    if options.get("processing.severity-backlog-test.error"):
        payload["trigger_error"] = True
    return make_signed_seer_api_request(
        connection_pool or severity_connection_pool,
        "/v0/issues/severity-score",
        body=orjson.dumps(payload),
        timeout=timeout,
        viewer_context=viewer_context,
    )


def _get_severity_metadata_for_group(
    event: Event, project_id: int, group_type: int | None
) -> Mapping[str, Any]:
    """
    Returns severity metadata for an event if all of the following are true
    - the feature flag is enabled
    - the event platform supports severity
    - the event group type is an error

    Returns {} if conditions aren't met or on exception.
    """
    PLATFORMS_WITH_PRIORITY_ALERTS = ["python", "javascript"]

    if killswitch_matches_context(
        "issues.severity.skip-seer-requests", {"project_id": event.project_id}
    ):
        logger.warning(
            "get_severity_metadata_for_group.seer_killswitch_enabled",
            extra={"event_id": event.event_id, "project_id": project_id},
        )
        metrics.incr("issues.severity.seer_killswitch_enabled")
        return {}

    seer_based_priority_enabled = features.has(
        "organizations:seer-based-priority", event.project.organization, actor=None
    )
    if not seer_based_priority_enabled:
        return {}

    feature_enabled = features.has("projects:first-event-severity-calculation", event.project)
    if not feature_enabled:
        return {}

    is_supported_platform = (
        any(event.platform.startswith(platform) for platform in PLATFORMS_WITH_PRIORITY_ALERTS)
        if event.platform
        else False
    )
    if not is_supported_platform:
        return {}

    is_error_group = group_type == ErrorGroupType.type_id if group_type else True
    if not is_error_group:
        return {}

    passthrough_data = options.get(
        "issues.severity.seer-circuit-breaker-passthrough-limit",
        CircuitBreakerPassthrough(limit=1, window=10),
    )
    if circuit_breaker_activated("sentry.seer.severity", passthrough_data=passthrough_data):
        logger.warning(
            "get_severity_metadata_for_group.circuit_breaker_activated",
            extra={"event_id": event.event_id, "project_id": project_id},
        )
        return {}

    from sentry import ratelimits as ratelimiter

    ratelimit = options.get("issues.severity.seer-global-rate-limit")
    # This is temporary until we update the option values to be a dict
    if "limit" not in ratelimit or "window" not in ratelimit:
        return {}

    if ratelimiter.backend.is_limited(
        "seer:severity-calculation:global-limit",
        limit=ratelimit["limit"],
        window=ratelimit["window"],
    ):
        logger.warning(
            "get_severity_metadata_for_group.rate_limited_globally",
            extra={"event_id": event.event_id, "project_id": project_id},
        )
        metrics.incr("issues.severity.rate_limited_globally")
        return {}

    ratelimit = options.get("issues.severity.seer-project-rate-limit")
    # This is temporary until we update the option values to be a dict
    if "limit" not in ratelimit or "window" not in ratelimit:
        return {}

    if ratelimiter.backend.is_limited(
        f"seer:severity-calculation:{project_id}",
        limit=ratelimit["limit"],
        window=ratelimit["window"],
    ):
        logger.warning(
            "get_severity_metadata_for_group.rate_limited_for_project",
            extra={"event_id": event.event_id, "project_id": project_id},
        )
        metrics.incr("issues.severity.rate_limited_for_project", tags={"project_id": project_id})
        return {}

    try:
        severity, reason = _get_severity_score(event)

        return {
            "severity": severity,
            "severity_reason": reason,
        }
    except Exception as e:
        logger.warning("Failed to calculate severity score for group", repr(e))
        update_severity_error_count()
        metrics.incr("issues.severity.error")
        return {}


def _get_priority_for_group(severity: Mapping[str, Any], kwargs: Mapping[str, Any]) -> int:
    """
    Returns priority for an event based on severity score and log level.
    """
    try:
        level = kwargs.get("level", None)
        severity_score = severity.get("severity", None)

        if level in [logging.INFO, logging.DEBUG]:
            return PriorityLevel.LOW

        elif level == logging.FATAL:
            return PriorityLevel.HIGH

        elif level == logging.WARNING:
            if severity_score is None or severity_score < HIGH_SEVERITY_THRESHOLD:
                return PriorityLevel.MEDIUM

            return PriorityLevel.HIGH  # severity_score >= HIGH_SEVERITY_THRESHOLD
        elif level == logging.ERROR:
            if severity_score is None or severity_score >= HIGH_SEVERITY_THRESHOLD:
                return PriorityLevel.HIGH

            return PriorityLevel.MEDIUM  # severity_score < HIGH_SEVERITY_THRESHOLD

        logger.warning("Unknown log level %s or severity score %s", level, severity_score)
        return PriorityLevel.MEDIUM
    except Exception as e:
        logger.exception(
            "Failed to calculate priority for group",
            repr(e),
            extra={
                "severity": severity,
                "kwargs": kwargs,
            },
        )

        return PriorityLevel.MEDIUM


def update_severity_error_count(reset: bool = False) -> None:
    timeout = 60 * 60  # 1 hour
    if reset:
        cache.set(SEER_ERROR_COUNT_KEY, 0, timeout=timeout)
        return

    try:
        cache.incr(SEER_ERROR_COUNT_KEY)
        cache.touch(SEER_ERROR_COUNT_KEY, timeout=timeout)
    except ValueError:
        cache.set(SEER_ERROR_COUNT_KEY, 1, timeout=timeout)


def _get_severity_score(event: Event) -> tuple[float, str]:
    # Short circuit the severity value if we know the event is fatal or info/debug
    level_value = parse_log_level(str(event.data.get("level", "error")))
    if level_value == logging.FATAL:
        return 1.0, "log_level_fatal"
    if level_value is not None and level_value <= logging.INFO:
        return 0.0, "log_level_info"

    op = "event_manager._get_severity_score"
    logger_data = {"event_id": event.data["event_id"], "op": op}
    severity = 1.0
    reason = None

    event_type = get_event_type(event.data)
    metadata = event_type.get_metadata(event.data)

    exception_type = metadata.get("type")
    exception_value = metadata.get("value")

    if exception_type:
        title = exception_type
        if exception_value:
            title += f": {exception_value}"

        # We truncate the title to 128 characters as any more than that is unlikely to be helpful
        # and would slow down the model.
        title = trim(title, 128)
    else:
        # Fall back to using just the title for events without an exception.
        title = event.title

    # If all we have is `<unlabeled event>` (or one of its equally unhelpful friends), bail
    if title in PLACEHOLDER_EVENT_TITLES:
        logger_data.update({"event_type": event_type.key, "title": title})
        logger.warning(
            "Unable to get severity score because of unusable `message` value '%s'",
            title,
            extra=logger_data,
        )
        return 0.0, "bad_title"

    payload: SeverityScoreRequest = {
        "message": title,
        "has_stacktrace": int(has_stacktrace(event.data)),
        "handled": is_handled(event.data),
        "org_id": event.project.organization_id,
        "project_id": event.project_id,
    }

    logger_data["payload"] = payload

    with traces.start_span(name=op, attributes=({"sentry.op": op})):
        try:
            with metrics.timer(op):
                timeout = options.get(
                    "issues.severity.seer-timeout",
                    settings.SEER_SEVERITY_TIMEOUT,
                )
                viewer_context = SeerViewerContext(organization_id=event.project.organization_id)
                response = make_severity_score_request(
                    payload,
                    connection_pool=severity_connection_pool,
                    timeout=timeout,
                    viewer_context=viewer_context,
                )
                severity = orjson.loads(response.data).get("severity")
                reason = "ml"
        except MaxRetryError:
            reason = "microservice_max_retry"
            update_severity_error_count()
            metrics.incr("issues.severity.error", tags={"reason": "max_retries"})
            logger.exception("Seer severity microservice max retries exceeded")
        except TimeoutError:
            reason = "microservice_timeout"
            update_severity_error_count()
            metrics.incr("issues.severity.error", tags={"reason": "timeout"})
            logger.exception("Seer severity microservice timeout")
        except Exception:
            reason = "microservice_error"
            update_severity_error_count()
            metrics.incr("issues.severity.error", tags={"reason": "unknown"})
            logger.exception("Seer severity microservice error")
            sentry_sdk.capture_exception()
        else:
            update_severity_error_count(reset=True)

    return severity, reason


Attachment = CachedAttachment


@traces.trace
def discard_event(job: Job, attachments: Sequence[Attachment]) -> None:
    """
    Refunds consumed quotas for an event and its attachments.

    For the event and each dropped attachment, an outcome
    FILTERED(discarded-hash) is emitted.

    :param job:         The job context container.
    :param attachments: The full list of attachments to filter.
    """

    project = job["event"].project

    quotas.backend.refund(
        project,
        key=job["project_key"],
        timestamp=job["start_time"],
        category=job["category"],
        quantity=1,
    )

    track_outcome(
        org_id=project.organization_id,
        project_id=job["project_id"],
        key_id=job["key_id"],
        outcome=Outcome.FILTERED,
        reason=FilterStatKeys.DISCARDED_HASH,
        timestamp=to_datetime(job["start_time"]),
        event_id=job["event"].event_id,
        category=job["category"],
    )

    attachment_quantity = 0
    for attachment in attachments:
        # Quotas are counted with at least ``1`` for attachments.
        attachment_quantity += attachment.size or 1

        track_outcome(
            org_id=project.organization_id,
            project_id=job["project_id"],
            key_id=job["key_id"],
            outcome=Outcome.FILTERED,
            reason=FilterStatKeys.DISCARDED_HASH,
            timestamp=to_datetime(job["start_time"]),
            event_id=job["event"].event_id,
            category=DataCategory.ATTACHMENT,
            quantity=attachment.size,
        )

    if attachment_quantity:
        quotas.backend.refund(
            project,
            key=job["project_key"],
            timestamp=job["start_time"],
            category=DataCategory.ATTACHMENT,
            quantity=attachment_quantity,
        )

    metrics.incr(
        "events.discarded",
        skip_internal=True,
        tags={
            "platform": job["platform"],
            "sdk": normalized_sdk_tag_from_event(job["event"].data),
        },
    )


@traces.trace
def filter_attachments_for_group(attachments: list[Attachment], job: Job) -> list[Attachment]:
    """
    Removes crash reports exceeding the group-limit.

    If the project or organization is configured to limit the amount of crash
    reports per group, the number of stored crashes is limited. This requires
    `event.group` to be set.

    Emits one outcome per removed attachment.

    :param attachments: The full list of attachments to filter.
    :param job:         The job context container.
    """
    event = job["event"]
    project = event.project

    # The setting is both an organization and project setting. The project
    # setting strictly overrides the organization setting, unless set to the
    # default.
    max_crashreports = get_max_crashreports(project, allow_none=True)
    if max_crashreports is None:
        max_crashreports = get_max_crashreports(project.organization)

    # The number of crash reports is cached per group
    crashreports_key = get_crashreport_key(event.group_id)

    # Only fetch the number of stored crash reports if there is a crash report
    # in the list of attachments. Otherwise, we won't require this number.
    if any(attachment.type in CRASH_REPORT_TYPES for attachment in attachments):
        cached_reports = get_stored_crashreports(crashreports_key, event, max_crashreports)
    else:
        cached_reports = 0
    stored_reports = cached_reports

    filtered = []
    refund_quantity = 0
    for attachment in attachments:
        # If the attachment is a crash report (e.g. minidump), we need to honor
        # the store_crash_reports setting. Otherwise, we assume that the client
        # has already verified PII and just store the attachment.
        if attachment.type in CRASH_REPORT_TYPES:
            if crashreports_exceeded(stored_reports, max_crashreports):
                # Indicate that the crash report has been removed due to a limit
                # on the maximum number of crash reports. If this flag is True,
                # it indicates that there are *other* events in the same group
                # that store a crash report. This flag will therefore *not* be
                # set if storage of crash reports is completely disabled.
                if max_crashreports > 0:
                    job["data"]["metadata"]["stripped_crash"] = True

                track_outcome(
                    org_id=event.project.organization_id,
                    project_id=job["project_id"],
                    key_id=job["key_id"],
                    outcome=Outcome.FILTERED,
                    reason=FilterStatKeys.CRASH_REPORT_LIMIT,
                    timestamp=to_datetime(job["start_time"]),
                    event_id=event.event_id,
                    category=DataCategory.ATTACHMENT,
                    quantity=attachment.size,
                )

                # Quotas are counted with at least ``1`` for attachments.
                refund_quantity += attachment.size or 1
                # this instructs the attachment to be removed from storage:
                attachment.rate_limited = True

                continue
            stored_reports += 1

        filtered.append(attachment)

    # Check if we have exceeded the stored crash reports count. If so, we
    # persist the current maximum (not the actual number!) into the cache. Next
    # time when loading from the cache, we will validate that this number has
    # not changed, or otherwise re-fetch from the database.
    if crashreports_exceeded(stored_reports, max_crashreports) and stored_reports > cached_reports:
        cache.set(crashreports_key, max_crashreports, CRASH_REPORT_TIMEOUT)

    if refund_quantity:
        quotas.backend.refund(
            project,
            key=job["project_key"],
            timestamp=job["start_time"],
            category=DataCategory.ATTACHMENT,
            quantity=refund_quantity,
        )

    return filtered


@traces.trace
def save_attachment(
    cache_key: str | None,
    attachment: Attachment,
    project: Project,
    event_id: str,
    key_id: int | None = None,
    group_id: int | None = None,
    start_time: float | None = None,
    is_pending: bool = False,
) -> None:
    """
    Persists a cached event attachments into the file store.

    Emits one outcome, either ACCEPTED on success or INVALID(missing_chunks) if
    retrieving the attachment data fails.

    :param cache_key:  The cache key at which the attachment is stored for
                       debugging purposes.
    :param attachment: The ``CachedAttachment`` instance to store.
    :param project:    The project model that this attachment belongs to.
    :param event_id:   Identifier of the event that this attachment belongs to.
                       The event does not have to be stored yet.
    :param key_id:     Optional identifier of the DSN that was used to ingest
                       the attachment.
    :param group_id:   Optional group identifier for the event. May be empty if
                       the event has not been stored yet, or if it is not
                       grouped.
    :param start_time: UNIX Timestamp (float) when the attachment was ingested.
                       If missing, the current time is used.
    """
    if start_time is not None:
        timestamp = to_datetime(start_time)
    else:
        timestamp = datetime.now(timezone.utc)

    try:
        attachment.stored_id or attachment.load_data(project)
    except MissingAttachmentChunks:
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            key_id=key_id,
            outcome=Outcome.INVALID,
            reason="missing_chunks",
            timestamp=timestamp,
            event_id=event_id,
            category=DataCategory.ATTACHMENT,
        )

        logger.exception("Missing chunks for cache_key=%s", attachment.key)
        return
    # Rate limits protect against filestore write abuse. When stored_id is set,
    # the payload is already in objectstore and putfile will read from there —
    # no filestore write occurs, so there is nothing to limit.
    if not attachment.stored_id:
        from sentry import ratelimits as ratelimiter

        is_limited, _, _ = ratelimiter.backend.is_limited_with_value(
            key="event_attachment.save_per_sec",
            limit=options.get("sentry.save-event-attachments.project-per-sec-limit"),
            project=project,
            window=1,
        )
        rate_limit_tag = "per_sec"
        if not is_limited:
            is_limited, _, _ = ratelimiter.backend.is_limited_with_value(
                key="event_attachment.save_5_min",
                limit=options.get("sentry.save-event-attachments.project-per-5-minute-limit"),
                project=project,
                window=5 * 60,
            )
            rate_limit_tag = "per_five_min"
        if is_limited:
            metrics.incr(
                "event_manager.attachments.rate_limited", tags={"rate_limit_type": rate_limit_tag}
            )
            track_outcome(
                org_id=project.organization_id,
                project_id=project.id,
                key_id=key_id,
                outcome=Outcome.RATE_LIMITED,
                reason="rate_limited",
                timestamp=timestamp,
                event_id=event_id,
                category=DataCategory.ATTACHMENT,
                quantity=attachment.size or 1,
            )
            return

    file = EventAttachment.putfile(project.id, attachment)

    db_fields = dict(
        # lookup:
        project_id=project.id,
        group_id=group_id,
        event_id=event_id,
        # metadata:
        type=attachment.type,
        name=attachment.name,
        content_type=file.content_type,
        size=file.size,
        sha1=file.sha1,
        # storage:
        blob_path=file.blob_path,
        date_expires=datetime.now(timezone.utc) + timedelta(days=attachment.retention_days),
    )

    if is_pending:
        if group_id is not None:
            logger.warning("group_id %s with is_pending=True", group_id)

        # The event this attachment belongs to has not been ingested (yet), so we do not
        # know whether it will be accepted at all. Park the attachment in
        # `PendingEventAttachment` with a short TTL; `save_pending_attachments` promotes it
        # to an `EventAttachment` (and emits the ACCEPTED outcome) once the event is saved.
        # A row that is never promoted records INVALID(missing_event) when it is deleted.
        metrics.incr("attachments.pending.create")
        db_fields.pop("group_id")
        db_fields["date_expires_retention"] = db_fields["date_expires"]
        db_fields["date_expires"] = datetime.now(timezone.utc) + PENDING_ATTACHMENT_TTL
        PendingEventAttachment.objects.create(**db_fields)

        return

    EventAttachment.objects.create(**db_fields)

    track_outcome(
        org_id=project.organization_id,
        project_id=project.id,
        key_id=key_id,
        outcome=Outcome.ACCEPTED,
        reason=None,
        timestamp=timestamp,
        event_id=event_id,
        category=DataCategory.ATTACHMENT,
        quantity=attachment.size or 1,
    )


def save_attachments(cache_key: str | None, attachments: list[Attachment], job: Job) -> None:
    """
    Persists cached event attachments into the file store.

    Emits one outcome per attachment, either ACCEPTED on success or
    INVALID(missing_chunks) if retrieving the attachment fails.
    :param cache_key:  The cache key at which the attachment is stored for
                       debugging purposes.
    :param attachments: A filtered list of attachments to save.
    :param job:         The job context container.
    """

    event = job["event"]

    for attachment in attachments:
        save_attachment(
            cache_key,
            attachment,
            event.project,
            event.event_id,
            key_id=job["key_id"],
            group_id=event.group_id,
            start_time=job["start_time"],
            is_pending=False,  # we have an event
        )


@traces.trace
def save_pending_attachments(
    *, project: Project, event_id: str, group_id: int | None, source: str
) -> None:
    """
    Promote any :class:`PendingEventAttachment` rows for ``event_id`` into real
    :class:`EventAttachment` rows, now that the event they belong to has been saved.

    Pending attachments are written by the standalone attachment consumer when the
    attachment arrives before its event (see :func:`save_attachment`). They carry a
    short TTL in ``date_expires`` and the real retention date in
    ``date_expires_retention``; promoting them restores the retention date and
    attaches the ``group_id``.

    The ACCEPTED outcome is emitted here, on promotion: an attachment whose event never
    arrives expires without ever being accepted, and records INVALID(missing_event) when
    it is deleted instead (see :meth:`PendingEventAttachment.track_dropped_outcome`).
    That is what keeps the race described in
    :func:`sentry.tasks.post_process.update_existing_attachments` from costing the
    customer money -- an attachment we drop is an attachment we never billed for.

    Safe to call more than once for the same event, and called from two places for
    exactly that reason: once when the event is saved, and again in post-processing.
    ``source`` tags the metric so the two can be told apart.
    """

    # This runs for every error event of a flagged project, and almost none of them have
    # a pending attachment. Probe outside a transaction so the common case stays a single
    # unlocked SELECT rather than a BEGIN/COMMIT round trip.
    if not PendingEventAttachment.objects.filter(project_id=project.id, event_id=event_id).exists():
        return

    with transaction.atomic(router.db_for_write(EventAttachment)):
        # Claim the rows under lock. The insert and the delete below are in the same
        # transaction, so a concurrent promoter -- a duplicate `event_id`, or a sweep over
        # rows the ingest-time promotion missed -- re-checks under the lock and finds them
        # gone instead of inserting a second copy and billing the customer twice.
        #
        # The row locks live until this block commits, not for as long as the queryset
        # object does, so materializing the queryset here is precisely what takes them.
        # Leaving it lazy would take no locks at all.
        #
        # `order_by("id")` keeps the lock order deterministic between two callers claiming
        # overlapping sets of rows.
        pending_attachments = list(
            PendingEventAttachment.objects.filter(project_id=project.id, event_id=event_id)
            .order_by("id")
            .select_for_update()
        )
        if not pending_attachments:
            return

        # Pair this against `attachments.pending.create` to see how many pending
        # attachments are actually making it back out of the table, and split it by
        # `source` to see how many only got there on the second attempt.
        metrics.incr(
            "attachments.pending.persist",
            amount=len(pending_attachments),
            tags={"source": source},
        )

        EventAttachment.objects.bulk_create(
            EventAttachment(
                project_id=pending.project_id,
                group_id=group_id,
                event_id=pending.event_id,
                type=pending.type,
                name=pending.name,
                content_type=pending.content_type,
                size=pending.size,
                sha1=pending.sha1,
                blob_path=pending.blob_path,
                date_added=pending.date_added,
                date_expires=pending.date_expires_retention,
            )
            for pending in pending_attachments
        )
        # NOTE: A queryset delete does not run `Model.delete`, so the blobs referenced by
        # these rows survive. That is intentional: the `EventAttachment` rows created above
        # have taken ownership of them.
        PendingEventAttachment.objects.filter(
            id__in=[pending.id for pending in pending_attachments]
        ).delete()

    for pending in pending_attachments:
        track_outcome(
            org_id=project.organization_id,
            project_id=project.id,
            # NOTE: the standalone attachment consumer does not know the DSN that was used,
            # so pending attachments are never attributed to a key.
            key_id=None,
            outcome=Outcome.ACCEPTED,
            reason=None,
            # Bill the attachment at the time it was ingested, not at promotion time.
            timestamp=pending.date_added,
            event_id=event_id,
            category=DataCategory.ATTACHMENT,
            quantity=pending.size or 1,
        )


@traces.trace
def _materialize_event_metrics(jobs: Sequence[Job]) -> None:
    for job in jobs:
        # Ensure the _metrics key exists. This is usually created during
        # and prefilled with ingestion sizes.
        event_metrics = job["event"].data.get("_metrics") or {}
        job["event"].data["_metrics"] = event_metrics

        # Capture the actual size that goes into node store.
        event_metrics["bytes.stored.event"] = len(
            orjson.dumps(dict(job["event"].data.items())).decode()
        )

        for metric_name in ("flag.processing.error", "flag.processing.fatal"):
            if event_metrics.get(metric_name):
                metrics.incr(f"event_manager.save.event_metrics.{metric_name}")

        job["event_metrics"] = event_metrics


@traces.trace
def _calculate_span_grouping(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        # Make sure this snippet doesn't crash ingestion
        # as the feature is under development.
        try:
            event = job["event"]
            groupings = event.get_span_groupings()
            groupings.write_to_event(event.data)

            metrics.distribution("save_event.transaction.span_count", len(groupings.results))
            unique_default_hashes = set(groupings.results.values())
            metrics.incr(
                "save_event.transaction.span_group_count.default",
                amount=len(unique_default_hashes),
                tags={
                    "platform": job["platform"] or "unknown",
                    "sdk": normalized_sdk_tag_from_event(event.data),
                },
            )
        except Exception:
            sentry_sdk.capture_exception()


@traces.trace
def _detect_performance_problems(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        if job["data"].get("_performance_issues_spans"):
            job["performance_problems"] = []
        else:
            job["performance_problems"] = detect_performance_problems(
                job["data"], projects[job["project_id"]]
            )


INSIGHT_MODULE_TO_PROJECT_FLAG_NAME: dict[InsightModules, str] = {
    InsightModules.HTTP: "has_insights_http",
    InsightModules.DB: "has_insights_db",
    InsightModules.ASSETS: "has_insights_assets",
    InsightModules.APP_START: "has_insights_app_start",
    InsightModules.SCREEN_LOAD: "has_insights_screen_load",
    InsightModules.VITAL: "has_insights_vitals",
    InsightModules.CACHE: "has_insights_caches",
    InsightModules.QUEUE: "has_insights_queues",
    InsightModules.AGENTS: "has_insights_agent_monitoring",
    InsightModules.MCP: "has_insights_mcp",
}


@traces.trace
def _record_transaction_info(
    jobs: Sequence[Job], projects: ProjectsMapping, skip_send_first_transaction: bool
) -> None:
    for job in jobs:
        try:
            event = job["event"]

            project = event.project
            with traces.start_span(
                name="event_manager.record_transaction_name_for_clustering",
                attributes={"sentry.op": "event_manager.record_transaction_name_for_clustering"},
            ):
                record_transaction_name_for_clustering(project, event.data)

            record_event_processed(project, event)

            if not skip_send_first_transaction:
                set_project_flag_and_signal(
                    project,
                    "has_transactions",
                    first_transaction_received,
                    event=event,
                )

            spans = [FilterSpan.from_span_v1(span) for span in job["data"]["spans"]]
            for module in insights_modules(spans):
                set_project_flag_and_signal(
                    project,
                    INSIGHT_MODULE_TO_PROJECT_FLAG_NAME[module],
                    first_insight_span_received,
                    module=module,
                )

            if job["release"]:
                environment = job["data"].get("environment") or None  # coorce "" to None
                record_latest_release(project, job["release"], environment)
                record_release_received(project, job["release"].version)
        except Exception:
            sentry_sdk.capture_exception()


class PerformanceJob(TypedDict, total=False):
    performance_problems: Sequence[PerformanceProblem]
    event: Event
    groups: list[GroupInfo]
    culprit: str
    received_timestamp: float
    event_metadata: Mapping[str, Any]
    platform: str
    level: str
    logger_name: str
    release: Release


def save_grouphash_and_group(
    project: Project,
    event: Event,
    new_grouphash: str,
    **group_kwargs: Any,
) -> tuple[Group, bool, GroupHash]:
    group = None
    with transaction.atomic(router.db_for_write(GroupHash)):
        group_hash, created = GroupHash.objects.get_or_create(project=project, hash=new_grouphash)
        if created:
            group = _create_group(project, event, **group_kwargs)
            group_hash.update(group=group)

    if group is None:
        # If we failed to create the group it means another worker beat us to
        # it. Since a GroupHash can only be created in a transaction with the
        # Group, we can guarantee that the Group will exist at this point and
        # fetch it via GroupHash
        group = Group.objects.get(grouphash__project=project, grouphash__hash=new_grouphash)
    return group, created, group_hash


@traces.trace
def _send_occurrence_to_platform(jobs: Sequence[Job], projects: ProjectsMapping) -> None:
    for job in jobs:
        event = job["event"]
        project = event.project
        event_id = event.event_id

        performance_problems = job["performance_problems"]
        for problem in performance_problems:
            occurrence = IssueOccurrence(
                id=uuid.uuid4().hex,
                resource_id=None,
                project_id=project.id,
                event_id=event_id,
                fingerprint=[problem.fingerprint],
                type=problem.type,
                issue_title=problem.title,
                subtitle=problem.desc,
                culprit=event.transaction,
                evidence_data=problem.evidence_data,
                evidence_display=problem.evidence_display,
                detection_time=event.datetime,
                level=job["level"],
            )

            produce_occurrence_to_kafka(payload_type=PayloadType.OCCURRENCE, occurrence=occurrence)


@traces.trace
def save_transaction_events(
    jobs: Sequence[Job],
    projects: ProjectsMapping,
    skip_send_first_transaction: bool = False,
    persist_failure: PersistFailure | None = None,
) -> Sequence[Job]:
    """
    Saves transaction events in two phases. The first works out each event: releases,
    users, tags, span grouping, metadata, environment and release models, and event
    metrics. The second, `_persist_transaction_events`, stores and publishes the
    finalized events.
    """
    organization_ids = {project.organization_id for project in projects.values()}
    organizations = {o.id: o for o in Organization.objects.get_many_from_cache(organization_ids)}

    with metrics.timer("save_transaction_events.set_organization_cached_field_values"):
        for project in projects.values():
            try:
                project.set_cached_field_value(
                    "organization", organizations[project.organization_id]
                )
            except KeyError:
                continue
    span = traces.get_current_span()
    if span:
        span.set_attributes({"jobs": len(jobs), "projects": len(projects)})

    # NOTE: Keep this list synchronized with sentry/spans/consumers/process_segments/message.py

    _get_or_create_release_many(jobs, projects)
    _get_event_user_many(jobs, projects)
    _derive_tags_many(jobs, projects)
    _derive_interface_tags_many(jobs)
    _calculate_span_grouping(jobs, projects)
    _materialize_metadata_many(jobs)
    _get_or_create_environment_many(jobs, projects)
    _get_or_create_release_associated_models(jobs, projects)
    _materialize_event_metrics(jobs)
    _persist_transaction_events(jobs, projects, skip_send_first_transaction, persist_failure)

    return jobs


@traces.trace
def _persist_transaction_events(
    jobs: Sequence[Job],
    projects: ProjectsMapping,
    skip_send_first_transaction: bool = False,
    persist_failure: PersistFailure | None = None,
) -> None:
    """
    Store and publish transaction events whose payloads have already been finalized.

    Writes the events to nodestore, inserts them into the eventstream, saves pending
    attachments, tracks accepted outcomes, detects performance problems and records
    transaction info.

    If the nodestore write fails with `BigtableTransientError`, fills in `persist_failure`
    before re-raising (see `EventManager.save`).
    """
    from .ingest.types import ConsumerType

    try:
        _nodestore_save_many(jobs=jobs, app_feature="transactions")
    except BigtableTransientError:
        if persist_failure is not None:
            # Only `EventManager.save` passes `persist_failure`, and it saves one
            # transaction at a time, so `jobs[0]` is that transaction's job: the dict the
            # preparation steps filled in, with its event, finalized payload, key, category
            # and timestamps. The retry state copies what the retry needs out of it.
            persist_failure.state = _transaction_persist_retry_state(
                jobs[0], skip_send_first_transaction
            )
        raise
    _eventstream_insert_many(jobs)

    if options.get("store.transactions.check-pending-attachments"):
        for job in jobs:
            # NOTE: This puts a postgres query in the critical ingestion path for transactions.
            # `save_pending_attachments` currently early-returns for most projects, but before graduation,
            # we should make sure that the extra load on postgres is justifiable, given the facts that transactions
            # are a legacy feature and transaction attachments are a niche use case.
            safe_execute(
                save_pending_attachments,
                project=projects[job["project_id"]],
                event_id=job["event"].event_id,
                group_id=None,
                source="save_transaction_events",
            )

    for job in jobs:
        track_sampled_event(
            job["event"].event_id,
            ConsumerType.Transactions,
            TransactionStageStatus.SNUBA_TOPIC_PUT,
        )

    _track_outcome_accepted_many(jobs)
    _detect_performance_problems(jobs, projects)
    _send_occurrence_to_platform(jobs, projects)
    _record_transaction_info(jobs, projects, skip_send_first_transaction)


def _transaction_persist_retry_state(
    job: Job, skip_send_first_transaction: bool
) -> TransactionPersistRetryState:
    return {
        "project_id": job["project_id"],
        "data": dict(job["data"]),
        "key_id": job["key_id"],
        "category": int(job["category"]),
        "start_time": job["start_time"],
        "received_timestamp": job["received_timestamp"],
        "cache_key": job["cache_key"],
        "skip_send_first_transaction": skip_send_first_transaction,
    }


@traces.trace
def resume_persist_transaction_event(
    project: Project, state: TransactionPersistRetryState
) -> Event:
    """
    Store and publish a transaction whose earlier nodestore write failed, from the payload
    that was finalized then.
    """
    event = _get_event_instance(state["data"], project_id=project.id)
    event._project_cache = project
    data = event.data.data
    # Only looks the release up: preparing the transaction created it, if it was allowed to.
    release_version = data.get("release")

    job: Job = {
        "event": event,
        "data": data,
        "project_id": project.id,
        "key_id": state["key_id"],
        "category": DataCategory(state["category"]),
        "start_time": state["start_time"],
        "received_timestamp": state["received_timestamp"],
        "level": data.get("level"),
        "release": Release.get(project, release_version) if release_version else None,
        "event_metrics": data["_metrics"],
        "groups": [],
        "cache_key": state["cache_key"],
    }

    _persist_transaction_events([job], {project.id: project}, state["skip_send_first_transaction"])
    return event


@traces.trace
def save_generic_events(jobs: Sequence[Job], projects: ProjectsMapping) -> Sequence[Job]:
    organization_ids = {project.organization_id for project in projects.values()}
    organizations = {o.id: o for o in Organization.objects.get_many_from_cache(organization_ids)}

    for project in projects.values():
        try:
            project.set_cached_field_value("organization", organizations[project.organization_id])
        except KeyError:
            continue

    _get_or_create_release_many(jobs, projects)
    _get_event_user_many(jobs, projects)
    _derive_tags_many(jobs, projects)
    _derive_interface_tags_many(jobs)
    _materialize_metadata_many(jobs)
    _get_or_create_environment_many(jobs, projects)
    _materialize_event_metrics(jobs)
    _nodestore_save_many(jobs=jobs, app_feature="issue_platform")

    for job in jobs:
        safe_execute(
            save_pending_attachments,
            project=projects[job["project_id"]],
            event_id=job["event"].event_id,
            group_id=None,
            source="save_generic_events",
        )

    return jobs
