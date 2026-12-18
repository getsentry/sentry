"""
Detect LLM models in agent traces that their provider is shutting down.

`find_deprecation` matches the models that gen_ai spans report against the deprecations
from `sentry.ai_monitoring.model_deprecations`.

A host retires the models it serves on its own schedule: Azure retiring gpt-5.2 says
nothing about OpenAI's own API. So a host's rows only match calls through that host.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import uuid4

from sentry.ai_monitoring.grouptype import DeprecatedAIModelGroupType
from sentry.ai_monitoring.model_deprecations import HOSTS, Deprecation, Deprecations
from sentry.issues.issue_occurrence import IssueEvidence, IssueOccurrence
from sentry.issues.producer import PayloadType, produce_occurrence_to_kafka
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.types.group import PriorityLevel

# How far back detection looks for spans.
LOOKBACK = timedelta(days=7)
# Rows of (project, reported model, provider) per organization. Organizations rarely use
# more than a few dozen models, so hitting this means the results are incomplete.
MAX_REPORTED_MODEL_ROWS = 1000

# Severity tiers by time left until the shutdown.
SHUTDOWN_SOON = timedelta(days=30)
SHUTDOWN_IMMINENT = timedelta(days=7)

_KNOWN_HOSTS = frozenset(HOSTS.values())


def find_deprecation(
    model: str, deprecations: Deprecations, provider: str | None = None
) -> Deprecation | None:
    """
    Match a model name from a span against the deprecations.

    Matching is deliberately strict. Deprecations often name one dated snapshot, like
    `gpt-4-0613`, so stripping dates, as the cost lookup does, would flag every caller of
    `gpt-4`. The only loosening is a routing prefix, as in `openai/gpt-4-0613`.

    The span names its host in `provider` (its `gen_ai.provider.name`) or in a routing
    prefix like LiteLLM's `azure/gpt-4o`. A call through a host in `HOSTS` only matches
    that host's rows. Any other provider's rows match calls under its own name, and
    otherwise its calls get the maker's deprecation. The SDKs' OpenAI and Anthropic
    integrations report "openai" and "anthropic" even through Azure, Bedrock or Vertex
    clients, so those calls get the maker's deprecation.
    """
    candidate = model.strip().lower()
    if not candidate:
        return None
    # The full name, without a routing prefix like `together_ai/` in
    # `together_ai/openai/gpt-image-1.5`, and the last segment.
    route, _, unrouted = candidate.partition("/")
    model_ids = tuple(
        dict.fromkeys(filter(None, (candidate, unrouted, candidate.rpartition("/")[2])))
    )
    provider = (provider or "").strip().lower()
    host = HOSTS.get(provider) or (HOSTS.get(route) if unrouted else None) or provider or None

    if host in _KNOWN_HOSTS:
        hosts: tuple[str | None, ...] = (host,)
    elif host:
        hosts = (host, None)
    else:
        hosts = (None,)
    for candidate_host in hosts:
        for model_id in model_ids:
            if deprecation := deprecations.get((candidate_host, model_id)):
                return deprecation
    return None


@dataclass
class DeprecatedModelUsage:
    """A deprecated model seen in a project's spans."""

    project: Project
    deprecation: Deprecation
    # The model names as the spans reported them, which can differ from LiteLLM's ID.
    reported_models: set[str] = field(default_factory=set)
    span_count: int = 0
    trace_id: str | None = None


def query_reported_models(
    organization: Organization, projects: list[Project], now: datetime
) -> list[dict[str, Any]]:
    """
    Span counts in the lookback window, grouped by project, requested model and provider.
    `group_usages` needs the provider to match a host's retirements.
    """
    result = Spans.run_table_query(
        params=SnubaParams(
            start=now - LOOKBACK,
            end=now,
            projects=projects,
            organization=organization,
        ),
        query_string="has:gen_ai.request.model",
        selected_columns=[
            "project.id",
            "gen_ai.request.model",
            "gen_ai.provider.name",
            "count()",
            "any(trace)",
        ],
        orderby=["-count()"],
        offset=0,
        limit=MAX_REPORTED_MODEL_ROWS,
        referrer=Referrer.AI_MONITORING_DEPRECATED_MODELS.value,
        config=SearchResolverConfig(),
        sampling_mode="NORMAL",
    )
    return result["data"]


def group_usages(
    rows: Iterable[Mapping[str, Any]],
    projects_by_id: Mapping[int, Project],
    deprecations: Deprecations,
) -> list[DeprecatedModelUsage]:
    """
    Turn rows grouped by project, reported model and provider into one usage per project
    and deprecated model. Several reported names, like `gpt-4-0613` and
    `openai/gpt-4-0613`, can match the same deprecated model. When calls of one model
    match both its maker's and a host's deprecation, the issue shows the earlier shutdown.
    """
    usages: dict[tuple[int, str], DeprecatedModelUsage] = {}
    for row in rows:
        reported_model = row.get("gen_ai.request.model")
        project = projects_by_id.get(int(row.get("project.id") or 0))
        if not isinstance(reported_model, str) or project is None:
            continue
        provider = row.get("gen_ai.provider.name")
        deprecation = find_deprecation(
            reported_model, deprecations, provider if isinstance(provider, str) else None
        )
        if deprecation is None:
            continue

        usage = usages.setdefault(
            (project.id, deprecation.model_id), DeprecatedModelUsage(project, deprecation)
        )
        if deprecation.shutdown < usage.deprecation.shutdown:
            usage.deprecation = deprecation
        usage.reported_models.add(reported_model)
        usage.span_count += int(row.get("count()") or 0)
        usage.trace_id = usage.trace_id or row.get("any(trace)") or None

    return list(usages.values())


def build_fingerprint(model_id: str) -> list[str]:
    return [f"deprecated-ai-model:{model_id}"]


def get_severity(deprecation: Deprecation, today: date) -> tuple[PriorityLevel, str]:
    """
    The issue's priority and event level, by time left until the shutdown:

    - more than 30 days: low, warning
    - 30 days or less: medium, error
    - 7 days or less: high, fatal

    Only deprecations within the list's `DETECTION_HORIZON` get this far.

    The occurrence of each daily run sets the issue's priority, so it escalates as the
    shutdown nears, unless someone has set the priority by hand.
    """
    left = deprecation.shutdown - today
    if left <= SHUTDOWN_IMMINENT:
        return PriorityLevel.HIGH, "fatal"
    if left <= SHUTDOWN_SOON:
        return PriorityLevel.MEDIUM, "error"
    return PriorityLevel.LOW, "warning"


def build_title_and_subtitle(deprecation: Deprecation, today: date) -> tuple[str, str]:
    shutdown = deprecation.shutdown.isoformat()
    days = (deprecation.shutdown - today).days
    title = f"Agent calls {deprecation.model_id}, which shuts down on {shutdown}"
    subtitle = f"It shuts down on {shutdown}, in {days} day{'' if days == 1 else 's'}."
    if deprecation.replacement:
        subtitle += f" Recommended replacement: {deprecation.replacement}."
    return title, subtitle


def build_evidence_display(usage: DeprecatedModelUsage) -> list[IssueEvidence]:
    deprecation = usage.deprecation
    evidence = [
        IssueEvidence(name="Model", value=deprecation.model_id, important=True),
        IssueEvidence(name="Provider", value=deprecation.provider, important=False),
        IssueEvidence(
            name="Shutdown date", value=deprecation.shutdown.isoformat(), important=False
        ),
        IssueEvidence(
            name=f"Spans in the last {LOOKBACK.days} days",
            value=str(usage.span_count),
            important=False,
        ),
    ]
    if deprecation.replacement:
        evidence.append(
            IssueEvidence(
                name="Recommended replacement", value=deprecation.replacement, important=False
            )
        )
    if deprecation.url:
        evidence.append(
            IssueEvidence(name="Deprecation notice", value=deprecation.url, important=False)
        )
    return evidence


def send_deprecated_model_occurrence(usage: DeprecatedModelUsage, now: datetime) -> None:
    deprecation = usage.deprecation
    today = now.date()
    reported_models = sorted(usage.reported_models)
    priority, level = get_severity(deprecation, today)
    title, subtitle = build_title_and_subtitle(deprecation, today)

    event_id = uuid4().hex
    event_data: dict[str, Any] = {
        "event_id": event_id,
        "project_id": usage.project.id,
        # The event schema requires a platform, and projects can have none.
        "platform": usage.project.platform or "other",
        "timestamp": now.isoformat(),
        "received": now.isoformat(),
        "level": level,
        "tags": {"gen_ai.request.model": reported_models[0]},
    }
    if usage.trace_id:
        event_data["contexts"] = {"trace": {"trace_id": usage.trace_id, "type": "trace"}}

    occurrence = IssueOccurrence(
        id=uuid4().hex,
        event_id=event_id,
        project_id=usage.project.id,
        fingerprint=build_fingerprint(deprecation.model_id),
        issue_title=title,
        subtitle=subtitle,
        resource_id=None,
        evidence_data={
            "model_id": deprecation.model_id,
            "reported_models": reported_models,
            "provider": deprecation.provider,
            "shutdown_date": deprecation.shutdown.isoformat(),
            "replacement": deprecation.replacement,
            "url": deprecation.url,
            "span_count": usage.span_count,
        },
        evidence_display=build_evidence_display(usage),
        type=DeprecatedAIModelGroupType,
        detection_time=now,
        culprit=deprecation.model_id,
        level=level,
        priority=priority,
    )
    produce_occurrence_to_kafka(
        payload_type=PayloadType.OCCURRENCE, occurrence=occurrence, event_data=event_data
    )
