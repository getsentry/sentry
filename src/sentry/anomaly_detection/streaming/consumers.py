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

from sentry import features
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
# Past this many distinct slices of a kind in a minute, the count stops growing.
MAX_SLICES = 100_000


class Outcome(StrEnum):
    EXTRACTED = "extracted"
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


def _header_project_id(headers: Sequence[tuple[str, bytes]]) -> int | None:
    for key, value in headers:
        if key == "project_id":
            try:
                return int(value)
            except ValueError:
                return None
    return None


# When a message has a project_id header, a disabled project is skipped before
# decoding. Without one, it's gated after extraction, so it can count as
# not_insert or no_kind instead of not_enabled.


def extract_errors(
    payload: KafkaPayload, enabled: IsEnabled
) -> tuple[Outcome, Sequence[Observation]]:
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


def _fields(observation: Observation) -> list[str]:
    """The optional facts an observation carries, which decide the series it feeds."""
    fields = []
    if observation.env:
        fields.append("env")
    if observation.dim:
        fields.append("dim")
    if observation.release:
        fields.append("release")
    if observation.user_hash is not None:
        fields.append("user")
    if observation.duration_ms is not None:
        fields.append("duration")
    if observation.failed_status:
        fields.append("failed_status")
    if observation.http_status is not None and observation.http_status >= 500:
        fields.append("http_5xx")
    if observation.group_id is not None:
        fields.append("group")
    if observation.is_new:
        fields.append("is_new")
    if observation.is_regression:
        fields.append("is_regression")
    return fields


def _slice_dim(observation: Observation) -> str:
    # Errors have no dim, but errors_by_release slices them by release.
    if observation.kind is Kind.ERROR:
        return observation.release or ""
    return observation.dim


class ExtractionStats:
    """Counts what a consumer extracts and emits the counts as metrics.

    Counts are held in process and emitted every few seconds, rather than as a
    metric per message. Each emitted value aggregates many messages, so it's
    sent unsampled: dropping one would lose all of them.

    `active_slices` estimates how many series aggregation would hold: per kind,
    the distinct (project, environment) scopes and (project, environment,
    dimension) slices seen in a wall-clock minute, emitted once the minute is
    over. Errors are keyed by project, so per-consumer counts add up; spans
    aren't, so their sum across consumers overcounts.
    """

    def __init__(self, source: str, clock: Callable[[], float] = time.time) -> None:
        self.source = source
        self._clock = clock
        now = clock()
        self._next_flush = now + FLUSH_INTERVAL_SECONDS
        self._messages: Counter[Outcome] = Counter()
        self._observations: Counter[Kind] = Counter()
        self._fields: Counter[tuple[Kind, str]] = Counter()
        self._minute = int(now // 60)
        self._scopes: dict[Kind, set[tuple[int, str]]] = {}
        self._slices: dict[Kind, set[tuple[int, str, str]]] = {}

    def record(self, outcome: Outcome, observations: Sequence[Observation]) -> None:
        now = self._clock()
        minute = int(now // 60)
        if minute != self._minute:
            self._flush_slices()
            self._minute = minute

        self._messages[outcome] += 1
        for observation in observations:
            kind = observation.kind
            self._observations[kind] += 1
            for field in _fields(observation):
                self._fields[kind, field] += 1
            scopes = self._scopes.setdefault(kind, set())
            if len(scopes) < MAX_SLICES:
                scopes.add((observation.project_id, observation.env))
            slices = self._slices.setdefault(kind, set())
            if len(slices) < MAX_SLICES:
                slices.add((observation.project_id, observation.env, _slice_dim(observation)))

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
        for (kind, field), count in self._fields.items():
            metrics.incr(
                "anomaly_detection.extractor.fields",
                amount=count,
                tags={"kind": kind.name.lower(), "field": field},
                sample_rate=1.0,
            )
        self._messages.clear()
        self._observations.clear()
        self._fields.clear()

    def _flush_slices(self) -> None:
        for level, by_kind in (("scope", self._scopes), ("slice", self._slices)):
            for kind, keys in by_kind.items():
                metrics.incr(
                    "anomaly_detection.extractor.active_slices",
                    amount=len(keys),
                    tags={"kind": kind.name.lower(), "level": level},
                    sample_rate=1.0,
                )
        self._scopes = {}
        self._slices = {}


def build_extract_strategy(
    extract: Extract, enabled: IsEnabled, stats: ExtractionStats, commit: Commit
) -> ProcessingStrategy[KafkaPayload]:
    def process(message: Message[KafkaPayload]) -> None:
        try:
            outcome, observations = extract(message.payload, enabled)
        except Exception:
            logger.exception("anomaly_detection.extractor.failed", extra={"source": stats.source})
            outcome, observations = Outcome.FAILED, ()
        stats.record(outcome, observations)

    return RunTask(function=process, next_step=CommitOffsets(commit))


class _ExtractStrategyFactory(ProcessingStrategyFactory[KafkaPayload]):
    def __init__(self, source: str, extract: Extract) -> None:
        self.extract = extract
        self.enabled = ProjectGate()
        self.stats = ExtractionStats(source)

    def create_with_partitions(
        self, commit: Commit, partitions: Mapping[Partition, int]
    ) -> ProcessingStrategy[KafkaPayload]:
        return build_extract_strategy(self.extract, self.enabled, self.stats, commit)


class ExtractErrorsStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__("errors", extract_errors)


class ExtractSpansStrategyFactory(_ExtractStrategyFactory):
    def __init__(self) -> None:
        super().__init__("spans", extract_spans)
