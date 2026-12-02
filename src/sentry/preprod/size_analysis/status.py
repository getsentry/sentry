from __future__ import annotations

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.vcs.status_checks.size.rules import (
    get_status_check_rules,
    get_status_checks_enabled,
)
from sentry.preprod.vcs.status_checks.size.tasks import evaluate_size_and_format_messages


def get_size_status(artifact: PreprodArtifact) -> StatusCheckStatus | None:
    if not get_status_checks_enabled(artifact.project):
        return None

    evaluation = evaluate_size_and_format_messages(
        artifact.project, [artifact], get_status_check_rules(artifact.project)
    )
    if (
        evaluation.rule_status is None
        and PreprodComparisonApproval.objects.filter(
            preprod_artifact_id=artifact.id,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        ).exists()
    ):
        return StatusCheckStatus.SUCCESS
    if evaluation.missing_base and evaluation.rule_status == StatusCheckStatus.SUCCESS:
        return None
    return evaluation.rule_status
