import logging
from typing import Any

from django.dispatch import receiver

from sentry import features
from sentry.integrations.services.integration import integration_service
from sentry.investigations.services.action_kinds.connect_telemetry import (
    telemetry_provider_for_integration,
)
from sentry.models.group import Group
from sentry.models.project import Project
from sentry.seer.autofix.constants import SeerAutomationSource
from sentry.seer.autofix.trigger import is_issue_eligible_for_seer_automation
from sentry.seer.autofix.utils import is_seer_seat_or_token_billed_enabled
from sentry.seer.entrypoints.slack.cache import SlackScmWaitingChats
from sentry.seer.entrypoints.slack.tasks import resume_after_scm_connect
from sentry.signals import integration_added, issue_assigned, repos_changed
from sentry.tasks.seer.autofix import summarize_issue
from sentry.tasks.seer.investigation import mark_investigation_telemetry_connected
from sentry.utils.cache import cache

logger = logging.getLogger(__name__)


@receiver(issue_assigned, weak=False)
def dispatch_first_assignment_summary(
    project: Project,
    group: Group,
    is_first_assignment: bool = False,
    **kwargs: Any,
) -> None:
    if not is_first_assignment or not features.has(
        "organizations:issue-summary-on-first-assignment", project.organization
    ):
        return

    if is_seer_seat_or_token_billed_enabled(project.organization):
        logger.info(
            "seer.issue_summary.first_assignment.skipped_seat_based_seer",
            extra={
                "organization_id": project.organization_id,
                "project_id": project.id,
                "group_id": group.id,
            },
        )
        return
    if is_issue_eligible_for_seer_automation(group):
        logger.info(
            "seer.issue_summary.first_assignment.skipped_automation_eligible",
            extra={
                "organization_id": project.organization_id,
                "project_id": project.id,
                "group_id": group.id,
            },
        )
        return

    summarize_issue.delay(
        group.id,
        source=SeerAutomationSource.FIRST_ASSIGNMENT.value,
    )
    logger.info(
        "seer.issue_summary.first_assignment.enqueued",
        extra={
            "organization_id": project.organization_id,
            "project_id": project.id,
            "group_id": group.id,
        },
    )


@receiver(integration_added, weak=False, dispatch_uid="investigations.telemetry_connected")
def apply_investigation_connect_requests(
    integration_id: int, organization_id: int, user_id: int | None = None, **kwargs: Any
) -> None:
    integration = integration_service.get_integration(integration_id=integration_id)
    provider = (
        telemetry_provider_for_integration(integration.provider)
        if integration is not None
        else None
    )
    if provider is None:
        return
    mark_investigation_telemetry_connected.delay(
        organization_id=organization_id, provider=provider, user_id=user_id
    )


@receiver([repos_changed, integration_added], weak=False, dispatch_uid="seer.resume_scm_chats")
def resume_chats_waiting_for_scm(organization_id: int, **kwargs: Any) -> None:
    chats = SlackScmWaitingChats.get(organization_id)
    if chats and cache.add(f"seer:resume_scm_chats:{organization_id}", True, timeout=2):
        for chat in chats:
            resume_after_scm_connect.apply_async(args=[organization_id, chat], countdown=2)
