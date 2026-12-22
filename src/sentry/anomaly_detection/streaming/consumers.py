"""Consumers that extract streaming AD2 observations and count them.

`anomaly-detection-extract-errors` reads `events` and
`anomaly-detection-extract-spans` reads `snuba-items`. For projects with the
`projects:anomaly-detection-extraction` flag, each translates what AD2 measures
into observations. Nothing is produced yet: the consumers emit metrics only, to
size the aggregation stage that will read observations later.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum

from arroyo.backends.kafka import KafkaPayload
from arroyo.processing.strategies.abstract import ProcessingStrategy, ProcessingStrategyFactory
from arroyo.processing.strategies.commit import CommitOffsets
from arroyo.processing.strategies.run_task import RunTask
from arroyo.types import Commit, Message, Partition
from cachetools import TTLCache

from sentry import features, options
from sentry.anomaly_detection.streaming.extract import extract_error, extract_span, is_span
from sentry.anomaly_detection.streaming.observation import Kind, Observation
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# How long a project's flag value is reused. Most projects are off, and each
# distinct one costs a cache lookup per expiry.
GATE_TTL_SECONDS = 300
GATE_MAX_PROJECTS = 100_000
FLUSH_INTERVAL_SECONDS = 10.0
KILLSWITCH_READ_INTERVAL_SECONDS = 5.0
# A failure is logged at most this often; the failed outcome counts them all.
ERROR_LOG_EVERY_SECONDS = 60.0


class Outcome(StrEnum):
    EXTRACTED = "extracted"
    # Skipped because the anomaly_detection.extraction.enabled killswitch is off.
    DISABLED = "disabled"
    NOT_ENABLED = "not_enabled"
    # An `events` message other than an insert, such as a merge or deletion.
    NOT_INSERT = "not_insert"
    # A `snuba-items` message that isn't a span.
    NOT_SPAN = "not_span"
    # A span that isn't a kind AD2 measures.
    NO_KIND = "no_kind"
    FAILED = "failed"


IsEnabled = Callable[[int], bool]
Extract = Callable[[KafkaPayload, IsEnabled], tuple[Outcome, Sequence[Observation]]]


def is_project_enabled(project_id: int) -> bool:
    try:
        project = Project.objects.get_from_cache(id=project_id)
        project.set_cached_field_value(
            "organization", Organization.objects.get_from_cache(id=project.organization_id)
        )
    except (Project.DoesNotExist, Organization.DoesNotExist):
        return False
    return features.has("projects:anomaly-detection-extraction", project)


class ProjectGate:
    """Caches each project's flag value, so a busy project isn't checked per message."""

    def __init__(
        self,
        is_enabled: IsEnabled = is_project_enabled,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        self._is_enabled = is_enabled
        self._cache: TTLCache[int, bool] = TTLCache(
            maxsize=GATE_MAX_PROJECTS, ttl=GATE_TTL_SECONDS, timer=timer
        )

    def __call__(self, project_id: int) -> bool:
        enabled = self._cache.get(project_id)
        if enabled is None:
            enabled = self._cache[project_id] = self._is_enabled(project_id)
        return enabled


class Killswitch:
    """Reads anomaly_detection.extraction.enabled at most once per interval, not per message."""

    def __init__(self, timer: Callable[[], float] = time.monotonic) -> None:
        self._timer = timer
        self._enabled = True
        self._next_read = 0.0

    def __call__(self) -> bool:
        now = self._timer()
        if now >= self._next_read:
            self._enabled = options.get("anomaly_detection.extraction.enabled")
            self._next_read = now + KILLSWITCH_READ_INTERVAL_SECONDS
        return self._enabled


def _header_project_id(headers: Sequence[tuple[str, bytes]]) -> int | None:
    for key, value in headers:
        if key == "project_id":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def extract_errors(
    payload: KafkaPayload, enabled: IsEnabled
) -> tuple[Outcome, Sequence[Observation]]:
    """Gate on the project_id header before decoding, if there is one.

    Without it, the project is gated after extraction, so a disabled project's
    replacement message counts as not_insert rather than not_enabled.
    """
    project_id = _header_project_id(payload.headers)
    if project_id is not None and not enabled(project_id):
        return Outcome.NOT_ENABLED, ()
    observation = extract_error(payload.value)
    if observation is None:
        return Outcome.NOT_INSERT, ()
    if project_id is None and not enabled(observation.project_id):
        return Outcome.NOT_ENABLED, ()
    return Outcome.EXTRACTED, (observation,)


def extract_spans(
    payload: KafkaPayload, enabled: IsEnabled
) -> tuple[Outcome, Sequence[Observation]]:
    """Gate on the project_id header before decoding, if there is one.

    Without it, the project is gated after extraction, so a disabled project's
    span that matches no kind counts as no_kind rather than not_enabled.
    """
    if not is_span(payload.headers):
        return Outcome.NOT_SPAN, ()
    project_id = _header_project_id(payload.headers)
    if project_id is not None and not enabled(project_id):
        return Outcome.NOT_ENABLED, ()
    observations = extract_span(payload.value)
    if not observations:
        return Outcome.NO_KIND, ()
    if project_id is None and not enabled(observations[0].project_id):
        return Outcome.NOT_ENABLED, ()
    return Outcome.EXTRACTED, observations


def signals(observation: Observation) -> list[str]:
    """The AD2 signals an observation would feed, per the extraction spec.

    new_issue is left out: which groups are still new takes state extraction
    doesn't keep.
    """
    match observation.kind:
        case Kind.ERROR:
            result = ["errors"]
            if observation.release:
                result.append("errors_by_release")
            return result
        case Kind.SEGMENT:
            result = ["requests"]
            if observation.http_status is not None and observation.http_status >= 500:
                result.append("failed_requests")
            if observation.dim:
                result.append("endpoints")
            return result
        case Kind.DB_SPAN:
            return ["outbound_db"] if observation.dim else []
        case Kind.HTTP_CLIENT_SPAN:
            return ["outbound_http"] if observation.dim else []


class ExtractionStats:
    """Counts what a consumer extracts and emits the counts as metrics.

    Counts are held in process and emitted every few seconds, rather than as a
    metric per message. Each emitted value aggregates many messages, so it's
    sent unsampled: dropping one would lose all of them.
    """

    def __init__(self, source: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.source = source
        self._clock = clock
        now = clock()
        self._next_flush = now + FLUSH_INTERVAL_SECONDS
        self._messages: Counter[Outcome] = Counter()
        self._observations: Counter[Kind] = Counter()
        self._signals: Counter[str] = Counter()

    def record(self, outcome: Outcome, observations: Sequence[Observation]) -> None:
        self._messages[outcome] += 1
        for observation in observations:
            self._observations[observation.kind] += 1
            self._signals.update(signals(observation))

        now = self._clock()
        if now >= self._next_flush:
            self._flush_counts()
            self._next_flush = now + FLUSH_INTERVAL_SECONDS

    def _flush_counts(self) -> None:
        for outcome, count in self._messages.items():
            metrics.incr(
                "anomaly_detection.extractor.messages",
                amount=count,
                tags={"source": self.source, "outcome": outcome.value},
                sample_rate=1.0,
            )
        for kind, count in self._observations.items():
            metrics.incr(
                "anomaly_detection.extractor.observations",
                amount=count,
                tags={"kind": kind.name.lower()},
                sample_rate=1.0,
            )
        for signal, count in self._signals.items():
            metrics.incr(
                "anomaly_detection.extractor.signals",
                amount=count,
                tags={"signal": signal},
                sample_rate=1.0,
            )
        self._messages.clear()
        self._observations.clear()
        self._signals.clear()


def build_extract_strategy(
    extract: Extract,
    enabled: IsEnabled,
    stats: ExtractionStats,
    commit: Commit,
    killswitch: Callable[[], bool],
    timer: Callable[[], float] = time.monotonic,
) -> ProcessingStrategy[KafkaPayload]:
    next_log_at = 0.0

    def process(message: Message[KafkaPayload]) -> None:
        nonlocal next_log_at
        if not killswitch():
            stats.record(Outcome.DISABLED, ())
            return
        try:
            outcome, observations = extract(message.payload, enabled)
        except Exception:
            now = timer()
            if now >= next_log_at:
                next_log_at = now + ERROR_LOG_EVERY_SECONDS
                logger.exception(
                    "anomaly_detection.extractor.failed", extra={"source": stats.source}
                )
            outcome, observations = Outcome.FAILED, ()
        stats.record(outcome, observations)

    return RunTask(function=process, next_step=CommitOffsets(commit))


class _ExtractStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self, source: str, extract: Extract) -> None:
        self.extract = extract
        self.enabled = ProjectGate()
        self.stats = ExtractionStats(source)
        self.killswitch = Killswitch()

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return build_extract_strategy(
            self.extract, self.enabled, self.stats, commit, self.killswitch
        )


class ExtractErrorsStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__("errors", extract_errors)


class ExtractSpansStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__("spans", extract_spans)
