from __future__ import annotations

from datetime import timedelta
from typing import assert_never

from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodComparisonApproval,
)
from sentry.preprod.snapshots.constants import MISSING_BASE_GRACE_PERIOD_SECONDS
from sentry.preprod.snapshots.models import PreprodSnapshotComparison
from sentry.preprod.vcs.status_checks.size.rules import get_status_check_rules
from sentry.preprod.vcs.status_checks.size.types import StatusCheckRule


def can_approve(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
    from sentry.preprod.snapshots.status import get_snapshot_status
    from sentry.preprod.vcs.status_checks.size.tasks import evaluate_size_and_format_messages

    if feature_type == PreprodComparisonApproval.FeatureType.SNAPSHOTS:
        return get_snapshot_status(artifact) not in (
            StatusCheckStatus.IN_PROGRESS,
            StatusCheckStatus.SUCCESS,
        )
    elif feature_type == PreprodComparisonApproval.FeatureType.SIZE:
        rules = get_status_check_rules(artifact.project)
        evaluation = evaluate_size_and_format_messages(artifact.project, [artifact], rules)
        if evaluation.rule_status == StatusCheckStatus.ACTION_REQUIRED:
            return True
        if evaluation.missing_base:
            return artifact.date_added < timezone.now() - timedelta(
                seconds=MISSING_BASE_GRACE_PERIOD_SECONDS
            )
        return (
            bool(rules) and evaluation.rule_status is None and bool(evaluation.evaluated_artifacts)
        )
    else:
        assert_never(feature_type)


def snapshot_approval_result(comparison: PreprodSnapshotComparison | None) -> dict[str, object]:
    if comparison is None:
        return {"comparison_id": None}
    return {"comparison_id": comparison.id, "state": comparison.state}


def size_approval_result(
    size_metrics: list[PreprodArtifactSizeMetrics],
    base_size_metrics: list[PreprodArtifactSizeMetrics] | None,
    rules: list[StatusCheckRule],
) -> dict[str, object]:
    uses_base = any(rule.measurement in ("absolute_diff", "relative_diff") for rule in rules)
    return {
        "size_analysis": sorted([m.id, m.state] for m in size_metrics),
        "base_size_analysis": (
            sorted([m.id, m.state] for m in base_size_metrics)
            if uses_base and base_size_metrics is not None
            else None
        ),
    }


def get_approval_result(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> dict[str, object]:
    if feature_type == PreprodComparisonApproval.FeatureType.SNAPSHOTS:
        return snapshot_approval_result(
            PreprodSnapshotComparison.objects.filter(
                head_snapshot_metrics__preprod_artifact=artifact
            )
            .order_by("-id")
            .first()
        )
    elif feature_type == PreprodComparisonApproval.FeatureType.SIZE:
        base_artifact = PreprodArtifact.get_base_artifacts_for_commit([artifact]).get(artifact.id)
        return size_approval_result(
            list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact)),
            (
                list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=base_artifact))
                if base_artifact
                else None
            ),
            get_status_check_rules(artifact.project),
        )
    else:
        assert_never(feature_type)


def approval_matches(approval: PreprodComparisonApproval, result: dict[str, object]) -> bool:
    saved_result = (approval.extras or {}).get("result")
    return saved_result is None or saved_result == result


def has_matching_approval(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
    result = get_approval_result(artifact, feature_type)
    return any(
        approval_matches(approval, result)
        for approval in PreprodComparisonApproval.objects.filter(
            preprod_artifact=artifact,
            preprod_feature_type=feature_type,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )
    )
