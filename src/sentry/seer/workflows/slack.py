"""Deliver a configured automation run's Slack announcement."""

import logging

from taskbroker_client.retry import Retry

from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.slack.integration import SlackIntegration
from sentry.integrations.slack.utils.channel import is_input_a_user_id
from sentry.integrations.types import IntegrationProviderSlug
from sentry.locks import locks
from sentry.notebooks.models import Notebook
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.registry import provider_registry
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.notifications.platform.templates.seer import (
    SeerAutomationRunStarted,
    SeerAutomationRunStartedTemplate,
)
from sentry.notifications.platform.threading import ThreadingService
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.seer.models.workflow import (
    SeerWorkflowRun,
    SeerWorkflowRunExtras,
    WorkflowSlackDestination,
)
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)


class RetrySlackAnnouncement(Exception):
    """Slack explicitly rejected the request with a transient error."""


def _sync_parent(run: SeerWorkflowRun, destination: WorkflowSlackDestination, name: str) -> bool:
    """Post the run's message, or update the existing one if the run has new investigations."""
    existing = ThreadingService.get_threads_for_object(
        object_type=NotificationThreadObjectType.SEER_WORKFLOW_RUN,
        object_id=run.id,
        provider_key=NotificationProviderKey.SLACK,
    )
    investigations = list(
        Notebook.objects.filter(
            workflow_output_links__execution__run=run, organization_id=run.organization_id
        )
        .distinct()
        .order_by("id")
    )
    investigation_ids = [investigation.id for investigation in investigations]
    if existing and all(
        thread.provider_data.get("investigation_ids") == investigation_ids for thread in existing
    ):
        return True
    active = integration_service.organization_context(
        organization_id=run.organization_id, integration_id=destination.integration_id
    ).active()
    if active is None or active[0].provider != IntegrationProviderSlug.SLACK:
        logger.info("seer.workflow.slack.installation_unavailable", extra={"run_id": run.id})
        return bool(existing)
    organization = run.organization
    automation_path = (
        f"/organizations/{organization.slug}/seer/automations/{run.workflow_config_id}/"
    )
    data = SeerAutomationRunStarted(
        organization_id=organization.id,
        automation_name=name,
        automation_url=organization.absolute_url(automation_path),
        runs_url=organization.absolute_url(f"{automation_path}runs/"),
        investigation_urls=[investigation.get_absolute_url() for investigation in investigations],
    )
    renderable, _ = NotificationService.render_template(
        data=data,
        template=SeerAutomationRunStartedTemplate(),
        provider=provider_registry.get(NotificationProviderKey.SLACK),
    )
    installation = SlackIntegration(model=active[0], organization_id=organization.id)
    if existing:
        for thread in existing:
            _update_parent(installation, run, thread, renderable, investigation_ids)
        return True
    target = IntegrationNotificationTarget(
        provider_key=NotificationProviderKey.SLACK,
        resource_type=(
            NotificationTargetResourceType.DIRECT_MESSAGE
            if is_input_a_user_id(destination.channel_id)
            else NotificationTargetResourceType.CHANNEL
        ),
        resource_id=destination.channel_id,
        integration_id=destination.integration_id,
        organization_id=organization.id,
    )
    try:
        response = installation.send_notification(target, renderable)
    except IntegrationError as exc:
        if _is_transient(exc):
            raise RetrySlackAnnouncement from exc
        logger.warning(
            "seer.workflow.slack.send_failed",
            extra={"run_id": run.id, "error_code": exc.error_code},
            exc_info=True,
        )
        return False
    except ValueError:
        logger.info(
            "seer.workflow.slack.client_unavailable",
            extra={"run_id": run.id, "integration_id": destination.integration_id},
        )
        return False
    except OSError:
        # A lost response can mean Slack already created the parent.
        logger.exception("seer.workflow.slack.announcement_unconfirmed", extra={"run_id": run.id})
        return False
    ts = response.get("ts")
    # For a DM, Slack accepts the user ID but returns the conversation ID for replies.
    conversation_id = response.get("channel")
    if not ts or not conversation_id:
        logger.warning("seer.workflow.slack.missing_thread", extra={"run_id": run.id})
        return False
    ThreadingService.store_new_thread(
        threading_config={
            "key_type": NotificationSource.SEER_AUTOMATION_RUN_STARTED,
            "key_data": {"run_id": run.id, "integration_id": destination.integration_id},
            "provider_key": NotificationProviderKey.SLACK,
            "target_id": conversation_id,
            "thread_identifier": ts,
            "provider_data": {"investigation_ids": investigation_ids},
            "object_type": NotificationThreadObjectType.SEER_WORKFLOW_RUN,
            "object_id": run.id,
            "integration_id": destination.integration_id,
        },
        external_message_id=ts,
    )
    return True


def _update_parent(
    installation: SlackIntegration,
    run: SeerWorkflowRun,
    thread: NotificationThread,
    renderable: SlackRenderable,
    investigation_ids: list[int],
) -> None:
    try:
        installation.update_message(
            channel_id=thread.target_id,
            message_ts=thread.thread_identifier,
            renderable=renderable,
        )
    except IntegrationError as exc:
        if _is_transient(exc):
            raise RetrySlackAnnouncement from exc
        logger.warning(
            "seer.workflow.slack.update_failed",
            extra={"run_id": run.id, "error_code": exc.error_code},
            exc_info=True,
        )
        return
    except ValueError:
        logger.info(
            "seer.workflow.slack.client_unavailable",
            extra={"run_id": run.id, "integration_id": thread.integration_id},
        )
        return
    thread.update(provider_data={**thread.provider_data, "investigation_ids": investigation_ids})


def _is_transient(exc: IntegrationError) -> bool:
    return exc.error_code == 429 or exc.message in ("ratelimited", "internal_error")


@instrumented_task(
    name="sentry.seer.workflows.slack.announce_workflow_run",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=4, delay=15, on=(UnableToAcquireLock, RetrySlackAnnouncement)),
    silo_mode=SiloMode.CELL,
)
def announce_workflow_run(*, organization_id: int, run_id: int) -> None:
    from sentry.seer.entrypoints.operator import process_investigation_updates

    run = SeerWorkflowRun.objects.select_related("organization").get_or_none(
        id=run_id, organization_id=organization_id
    )
    if run is None:
        return
    snapshot = SeerWorkflowRunExtras.parse_obj(run.extras).snapshot
    if snapshot.slack_destination is None:
        return
    with locks.get(
        f"seer:workflow:slack:{run.id}", duration=60, name="seer_workflow_slack"
    ).acquire():
        if not _sync_parent(
            run, snapshot.slack_destination, snapshot.automation_name or "Seer automation"
        ):
            return
    investigations = (
        SeerWorkflowOutputLink.objects.filter(
            execution__run=run, notebook__organization_id=organization_id
        )
        .values_list("notebook_id", flat=True)
        .distinct()
    )
    for investigation_id in investigations:
        process_investigation_updates.delay(investigation_id=investigation_id)
