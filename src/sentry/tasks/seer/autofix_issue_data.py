from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Literal

from django.db.models import F, Window
from django.db.models.functions import PercentRank
from django.utils import timezone
from pydantic import BaseModel, Field
from taskbroker_client.retry import Retry

from sentry import features
from sentry.models.organization import Organization, OrganizationStatus
from sentry.ratelimits import backend as ratelimiter
from sentry.seer.models.autofix_issue_data import SeerAutofixIssueData
from sentry.seer.models.workflow import SeerWorkflowRun, SeerWorkflowStrategy
from sentry.seer.oneshot import run_oneshot
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils import metrics
from sentry.utils.hashlib import md5_text
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)

FEATURE_FLAG = "organizations:seer-fixability-training-data"
MAX_REVIEWS_PER_ORG_PER_RUN = 20
ISSUES_PER_JUDGE_TASK = 10
ORG_STAGGER_SPREAD_DURATION = timedelta(hours=1)
I64_MIN = -(2**63)
I64_MAX = 2**63 - 1


class JudgeResponse(BaseModel):
    verdict: Literal["fixable", "not_fixable", "uncertain"]
    confidence: Literal["high", "medium", "low"]
    reason: str = Field(min_length=1, max_length=2048)
    model: str = Field(min_length=1)


def _stringify_big_ints(value: Any) -> Any:
    """Convert ints outside the signed 64-bit range to strings.

    ``raw_issue_data`` is stored via the stdlib JSON encoder and may contain
    arbitrary-precision integers from event payloads, which orjson (used to
    encode Seer requests) cannot serialize.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if I64_MIN <= value <= I64_MAX else str(value)
    if isinstance(value, dict):
        return {k: _stringify_big_ints(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stringify_big_ints(v) for v in value]
    return value


def _select_candidates(organization_id: int) -> list[SeerAutofixIssueData]:
    # Randomly sample 20 of the issues from bottom 50% of the fixability score
    rows = (
        SeerAutofixIssueData.objects.filter(
            organization_id=organization_id,
            judge_review__isnull=True,
            group__seer_fixability_score__isnull=False,
        )
        .exclude(raw_issue_data__status="pr_merged")
        .select_related("group")
        .annotate(
            score_percentile=Window(
                expression=PercentRank(),
                order_by=F("group__seer_fixability_score").asc(),
            )
        )
    )
    return list(rows.filter(score_percentile__lte=0.5).order_by("?")[:MAX_REVIEWS_PER_ORG_PER_RUN])


@instrumented_task(
    name="sentry.tasks.seer.autofix_issue_data.schedule_judging",
    namespace=seer_tasks,
    processing_deadline_duration=10 * 60,
)
def schedule_judging() -> None:
    """Twice-daily cron entry point for negative-label curation.

    Finds orgs that had an agentic triage run in the last 48 hours, keeps those that
    are active and have the feature flag, and dispatches one
    `schedule_judging_for_org` task per org. That task samples the org's
    unreviewed rows and fans out the per-issue Opus judge calls. The 48-hour
    window covers a missed daily run without scanning every organization.
    """
    organization_ids = (
        SeerWorkflowRun.objects.filter(
            workflow_config__strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE,
            date_added__gte=timezone.now() - timedelta(hours=48),
        )
        .values_list("organization_id", flat=True)
        .distinct()
    )
    organizations = Organization.objects.filter(
        id__in=organization_ids, status=OrganizationStatus.ACTIVE
    )
    spread_seconds = int(ORG_STAGGER_SPREAD_DURATION.total_seconds())
    for organization in (org for org in organizations if features.has(FEATURE_FLAG, org)):
        delay = int(md5_text(str(organization.id)).hexdigest(), 16) % spread_seconds
        schedule_judging_for_org.apply_async(
            args=[organization.id],
            headers={"sentry-propagate-traces": False},
            countdown=delay,
        )


@instrumented_task(
    name="sentry.tasks.seer.autofix_issue_data.schedule_judging_for_org",
    namespace=seer_tasks,
    processing_deadline_duration=5 * 60,
)
def schedule_judging_for_org(organization_id: int, *args: Any, **kwargs: Any) -> None:
    organization = Organization.objects.get_or_none(id=organization_id)
    if organization is None or not features.has(FEATURE_FLAG, organization):
        return

    issues: list[tuple[int, str]] = []
    for issue_data in _select_candidates(organization.id):
        event_id = issue_data.raw_issue_data.get("event_id")
        if not isinstance(event_id, str):
            continue
        if ratelimiter.is_limited(
            f"autofix_issue_data_judge:org:{organization.id}",
            limit=MAX_REVIEWS_PER_ORG_PER_RUN,
            window=12 * 60 * 60,
        ):
            break
        issues.append((issue_data.id, event_id))
    for start in range(0, len(issues), ISSUES_PER_JUDGE_TASK):
        judge_issue_data.apply_async(
            args=[issues[start : start + ISSUES_PER_JUDGE_TASK]],
            headers={"sentry-propagate-traces": False},
        )


@instrumented_task(
    name="sentry.tasks.seer.autofix_issue_data.judge",
    namespace=seer_tasks,
    processing_deadline_duration=10 * 60,
    retry=Retry(times=2, delay=30, on=(Exception,)),
)
def judge_issue_data(issues: list[tuple[int, str]], *args: Any, **kwargs: Any) -> None:
    failed = False
    for issue_data_id, event_id in issues:
        try:
            _judge_issue(issue_data_id, event_id)
        except Exception:
            logger.exception(
                "autofix_issue_data.judge.failed", extra={"issue_data_id": issue_data_id}
            )
            failed = True
    if failed:
        raise RuntimeError("Some autofix issue data judge calls failed")


def _judge_issue(issue_data_id: int, event_id: str) -> None:
    issue_data = (
        SeerAutofixIssueData.objects.select_related("organization")
        .filter(id=issue_data_id)
        .get_or_none()
    )
    if issue_data is None or not features.has(FEATURE_FLAG, issue_data.organization):
        return
    if issue_data.judge_review is not None:
        return
    if issue_data.raw_issue_data.get("event_id") != event_id:
        metrics.incr("autofix_issue_data.judge.skipped", tags={"reason": "stale_event"})
        return

    with viewer_context_scope(
        ViewerContext(
            actor=Actor(type=ActorType.SYSTEM), organization_id=issue_data.organization_id
        )
    ):
        result = JudgeResponse.parse_obj(
            run_oneshot(
                "autofix_issue_data_judge",
                {"issue_data": _stringify_big_ints(issue_data.raw_issue_data)},
                issue_data.organization,
                timeout=30,
            )
        )
    reviewed_at = timezone.now()

    updated = SeerAutofixIssueData.objects.filter(
        id=issue_data.id,
        judge_review__isnull=True,
        raw_issue_data__event_id=event_id,
    ).update(
        judge_review={
            "reviewer": "llm_judge",
            "verdict": result.verdict,
            "confidence": result.confidence,
            "reason": result.reason,
            "model": result.model,
            "prompt_version": "2",
            "reviewed_at": reviewed_at.isoformat(),
            "reviewed_event_id": event_id,
        },
        date_updated=reviewed_at,
    )
    metrics.incr(
        "autofix_issue_data.judge.completed" if updated else "autofix_issue_data.judge.skipped",
        tags={} if updated else {"reason": "stale_event"},
    )
