from __future__ import annotations

from typing import assert_never

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodComparisonApproval,
)
from sentry.preprod.snapshots.models import PreprodSnapshotComparison
from sentry.preprod.vcs.status_checks.size.rules import (
    get_status_check_rules,
    get_status_checks_enabled,
)
from sentry.preprod.vcs.status_checks.size.types import StatusCheckRule


def can_approve(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
    from sentry.preprod.size_analysis.status import get_size_status
    from sentry.preprod.snapshots.status import get_snapshot_status

    if feature_type == PreprodComparisonApproval.FeatureType.SNAPSHOTS:
        return get_snapshot_status(artifact) not in (
            StatusCheckStatus.IN_PROGRESS,
            StatusCheckStatus.SUCCESS,
        )
    elif feature_type == PreprodComparisonApproval.FeatureType.SIZE:
        return (
            get_status_checks_enabled(artifact.project)
            and artifact.preprodartifactsizemetrics_set.exists()
            and get_size_status(artifact) in (StatusCheckStatus.ACTION_REQUIRED, None)
        )
    else:
        assert_never(feature_type)


def snapshot_approval_result(comparison: PreprodSnapshotComparison | None) -> dict[str, object]:
    """The snapshot result an approval covers: the latest comparison and its state."""
    if comparison is None:
        return {"comparison_id": None}
    return {"comparison_id": comparison.id, "state": comparison.state}


def size_approval_result(
    size_metrics: list[PreprodArtifactSizeMetrics],
    base_size_metrics: list[PreprodArtifactSizeMetrics] | None,
    rules: list[StatusCheckRule],
) -> dict[str, object]:
    """The size result an approval covers; includes the base only if a rule compares to it."""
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
    """Load the artifact's current result for the given feature type."""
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
    """Whether the approval covers this result; approvals saved without one always match."""
    saved_result = (approval.extras or {}).get("result")
    return saved_result is None or saved_result == result


def has_matching_approval(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
    """Whether any approval on the artifact covers its current result."""
    result = get_approval_result(artifact, feature_type)
    return any(
        approval_matches(approval, result)
        for approval in PreprodComparisonApproval.objects.filter(
            preprod_artifact=artifact,
            preprod_feature_type=feature_type,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )
    )
