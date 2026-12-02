from __future__ import annotations

from datetime import timedelta
from typing import assert_never

from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.snapshots.constants import MISSING_BASE_GRACE_PERIOD_SECONDS
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.vcs.status_checks.size.rules import get_status_check_rules
from sentry.preprod.vcs.status_checks.size.tasks import evaluate_size_and_format_messages


def can_approve(
    artifact: PreprodArtifact, feature_type: PreprodComparisonApproval.FeatureType
) -> bool:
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
