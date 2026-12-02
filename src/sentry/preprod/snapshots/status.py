from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import PreprodArtifact
from sentry.preprod.snapshots.constants import MISSING_BASE_GRACE_PERIOD_SECONDS
from sentry.preprod.vcs.status_checks.snapshots.config import get_snapshot_approval_policy
from sentry.preprod.vcs.status_checks.snapshots.tasks import evaluate_snapshot_status


def get_snapshot_status(artifact: PreprodArtifact) -> StatusCheckStatus | None:
    approval_policy = get_snapshot_approval_policy(artifact.project)
    if not approval_policy.enabled:
        return None

    commit_comparison = artifact.commit_comparison
    if (
        not commit_comparison
        or not commit_comparison.head_sha
        or not commit_comparison.head_repo_name
    ):
        return None

    is_timeout_check = artifact.date_added <= timezone.now() - timedelta(
        seconds=MISSING_BASE_GRACE_PERIOD_SECONDS
    )
    evaluation = evaluate_snapshot_status(
        artifact.project,
        commit_comparison,
        [artifact],
        approval_policy.criteria,
        is_timeout_check,
    )
    return evaluation.status if evaluation else None
