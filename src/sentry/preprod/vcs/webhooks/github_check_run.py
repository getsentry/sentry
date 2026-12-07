from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from django.db.models import F, Window
from django.db.models.functions import RowNumber

from sentry import analytics
from sentry.integrations.github.webhook_types import GithubWebhookType
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.utils.scm_actors import find_user_for_scm_actor
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.preprod.analytics import PreprodStatusCheckApprovalCreatedEvent
from sentry.preprod.approvals import approval_matches, can_approve, get_approval_result
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.vcs.status_checks.size.tasks import (
    APPROVE_SIZE_ACTION_IDENTIFIER,
    create_preprod_status_check_task,
)
from sentry.preprod.vcs.status_checks.snapshots.tasks import (
    APPROVE_SNAPSHOT_ACTION_IDENTIFIER,
)
from sentry.preprod.vcs.tasks import update_preprod_snapshot_vcs
from sentry.utils import metrics

logger = logging.getLogger(__name__)


class Log(StrEnum):
    APPROVE_ACTION_RECEIVED = "preprod.webhook.check_run.approve_action_received"
    MISSING_EXTERNAL_ID = "preprod.webhook.check_run.missing_external_id"
    INVALID_EXTERNAL_ID = "preprod.webhook.check_run.invalid_external_id"
    ARTIFACT_NOT_FOUND = "preprod.webhook.check_run.artifact_not_found"
    APPROVAL_ALREADY_EXISTS = "preprod.webhook.check_run.approval_already_exists"
    APPROVALS_CREATED = "preprod.webhook.check_run.approvals_created"
    UNKNOWN_IDENTIFIER = "preprod.webhook.check_run.unknown_identifier"


class GitHubCheckRunAction(StrEnum):
    REQUESTED_ACTION = "requested_action"


def handle_preprod_check_run_event(
    *,
    github_event: GithubWebhookType,
    event: Mapping[str, Any],
    organization: Organization,
    repo: Repository,
    integration: RpcIntegration | None = None,
    **kwargs: Any,
) -> None:
    """
    Handle GitHub check_run webhook events for preprod size approval actions.

    Args:
        github_event: The GitHub webhook event type from X-GitHub-Event header
        event: The webhook event payload
        organization: The Sentry organization receiving the webhook
        repo: The repository the webhook is for
        integration: The GitHub integration, used to map the approver to a Sentry user
        **kwargs: Additional keyword arguments
    """
    if github_event != GithubWebhookType.CHECK_RUN:
        return

    action = event.get("action")
    if action != GitHubCheckRunAction.REQUESTED_ACTION:
        return

    requested_action = event.get("requested_action", {})
    identifier = requested_action.get("identifier")

    if identifier not in (APPROVE_SIZE_ACTION_IDENTIFIER, APPROVE_SNAPSHOT_ACTION_IDENTIFIER):
        return

    check_run = event.get("check_run", {})
    external_id = check_run.get("external_id")
    sender = event.get("sender", {})

    extra = {
        "organization_id": organization.id,
        "external_id": external_id,
        "sender_id": sender.get("id"),
        "action": action,
        "identifier": identifier,
    }

    logger.info(Log.APPROVE_ACTION_RECEIVED, extra=extra)

    if not external_id:
        logger.warning(Log.MISSING_EXTERNAL_ID, extra=extra)
        metrics.incr(Log.MISSING_EXTERNAL_ID)
        return

    try:
        artifact_id = int(external_id)
    except (ValueError, TypeError):
        logger.warning(
            Log.INVALID_EXTERNAL_ID,
            extra={**extra, "external_id_raw": external_id},
        )
        metrics.incr(Log.INVALID_EXTERNAL_ID)
        return

    try:
        artifact = PreprodArtifact.objects.select_related(
            "project__organization", "commit_comparison"
        ).get(id=artifact_id, project__organization=organization)
    except PreprodArtifact.DoesNotExist:
        logger.warning(
            Log.ARTIFACT_NOT_FOUND,
            extra={**extra, "preprod_artifact_id": artifact_id},
        )
        metrics.incr(Log.ARTIFACT_NOT_FOUND)
        return

    sibling_artifacts = artifact.get_sibling_artifacts_for_commit()
    if not sibling_artifacts:
        sibling_artifacts = [artifact]

    approved_ids: list[int] = []
    github_user_info = {"github": {"id": sender.get("id"), "login": sender.get("login")}}
    sentry_user = (
        find_user_for_scm_actor(
            organization_id=organization.id,
            integration_id=integration.id,
            username=sender["login"],
            external_id=sender.get("id"),
        )
        if integration is not None and sender.get("login")
        else None
    )

    # Determine feature type based on the action identifier
    product_name: Literal["size", "snapshots"]
    if identifier == APPROVE_SIZE_ACTION_IDENTIFIER:
        feature_type = PreprodComparisonApproval.FeatureType.SIZE
        product_name = "size"
    elif identifier == APPROVE_SNAPSHOT_ACTION_IDENTIFIER:
        feature_type = PreprodComparisonApproval.FeatureType.SNAPSHOTS
        product_name = "snapshots"
    else:
        logger.warning(
            Log.UNKNOWN_IDENTIFIER,
            extra={**extra, "identifier": identifier},
        )
        metrics.incr(Log.UNKNOWN_IDENTIFIER)
        return

    # Single query: get latest approval per artifact using window function
    sibling_ids = [s.id for s in sibling_artifacts]
    latest_approvals_qs = (
        PreprodComparisonApproval.objects.filter(
            preprod_artifact_id__in=sibling_ids,
            preprod_feature_type=feature_type,
        )
        .annotate(
            row_num=Window(
                expression=RowNumber(),
                partition_by=[F("preprod_artifact_id")],
                order_by=["-id"],
            )
        )
        .filter(row_num=1)
    )

    latest_approval_by_artifact = {
        approval.preprod_artifact_id: approval for approval in latest_approvals_qs
    }

    for sibling in sibling_artifacts:
        latest_approval = latest_approval_by_artifact.get(sibling.id)
        result = get_approval_result(sibling, feature_type)

        if latest_approval:
            existing_github_id = (latest_approval.extras or {}).get("github", {}).get("id")
            if existing_github_id == sender.get("id") and approval_matches(latest_approval, result):
                logger.info(
                    Log.APPROVAL_ALREADY_EXISTS,
                    extra={**extra, "sibling_artifact_id": sibling.id},
                )
                continue

        if not can_approve(sibling, feature_type):
            continue

        PreprodComparisonApproval.objects.create(
            preprod_artifact=sibling,
            preprod_feature_type=feature_type,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
            approved_at=datetime.now(timezone.utc),
            # The github extras stay even when mapped: the duplicate check above
            # keys on the GitHub id.
            approved_by_id=sentry_user.id if sentry_user else None,
            extras={**github_user_info, "result": result},
        )
        approved_ids.append(sibling.id)

    if approved_ids:
        PreprodComparisonApproval.objects.filter(
            preprod_artifact_id__in=approved_ids,
            preprod_feature_type=feature_type,
            approval_status=PreprodComparisonApproval.ApprovalStatus.NEEDS_APPROVAL,
        ).delete()

    logger.info(
        Log.APPROVALS_CREATED,
        extra={
            **extra,
            "preprod_artifact_id": artifact_id,
            "sibling_count": len(sibling_artifacts),
            "approvals_created": len(approved_ids),
        },
    )
    metrics.incr(
        Log.APPROVALS_CREATED,
        amount=len(approved_ids),
    )

    if approved_ids:
        analytics.record(
            PreprodStatusCheckApprovalCreatedEvent(
                organization_id=organization.id,
                project_id=artifact.project_id,
                artifact_id=artifact.id,
                product=product_name,
                source="vcs",
            )
        )

    for refresh_id in approved_ids or [artifact.id]:
        if feature_type == PreprodComparisonApproval.FeatureType.SIZE:
            create_preprod_status_check_task(
                preprod_artifact_id=refresh_id,
                caller="github_approve_webhook",
            )
        else:
            update_preprod_snapshot_vcs(
                preprod_artifact_id=refresh_id,
                caller="github_approve_webhook",
            )
