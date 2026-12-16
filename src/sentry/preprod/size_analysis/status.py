from __future__ import annotations

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.approvals import has_matching_approval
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
    if evaluation.rule_status is None and has_matching_approval(
        artifact, PreprodComparisonApproval.FeatureType.SIZE
    ):
        return StatusCheckStatus.SUCCESS
    if evaluation.missing_base and evaluation.rule_status == StatusCheckStatus.SUCCESS:
        return None
    return evaluation.rule_status
