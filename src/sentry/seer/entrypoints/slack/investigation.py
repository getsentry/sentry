from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from slack_sdk.models.metadata import EventAndEntityMetadata

from sentry import features
from sentry.constants import ObjectStatus
from sentry.integrations.constants import SlackScope
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.investigations.statuses import InvestigationOrchestrationStatus
from sentry.issues.action_log.types import ActionSource
from sentry.locks import locks
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.registry import provider_registry, template_registry
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.slack.provider import SlackThreadData
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.notifications.platform.templates.seer import (
    SeerInvestigationError,
    SeerInvestigationNextStep,
    SeerInvestigationNextSteps,
    SeerInvestigationStarted,
    SeerInvestigationStatusTemplate,
)
from sentry.notifications.platform.threading import (
    INBOX_NOTEBOOK_THREAD_KEY,
    ThreadingConfig,
    ThreadingService,
    ThreadKey,
)
from sentry.notifications.platform.tracking import (
    NotificationLink,
    NotificationTrackingContext,
    record_sent,
)
from sentry.notifications.platform.types import (
    SLACK_PROVIDERS,
    NotificationData,
    NotificationProviderKey,
    NotificationSource,
    NotificationTarget,
    NotificationTargetResourceType,
)
from sentry.seer.entrypoints.cache import SeerOperatorInvestigationCache
from sentry.seer.entrypoints.metrics import (
    SlackEntrypointEventLifecycleMetric,
    SlackEntrypointInteractionType,
)
from sentry.seer.entrypoints.slack.investigation_status import (
    MetricWorkflowStatus,
    build_investigation_conclusion,
    build_investigation_status,
    load_investigation_status,
)
from sentry.seer.entrypoints.slack.messaging import (
    send_thread_update,
    update_investigation_alert_message,
)
from sentry.seer.entrypoints.slack.types import SlackThreadDetails
from sentry.seer.entrypoints.types import SeerEntrypointKey, SeerInvestigationEntrypoint
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.utils.locking import UnableToAcquireLock

if TYPE_CHECKING:
    from sentry.integrations.models.integration import Integration
    from sentry.integrations.services.integration.model import RpcIntegration
    from sentry.integrations.slack.integration import SlackIntegration
    from sentry.integrations.slack.requests.action import SlackActionRequest
    from sentry.notifications.platform.slack.provider import SlackRenderable
    from sentry.utils.locking.lock import Lock


ACTIVE_INVESTIGATION_STATUSES = (
    InvestigationOrchestrationStatus.PENDING,
    InvestigationOrchestrationStatus.PROCESSING,
    InvestigationOrchestrationStatus.AWAITING_INPUT,
)


class SlackInvestigationCachePayload(TypedDict):
    organization_id: int
    integration_id: int
    channel_id: str
    thread_ts: str
    alert_message_ts: str
    slack_user_id: str


class SlackInvestigationThreadState(TypedDict, total=False):
    """What the investigation sent in a Slack thread, kept in its NotificationThread's provider_data."""

    started_sent: bool
    status_message_ts: str | None
    last_sent_state: str | None
    final_sent: bool
    announced_run_id: str
    next_steps_sent: bool
    alert_headline: str
    alert_summary: str


class SlackInvestigationEntrypoint(
    SeerInvestigationEntrypoint[SlackInvestigationCachePayload],
):
    key = SeerEntrypointKey.SLACK
    action_source = ActionSource.SLACK

    def __init__(
        self,
        *,
        slack_request: SlackActionRequest,
        organization: Organization,
        channel_id: str,
        message_ts: str,
        slack_user_id: str,
    ):
        from sentry.integrations.slack.integration import SlackIntegration

        self.slack_request = slack_request
        self.organization = organization
        self.channel_id = channel_id
        self.message_ts = message_ts
        self.thread_ts: str = slack_request.data.get("message", {}).get("thread_ts") or message_ts
        self.slack_user_id = slack_user_id
        self.install = SlackIntegration(
            model=slack_request.integration, organization_id=organization.id
        )

    @staticmethod
    def has_access(organization: Organization) -> bool:
        return features.has("organizations:investigations-slack", organization)

    def _send_thread_update(
        self, data: NotificationData, ephemeral_user_id: str | None = None
    ) -> None:
        try:
            send_thread_update(
                install=self.install,
                thread=SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id),
                data=data,
                ephemeral_user_id=ephemeral_user_id,
            )
        except IntegrationError:
            # Already recorded by send_thread_update; it re-raises for task retries, which don't apply here.
            pass

    def on_trigger_investigation_error(self, *, error: str) -> None:
        self._send_thread_update(
            SeerInvestigationError(organization_id=self.organization.id, error_message=error),
            ephemeral_user_id=self.slack_user_id,
        )

    def on_trigger_investigation_success(self, *, investigation: Notebook) -> None:
        data = SeerInvestigationStarted(
            organization_id=self.organization.id,
            slack_user_id=self.slack_user_id,
            investigation_url=investigation.get_absolute_url(),
        )
        update_investigation_alert_message(
            request=self.slack_request,
            install=self.install,
            channel_id=self.channel_id,
            message_ts=self.message_ts,
            data=data,
        )
        try:
            with _get_investigation_lock(investigation.id).acquire():
                run = load_investigation_status(investigation)
                if run is None:
                    return
                self._send_investigation_started(
                    run=run,
                    install=self.install,
                    thread=SlackThreadDetails(channel_id=self.channel_id, thread_ts=self.thread_ts),
                    slack_user_id=self.slack_user_id,
                )
        except UnableToAcquireLock as e:
            # The operator queues an update after this callback, so let that task send it instead.
            with SlackEntrypointEventLifecycleMetric(
                interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_STARTED,
                integration_id=self.install.model.id,
                organization_id=self.organization.id,
            ).capture() as lifecycle:
                lifecycle.add_extras({"investigation_id": investigation.id})
                lifecycle.record_halt(halt_reason=e)

    def create_investigation_cache_payload(self) -> SlackInvestigationCachePayload:
        return SlackInvestigationCachePayload(
            organization_id=self.organization.id,
            integration_id=self.install.model.id,
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            alert_message_ts=self.message_ts,
            slack_user_id=self.slack_user_id,
        )

    @staticmethod
    def on_investigation_update(
        cache_payload: SlackInvestigationCachePayload | None, investigation: Notebook
    ) -> None:
        investigation_id = investigation.id
        lock = _get_investigation_lock(investigation_id)
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.UPDATE_INVESTIGATION_STATUS,
            integration_id=cache_payload["integration_id"] if cache_payload else None,
            organization_id=investigation.organization_id,
        ).capture() as lifecycle:
            lifecycle.add_extras({"investigation_id": investigation_id})
            try:
                with lock.blocking_acquire(initial_delay=0.1, timeout=10):
                    threads = _get_destination_threads(investigation)
                    if not threads and cache_payload is None:
                        return
                    run = load_investigation_status(investigation)
                    if run is None:
                        return
                    SlackInvestigationEntrypoint._send_started_to_threads(
                        cache_payload=cache_payload, run=run, threads=threads
                    )
                    if cache_payload is not None:
                        SlackInvestigationEntrypoint._update_investigation_status(
                            cache_payload=cache_payload, run=run, lifecycle=lifecycle
                        )
                    SlackInvestigationEntrypoint._send_conclusion_to_threads(
                        run=run, threads=threads
                    )
            except UnableToAcquireLock as e:
                lifecycle.record_halt(halt_reason=e)
                # The holder may have read an older run, so retry once it lets go.
                raise

    @staticmethod
    def _send_investigation_started(
        *,
        run: MetricWorkflowStatus,
        install: SlackIntegration,
        thread: SlackThreadDetails,
        slack_user_id: str | None = None,
    ) -> None:
        """Send once per destination. The caller holds the investigation lock and loads the run."""
        if run.status not in ACTIVE_INVESTIGATION_STATUSES:
            return
        investigation_thread = _get_investigation_thread(
            investigation_id=run.investigation_id,
            integration_id=install.model.id,
            channel_id=thread["channel_id"],
            thread_ts=thread["thread_ts"],
        )
        state: SlackInvestigationThreadState = investigation_thread.provider_data
        if state.get("started_sent"):
            return
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_STARTED,
            integration_id=install.model.id,
            organization_id=run.investigation.organization_id,
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {
                    "investigation_id": run.investigation_id,
                    "notification_thread_id": investigation_thread.id,
                }
            )
            data = SeerInvestigationStarted(
                organization_id=run.investigation.organization_id,
                investigation_url=run.investigation.get_absolute_url(),
                slack_user_id=slack_user_id,
            )
            if _post_in_thread(install=install, thread=thread, data=data, lifecycle=lifecycle):
                investigation_thread.update(provider_data={**state, "started_sent": True})

    @staticmethod
    def _send_started_to_threads(
        *,
        cache_payload: SlackInvestigationCachePayload | None,
        run: MetricWorkflowStatus,
        threads: list[NotificationThread],
    ) -> None:
        if run.status not in ACTIVE_INVESTIGATION_STATUSES:
            return

        destinations: dict[tuple[int, str, str], str | None] = {}
        if cache_payload is not None:
            destinations[
                (
                    cache_payload["integration_id"],
                    cache_payload["channel_id"],
                    cache_payload["thread_ts"],
                )
            ] = cache_payload["slack_user_id"]
        for thread in threads:
            if thread.integration_id is not None:
                destinations.setdefault(
                    (thread.integration_id, thread.target_id, thread.thread_identifier), None
                )

        organization_id = run.investigation.organization_id
        installs: dict[int, SlackIntegration | None] = {}
        for (integration_id, channel_id, thread_ts), slack_user_id in destinations.items():
            if integration_id not in installs:
                installs[integration_id] = _get_install(
                    integration_id=integration_id, organization_id=organization_id
                )
            install = installs[integration_id]
            if install is None:
                with SlackEntrypointEventLifecycleMetric(
                    interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_STARTED,
                    integration_id=integration_id,
                    organization_id=organization_id,
                ).capture() as lifecycle:
                    lifecycle.record_halt(halt_reason="integration_not_found")
                continue
            SlackInvestigationEntrypoint._send_investigation_started(
                run=run,
                install=install,
                thread=SlackThreadDetails(channel_id=channel_id, thread_ts=thread_ts),
                slack_user_id=slack_user_id,
            )

    @staticmethod
    def _update_investigation_status(
        *,
        cache_payload: SlackInvestigationCachePayload,
        run: MetricWorkflowStatus,
        lifecycle: EventLifecycle,
    ) -> None:
        thread = _get_investigation_thread(
            investigation_id=run.investigation_id,
            integration_id=cache_payload["integration_id"],
            channel_id=cache_payload["channel_id"],
            thread_ts=cache_payload["thread_ts"],
        )
        state: SlackInvestigationThreadState = thread.provider_data

        data, fingerprint = build_investigation_status(
            investigation=run.investigation,
            projection=run.projection,
            phase=run.phase,
            status=run.status,
            updated_at=run.date_updated,
        )
        send_conclusion = (
            run.status == InvestigationOrchestrationStatus.COMPLETED and not state.get("final_sent")
        )
        if fingerprint == state.get("last_sent_state") and not send_conclusion:
            return

        install = _get_install(
            integration_id=cache_payload["integration_id"],
            organization_id=cache_payload["organization_id"],
        )
        if install is None:
            lifecycle.record_halt(halt_reason="integration_not_found")
            return

        new_state = state
        if fingerprint != state.get("last_sent_state"):
            renderable, links = NotificationService.render_template(
                data=data,
                template=SeerInvestigationStatusTemplate(),
                provider=provider_registry.get(NotificationProviderKey.SLACK),
            )
            status_message_ts = state.get("status_message_ts")
            try:
                if status_message_ts:
                    install.update_message(
                        channel_id=cache_payload["channel_id"],
                        message_ts=status_message_ts,
                        renderable=renderable,
                    )
                else:
                    response = install.send_threaded_message(
                        channel_id=cache_payload["channel_id"],
                        renderable=renderable,
                        thread_ts=cache_payload["thread_ts"],
                    )
                    status_message_ts = response.get("ts") if response is not None else None
            except (IntegrationError, IntegrationConfigurationError) as e:
                lifecycle.record_halt(halt_reason=e)
            else:
                _record_sent(data=data, links=links)
                new_state = {
                    **new_state,
                    "status_message_ts": status_message_ts,
                    "last_sent_state": fingerprint,
                }

        if send_conclusion and SlackInvestigationEntrypoint._send_investigation_conclusion(
            run=run, install=install, cache_payload=cache_payload
        ):
            new_state = {**new_state, "final_sent": True}

        if new_state != state:
            thread.update(provider_data=new_state)
            # The cache is how updates find this thread, so keep it alive while the thread changes.
            SeerOperatorInvestigationCache[SlackInvestigationCachePayload].set(
                entrypoint_key=str(SlackInvestigationEntrypoint.key),
                investigation_id=run.investigation_id,
                cache_payload=cache_payload,
            )

    @staticmethod
    def _send_investigation_conclusion(
        *,
        run: MetricWorkflowStatus,
        install: SlackIntegration,
        cache_payload: SlackInvestigationCachePayload,
    ) -> bool:
        """Posts the report text in the thread. Returns False if Slack did not accept the message."""
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_CONCLUSION,
            integration_id=cache_payload["integration_id"],
            organization_id=cache_payload["organization_id"],
        ).capture() as lifecycle:
            lifecycle.add_extras({"investigation_id": run.investigation_id})
            data = build_investigation_conclusion(run)
            if data is None:
                return True
            return _post_in_thread(
                install=install,
                thread=SlackThreadDetails(
                    thread_ts=cache_payload["thread_ts"], channel_id=cache_payload["channel_id"]
                ),
                data=data,
                lifecycle=lifecycle,
            )

    @staticmethod
    def _send_conclusion_to_threads(
        *, run: MetricWorkflowStatus, threads: list[NotificationThread]
    ) -> None:
        """
        Posts the conclusion of a completed investigation in each subscribed Slack thread
        that doesn't have it yet.
        """
        if run.status != InvestigationOrchestrationStatus.COMPLETED:
            return
        organization_id = run.investigation.organization_id
        if not threads:
            return
        data = build_investigation_conclusion(run)
        if data is None:
            return

        installs: dict[int, SlackIntegration | None] = {}
        for thread in threads:
            integration_id = thread.integration_id
            if integration_id is None:
                continue
            investigation_thread = _get_investigation_thread(
                investigation_id=run.investigation_id,
                integration_id=integration_id,
                channel_id=thread.target_id,
                thread_ts=thread.thread_identifier,
            )
            state: SlackInvestigationThreadState = investigation_thread.provider_data
            if state.get("final_sent"):
                continue
            with SlackEntrypointEventLifecycleMetric(
                interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_CONCLUSION,
                integration_id=integration_id,
                organization_id=organization_id,
            ).capture() as lifecycle:
                lifecycle.add_extras(
                    {"investigation_id": run.investigation_id, "notification_thread_id": thread.id}
                )
                if integration_id not in installs:
                    installs[integration_id] = _get_install(
                        integration_id=integration_id, organization_id=organization_id
                    )
                install = installs[integration_id]
                if install is None:
                    lifecycle.record_halt(halt_reason="integration_not_found")
                    continue
                if _post_in_thread(
                    install=install,
                    thread=SlackThreadDetails(
                        thread_ts=thread.thread_identifier, channel_id=thread.target_id
                    ),
                    data=data,
                    lifecycle=lifecycle,
                ):
                    investigation_thread.update(provider_data={**state, "final_sent": True})


def announce_investigation(
    *,
    investigation: Notebook,
    headline: str,
    summary: str | None,
    workflow_run_id: str,
    integration_id: int,
    channel_id: str,
) -> None:
    """Posts the investigation's alert in a Slack channel, once per workflow run."""
    investigation_id = investigation.id
    organization_id = investigation.organization_id
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.ANNOUNCE_INVESTIGATION,
        integration_id=integration_id,
        organization_id=organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {
                "investigation_id": investigation_id,
                "workflow_run_id": workflow_run_id,
                "channel_id": channel_id,
            }
        )
        if not features.has(
            "organizations:investigations-first-class-slack", investigation.organization
        ):
            lifecycle.record_halt(halt_reason="feature_disabled")
            return
        try:
            with _get_announcement_lock(workflow_run_id).acquire():
                _announce_once(
                    investigation=investigation,
                    headline=headline,
                    summary=summary,
                    workflow_run_id=workflow_run_id,
                    integration_id=integration_id,
                    channel_id=channel_id,
                    lifecycle=lifecycle,
                )
        except UnableToAcquireLock:
            lifecycle.record_halt(halt_reason="announcement_in_progress")


def _announce_once(
    *,
    investigation: Notebook,
    headline: str,
    summary: str | None,
    workflow_run_id: str,
    integration_id: int,
    channel_id: str,
    lifecycle: EventLifecycle,
) -> None:
    investigation_id = investigation.id
    organization_id = investigation.organization_id
    if _get_announced_threads(investigation_id=investigation_id, workflow_run_id=workflow_run_id):
        return
    if not summary:
        lifecycle.record_halt(halt_reason="summary_missing")
        return
    install = _get_install(integration_id=integration_id, organization_id=organization_id)
    if install is None:
        lifecycle.record_halt(halt_reason="integration_not_found")
        return
    # Only the staging app gets the scopes that later additions to this message will need.
    if install.model.provider != IntegrationProviderSlug.SLACK_STAGING:
        lifecycle.record_halt(halt_reason="not_staging_app")
        return
    provider_key = NotificationProviderKey(install.model.provider)
    renderable = _render_announcement(
        investigation=investigation, install=install, headline=headline, summary=summary
    )
    try:
        response = install.send_notification(
            target=IntegrationNotificationTarget(
                provider_key=provider_key,
                resource_type=NotificationTargetResourceType.CHANNEL,
                resource_id=channel_id,
                integration_id=integration_id,
                organization_id=organization_id,
            ),
            payload=renderable,
        )
    except (IntegrationError, TimeoutError) as e:
        lifecycle.record_halt(halt_reason=e)
        return
    message_ts = response.get("ts")
    if not message_ts:
        lifecycle.record_halt(halt_reason="announcement_not_sent")
        return
    # TODO(alexsohn): add back the metrics
    thread = _get_investigation_thread(
        investigation_id=investigation_id,
        integration_id=integration_id,
        channel_id=channel_id,
        thread_ts=message_ts,
    )
    thread.update(
        provider_data=SlackInvestigationThreadState(
            announced_run_id=workflow_run_id, alert_headline=headline, alert_summary=summary
        )
    )


def update_investigation_work_object(*, investigation: Notebook) -> None:
    """
    Pushes the investigation's latest state to each Work Object card we posted for it: the
    announcements in the organization's channel and the cards in people's direct messages. Slack
    links Work Objects by external ref, but only the flexpane is shared between messages; each
    card keeps its own copy, so every message is edited.
    """
    organization = investigation.organization
    if not features.has("organizations:investigations-first-class-slack", organization):
        return
    _update_direct_message_work_objects(investigation=investigation)
    channel_id = organization.get_option("sentry:first_class_slack_seer_channel")
    if not channel_id:
        return
    threads = [
        thread
        for thread in ThreadingService.get_threads_for_object(
            object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation.id
        )
        if thread.target_id == channel_id and _is_announcement(thread)
    ]
    for thread in threads:
        integration_id = thread.integration_id
        if integration_id is None:
            continue
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.UPDATE_INVESTIGATION_WORK_OBJECT,
            integration_id=integration_id,
            organization_id=organization.id,
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {"investigation_id": investigation.id, "notification_thread_id": thread.id}
            )
            install = _get_install(integration_id=integration_id, organization_id=organization.id)
            if install is None:
                lifecycle.record_halt(halt_reason="integration_not_found")
                continue
            state: SlackInvestigationThreadState = thread.provider_data
            if has_written_metadata(
                investigation=investigation, workflow_run_id=state["announced_run_id"]
            ):
                headline, summary = investigation.title, investigation.summary or ""
            else:
                headline = state.get("alert_headline") or investigation.title
                summary = state.get("alert_summary") or investigation.summary or ""
            renderable = _render_announcement(
                investigation=investigation, install=install, headline=headline, summary=summary
            )
            try:
                install.update_message(
                    channel_id=thread.target_id,
                    message_ts=thread.thread_identifier,
                    renderable=renderable,
                )
            except IntegrationError as e:
                lifecycle.record_halt(halt_reason=e)


def build_investigation_metadata(
    *, investigation: Notebook, integration: Integration | RpcIntegration, url: str
) -> EventAndEntityMetadata:
    """Message metadata that shows the investigation's Work Object card, linking to `url`."""
    from sentry.integrations.slack.work_objects.investigations import build_investigation_entity

    return EventAndEntityMetadata(
        entities=[
            build_investigation_entity(notebook=investigation, integration=integration, url=url)
        ]
    )


class DirectMessageInvestigationFields(TypedDict, total=False):
    """How a Slack direct message shows the investigation: at most one of these is set."""

    slack_in_thread: bool
    slack_announcement_url: str
    slack_work_object: dict[str, Any]


def get_direct_message_fields(
    *, investigation: Notebook, target: NotificationTarget, url: str, thread_key: ThreadKey
) -> DirectMessageInvestigationFields:
    """
    Decides how a Slack DM shows the investigation. Runs when the notification is built to avoid
    lookups in the renderer.

    Returns the field for the first of these that applies:
    - `slack_in_thread`: the recipient already has a DM thread for it (`thread_key`), whose
      first message already shows the investigation.
    - `slack_announcement_url`: the recipient can see a channel where the investigation was
      announced, so the DM previews that announcement.
    - `slack_work_object`: the organization has first-class Slack investigations, so the DM shows
      the investigation's Work Object card.

    Returns no fields for email and other non-Slack notifications, or when none of these apply.
    """
    if not (
        isinstance(target, IntegrationNotificationTarget) and target.provider_key in SLACK_PROVIDERS
    ):
        return {}
    # Importing the Slack integration package at module level creates an import cycle.
    from sentry.integrations.slack.work_objects.investigations import build_investigation_entity

    thread = ThreadingService.resolve(
        threading_lookup={
            "key_type": thread_key.key_type,
            "key_data": thread_key.key_data,
            "provider_key": target.provider_key,
            "target_id": target.resource_id,
        }
    )
    if thread is not None:
        return {"slack_in_thread": True}

    announcement_url = get_visible_announcement_url(
        investigation=investigation,
        workspace_integration_id=target.integration_id,
        slack_user_id=target.resource_id,
    )
    if announcement_url is not None:
        return {"slack_announcement_url": announcement_url}

    organization = Organization.objects.get_from_cache(id=investigation.organization_id)
    if not features.has("organizations:investigations-first-class-slack", organization):
        return {}
    integration = integration_service.get_integration(
        integration_id=target.integration_id,
        organization_id=investigation.organization_id,
        status=ObjectStatus.ACTIVE,
    )
    if integration is None:
        return {}
    entity = build_investigation_entity(notebook=investigation, integration=integration, url=url)
    return {"slack_work_object": entity.to_dict()}


def get_visible_announcement_url(
    *, investigation: Notebook, workspace_integration_id: int, slack_user_id: str
) -> str | None:
    """
    A link to the investigation's first announcement that the Slack user can see, in the workspace
    of `workspace_integration_id`: anyone can see a public channel, and only its members a
    private one.
    The first announcement is the investigation's home thread; a later one counts only when the
    user can't see the channels of the earlier ones.

    The announcement can come from another Sentry app in the same workspace, such as the staging
    app while the direct message comes from the production app. Its own install looks it up,
    since that app's bot is in the channel.
    """
    # Importing the Slack integration package at module level creates an import cycle.
    from sentry.integrations.slack import workspace

    # Each announcement with the install that posted it.
    announcements = sorted(
        (
            (thread, thread.integration_id)
            for thread in ThreadingService.get_threads_for_object(
                object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation.id
            )
            if thread.integration_id is not None and _is_announcement(thread)
        ),
        key=lambda pair: (pair[0].date_added, pair[0].id),
    )
    if not announcements:
        return None
    integrations = {
        integration.id: integration
        for integration in integration_service.get_integrations(
            integration_ids=list(
                {workspace_integration_id}
                | {posting_integration_id for _, posting_integration_id in announcements}
            ),
            status=ObjectStatus.ACTIVE,
        )
    }
    workspace_install = integrations.get(workspace_integration_id)
    if workspace_install is None:
        return None
    checked_channels: set[str] = set()
    for announcement, posting_integration_id in announcements:
        install = integrations.get(posting_integration_id)
        if install is None or install.external_id != workspace_install.external_id:
            continue
        channel_id = announcement.target_id
        # The first announcement in each channel is enough to decide whether it's visible.
        if channel_id in checked_channels:
            continue
        checked_channels.add(channel_id)
        channel = workspace.get_conversations_info(
            integration_id=install.id, channel_id=channel_id
        ).get("channel")
        if not isinstance(channel, dict):
            continue
        if channel.get("is_private") and not workspace.is_channel_member(
            integration_id=install.id, channel_id=channel_id, user_id=slack_user_id
        ):
            continue
        return workspace.get_permalink(
            integration_id=install.id,
            channel_id=channel_id,
            message_ts=announcement.thread_identifier,
        )
    return None


def _is_announcement(thread: NotificationThread) -> bool:
    """Whether the thread is an investigation's announcement in a channel."""
    return bool(thread.provider_data.get("announced_run_id"))


def _update_direct_message_work_objects(*, investigation: Notebook) -> None:
    """Edits the card in each person's first direct message about the investigation."""
    for thread in ThreadingService.get_threads_for_object(
        object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation.id
    ):
        if INBOX_NOTEBOOK_THREAD_KEY not in thread.key_data or thread.integration_id is None:
            continue
        data: SlackThreadData = thread.provider_data
        work_object_url = data.get("work_object_url")
        if not work_object_url:
            continue
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.UPDATE_INVESTIGATION_WORK_OBJECT,
            integration_id=thread.integration_id,
            organization_id=investigation.organization_id,
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {"investigation_id": investigation.id, "notification_thread_id": thread.id}
            )
            install = _get_install(
                integration_id=thread.integration_id,
                organization_id=investigation.organization_id,
            )
            if install is None:
                lifecycle.record_halt(halt_reason="integration_not_found")
                continue
            # Installs from before im:history was required can't read their direct messages.
            if not install.has_scope(SlackScope.IM_HISTORY):
                lifecycle.record_halt(halt_reason="missing_im_history_scope")
                continue
            channel_id = data["channel_id"]
            # chat.update replaces the whole message, so the edit resends the message's own text
            # and blocks with the new card.
            messages = install.get_thread_history(
                channel_id=channel_id, thread_ts=thread.thread_identifier, limit=1
            )
            if not messages or messages[0].get("ts") != thread.thread_identifier:
                lifecycle.record_halt(halt_reason="message_not_found")
                continue
            renderable: SlackRenderable = {
                "blocks": messages[0].get("blocks") or [],
                "text": messages[0].get("text") or "",
                # The card keeps the link it was sent with, which tracks the original notification.
                "metadata": build_investigation_metadata(
                    investigation=investigation, integration=install.model, url=work_object_url
                ),
            }
            try:
                install.update_message(
                    channel_id=channel_id,
                    message_ts=thread.thread_identifier,
                    renderable=renderable,
                )
            except IntegrationError as e:
                lifecycle.record_halt(halt_reason=e)


def has_written_metadata(*, investigation: Notebook, workflow_run_id: str) -> bool:
    """
    Whether the workflow run has written the notebook's title and summary. A notebook can keep
    an earlier run's, so its own fields don't tell.
    """
    binding = NotebookWorkflowRun.objects.get_or_none(
        organization_id=investigation.organization_id,
        notebook=investigation,
        run_id=workflow_run_id,
    )
    return binding is not None and "metadata" in binding.delivered


def _render_announcement(
    *, investigation: Notebook, install: SlackIntegration, headline: str, summary: str
) -> SlackRenderable:
    """
    The announcement message: the investigation's Work Object card alone, which shows the
    headline, summary, status, chart and a link to the investigation.
    """
    from sentry.integrations.slack.work_objects.investigations import build_investigation_entity

    entity = build_investigation_entity(
        notebook=investigation, integration=install.model, title=headline, summary=summary
    )
    renderable: SlackRenderable = {
        "blocks": [],
        "text": "",
        "metadata": EventAndEntityMetadata(entities=[entity]),
    }
    return renderable


def reply_with_next_steps(
    *, investigation: Notebook, workflow_run_id: str, next_steps: list[SeerInvestigationNextStep]
) -> None:
    """Posts the next steps in the thread of the workflow run's alert, once per thread."""
    investigation_id = investigation.id
    organization_id = investigation.organization_id
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_NEXT_STEPS,
        integration_id=None,
        organization_id=organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {"investigation_id": investigation_id, "workflow_run_id": workflow_run_id}
        )
        data = SeerInvestigationNextSteps(organization_id=organization_id, next_steps=next_steps)
        try:
            # Wait instead of giving up, because the other caller may have found no thread yet.
            with _get_next_steps_lock(workflow_run_id).blocking_acquire(
                initial_delay=0.1, timeout=10
            ):
                # No thread yet is expected: the alert's task replies again once it posts.
                for thread in _get_announced_threads(
                    investigation_id=investigation_id, workflow_run_id=workflow_run_id
                ):
                    _reply_once(thread=thread, data=data, lifecycle=lifecycle)
        except UnableToAcquireLock:
            lifecycle.record_halt(halt_reason="next_steps_in_progress")


def _reply_once(
    *, thread: NotificationThread, data: SeerInvestigationNextSteps, lifecycle: EventLifecycle
) -> None:
    state: SlackInvestigationThreadState = thread.provider_data
    if state.get("next_steps_sent") or thread.integration_id is None:
        return
    install = _get_install(
        integration_id=thread.integration_id, organization_id=data.organization_id
    )
    if install is None:
        lifecycle.record_halt(halt_reason="integration_not_found")
    elif _post_in_thread(
        install=install,
        thread=SlackThreadDetails(thread_ts=thread.thread_identifier, channel_id=thread.target_id),
        data=data,
        lifecycle=lifecycle,
    ):
        thread.update(provider_data={**state, "next_steps_sent": True})


def _get_announced_threads(
    *, investigation_id: int, workflow_run_id: str
) -> list[NotificationThread]:
    return [
        thread
        for thread in ThreadingService.get_threads_for_object(
            object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation_id
        )
        if thread.provider_data.get("announced_run_id") == workflow_run_id
    ]


def _get_announcement_lock(workflow_run_id: str) -> Lock:
    return locks.get(
        f"seer:investigation:slack:announce:{workflow_run_id}",
        duration=60,
        name="investigation_announcement_slack",
    )


def _get_next_steps_lock(workflow_run_id: str) -> Lock:
    return locks.get(
        f"seer:investigation:slack:next_steps:{workflow_run_id}",
        duration=60,
        name="investigation_next_steps_slack",
    )


def _get_investigation_lock(investigation_id: int) -> Lock:
    return locks.get(
        f"seer:investigation:slack:{investigation_id}",
        duration=10,
        name="investigation_entrypoint_slack",
    )


def _get_metric_open_period(investigation: Notebook) -> GroupOpenPeriod | None:
    if investigation.source_type != NotebookSourceType.METRIC_OPEN_PERIOD:
        return None
    try:
        source_ref = investigation.source["ref"]
        group_id = int(source_ref["groupId"])
        open_period_id = int(source_ref["openPeriodId"])
    except (KeyError, TypeError, ValueError):
        return None
    try:
        return GroupOpenPeriod.objects.get(
            id=open_period_id,
            group_id=group_id,
            project__organization_id=investigation.organization_id,
        )
    except GroupOpenPeriod.DoesNotExist:
        return None


def _get_destination_threads(investigation: Notebook) -> list[NotificationThread]:
    open_period = _get_metric_open_period(investigation)
    threads = _get_alert_threads(open_period) if open_period else []
    linked_runs = SeerWorkflowOutputLink.objects.filter(
        notebook=investigation, execution__run__organization_id=investigation.organization_id
    ).values("execution__run_id")
    threads.extend(
        NotificationThread.objects.filter(
            object_type=NotificationThreadObjectType.SEER_WORKFLOW_RUN,
            object_id__in=linked_runs,
            key_type=NotificationSource.SEER_AUTOMATION_RUN_STARTED,
            provider_key=NotificationProviderKey.SLACK,
        )
    )
    return threads


def _get_alert_threads(open_period: GroupOpenPeriod) -> list[NotificationThread]:
    """Returns the Slack metric alert threads belonging to the group and open period."""
    return [
        thread
        for thread in ThreadingService.get_threads_for_object(
            object_type=NotificationThreadObjectType.GROUP, object_id=open_period.group_id
        )
        if thread.provider_key
        in (NotificationProviderKey.SLACK, NotificationProviderKey.SLACK_STAGING)
        and thread.key_type == NotificationSource.METRIC_ALERT
        and thread.key_data.get("open_period_start") == open_period.date_started.isoformat()
    ]


def _get_investigation_thread(
    *, investigation_id: int, integration_id: int, channel_id: str, thread_ts: str
) -> NotificationThread:
    """Returns the investigation's thread for a Slack thread, creating it if needed."""
    return ThreadingService.get_or_create_thread(
        threading_config=ThreadingConfig(
            key_type=NotificationSource.SEER_INVESTIGATION_CONCLUSION,
            key_data={
                "investigation_id": investigation_id,
                "integration_id": integration_id,
                "thread_ts": thread_ts,
            },
            provider_key=NotificationProviderKey.SLACK,
            target_id=channel_id,
            thread_identifier=thread_ts,
            provider_data=None,
            object_type=NotificationThreadObjectType.INVESTIGATION,
            object_id=investigation_id,
            integration_id=integration_id,
        )
    )


def build_investigation_thread_context(
    *, organization_id: int, integration_id: int, channel_id: str, thread_ts: str
) -> str | None:
    """Describes the investigation a Slack thread belongs to, for the Seer Agent, or None if it has none."""
    thread = (
        NotificationThread.objects.filter(
            key_type=NotificationSource.SEER_INVESTIGATION_CONCLUSION,
            object_type=NotificationThreadObjectType.INVESTIGATION,
            integration_id=integration_id,
            target_id=channel_id,
            thread_identifier=thread_ts,
        )
        .order_by("-date_added")
        .first()
    )
    if thread is None:
        return None
    investigation = Notebook.objects.get_or_none(
        id=thread.object_id, organization_id=organization_id
    )
    if investigation is None:
        return None
    lines = [
        f'This Slack thread is about Seer investigation {investigation.id}, "{investigation.title}".',
        f"Link: {investigation.get_absolute_url()}",
    ]
    if investigation.summary:
        lines.append(f"Summary: {investigation.summary}")
    return "\n".join(lines)


def _get_install(*, integration_id: int, organization_id: int) -> SlackIntegration | None:
    from sentry.integrations.slack.integration import SlackIntegration

    active = integration_service.organization_context(
        integration_id=integration_id, organization_id=organization_id
    ).active()
    if active is None:
        return None
    integration, _ = active
    return SlackIntegration(model=integration, organization_id=organization_id)


def _post_in_thread(
    *,
    install: SlackIntegration,
    thread: SlackThreadDetails,
    data: NotificationData,
    lifecycle: EventLifecycle,
) -> bool:
    try:
        message_ts = send_thread_update(install=install, thread=thread, data=data)
    except IntegrationError as e:
        lifecycle.record_halt(halt_reason=e)
        return False
    if not message_ts:
        lifecycle.record_halt(halt_reason="not_sent")
        return False
    return True


def _record_sent(
    *,
    data: NotificationData,
    links: set[NotificationLink],
    provider: NotificationProviderKey = NotificationProviderKey.SLACK,
) -> None:
    record_sent(
        NotificationTrackingContext(
            source=data.source,
            provider=provider,
            category=template_registry.get(data.source).category,
            notification_uuid=data.notification_uuid,
            organization_id=data.organization_id,
        ),
        links=links,
    )
