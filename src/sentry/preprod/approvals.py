from __future__ import annotations

from typing import assert_never

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.size_analysis.status import get_size_status
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.vcs.status_checks.size.rules import get_status_checks_enabled


def can_approve(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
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
