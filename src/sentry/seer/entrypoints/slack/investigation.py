from __future__ import annotations

import time
from typing import TYPE_CHECKING, TypedDict

from sentry import features
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.investigations.models import (
    InvestigationOrchestrationEvent,
    InvestigationOrchestrationEventStatus,
    InvestigationOrchestrationRun,
)
from sentry.investigations.models.orchestration import InvestigationOrchestrationStatus
from sentry.investigations.services.orchestration_events import NOTIFICATION_REQUESTED
from sentry.issues.action_log.types import ActionSource
from sentry.locks import locks
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.registry import provider_registry, template_registry
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.notifications.platform.templates.seer import (
    SeerInvestigationAnnouncementTemplate,
    SeerInvestigationError,
    SeerInvestigationStarted,
    SeerInvestigationStatusTemplate,
    SeerInvestigationUpdate,
)
from sentry.notifications.platform.threading import ThreadingConfig, ThreadingService
from sentry.notifications.platform.tracking import (
    NotificationLink,
    NotificationTrackingContext,
    record_sent,
)
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.seer.entrypoints.cache import SeerOperatorInvestigationCache
from sentry.seer.entrypoints.metrics import (
    SlackEntrypointEventLifecycleMetric,
    SlackEntrypointInteractionType,
)
from sentry.seer.entrypoints.slack.investigation_status import (
    ACTIVE_INVESTIGATION_STATUSES,
    build_investigation_announcement,
    build_investigation_conclusion,
    build_investigation_status,
    build_thread_status,
)
from sentry.seer.entrypoints.slack.messaging import (
    edit_thread_message,
    send_thread_update,
    update_investigation_alert_message,
)
from sentry.seer.entrypoints.slack.types import SlackThreadDetails
from sentry.seer.entrypoints.types import SeerEntrypointKey, SeerInvestigationEntrypoint
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.utils.locking import UnableToAcquireLock

if TYPE_CHECKING:
    from sentry.integrations.slack.integration import SlackIntegration
    from sentry.integrations.slack.requests.action import SlackActionRequest
    from sentry.utils.locking.lock import Lock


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
    live_updates: bool
    last_update_sequence: int
    announced: list[str | None]
    thread_status: str | None
    thread_status_set_at: float


ANNOUNCE_CHANNEL_OPTION = "sentry:seer_investigation_slack_channel"
THREAD_STATUS_REFRESH_SECONDS = 90


class AnnounceDestination(TypedDict):
    integration_id: int
    channel_id: str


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
                run = InvestigationOrchestrationRun.objects.select_related("investigation").get(
                    investigation_id=investigation.id,
                    investigation__organization_id=self.organization.id,
                )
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
        cache_payload: SlackInvestigationCachePayload | None, run: InvestigationOrchestrationRun
    ) -> None:
        investigation_id = run.investigation_id
        lock = _get_investigation_lock(investigation_id)
        with SlackEntrypointEventLifecycleMetric(
            interaction_type=SlackEntrypointInteractionType.UPDATE_INVESTIGATION_STATUS,
            integration_id=cache_payload["integration_id"] if cache_payload else None,
            organization_id=run.investigation.organization_id,
        ).capture() as lifecycle:
            lifecycle.add_extras({"investigation_id": investigation_id})
            try:
                with lock.blocking_acquire(initial_delay=0.1, timeout=10):
                    SlackInvestigationEntrypoint._send_started_to_threads(
                        cache_payload=cache_payload, run=run
                    )
                    if cache_payload is not None:
                        SlackInvestigationEntrypoint._update_investigation_status(
                            cache_payload=cache_payload, run_id=run.id, lifecycle=lifecycle
                        )
                    SlackInvestigationEntrypoint._send_conclusion_to_threads(run_id=run.id)
                    # An investigation started from Slack already has its thread there.
                    if cache_payload is None:
                        SlackInvestigationEntrypoint._announce_on_start(run_id=run.id)
                    SlackInvestigationEntrypoint._send_to_announced_threads(run_id=run.id)
            except UnableToAcquireLock as e:
                lifecycle.record_halt(halt_reason=e)
                # The holder may have read an older run, so retry once it lets go.
                raise

    @staticmethod
    def _send_investigation_started(
        *,
        run: InvestigationOrchestrationRun,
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
            try:
                message_ts = send_thread_update(
                    install=install,
                    thread=thread,
                    data=SeerInvestigationStarted(
                        organization_id=run.investigation.organization_id,
                        investigation_url=run.investigation.get_absolute_url(),
                        slack_user_id=slack_user_id,
                    ),
                )
            except IntegrationError as e:
                lifecycle.record_halt(halt_reason=e)
                return
            if not message_ts:
                lifecycle.record_halt(halt_reason="started_not_sent")
                return
            investigation_thread.update(provider_data={**state, "started_sent": True})

    @staticmethod
    def _send_started_to_threads(
        *, cache_payload: SlackInvestigationCachePayload | None, run: InvestigationOrchestrationRun
    ) -> None:
        try:
            run = InvestigationOrchestrationRun.objects.select_related("investigation").get(
                id=run.id, investigation__organization_id=run.investigation.organization_id
            )
        except InvestigationOrchestrationRun.DoesNotExist:
            return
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
        for thread in _get_destination_threads(run.investigation):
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
        *, cache_payload: SlackInvestigationCachePayload, run_id: int, lifecycle: EventLifecycle
    ) -> None:
        try:
            run = InvestigationOrchestrationRun.objects.select_related("investigation").get(
                id=run_id
            )
        except InvestigationOrchestrationRun.DoesNotExist:
            lifecycle.record_halt(halt_reason="run_not_found")
            return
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
        run: InvestigationOrchestrationRun,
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
            return _post_reply(
                install=install,
                thread=SlackThreadDetails(
                    thread_ts=cache_payload["thread_ts"], channel_id=cache_payload["channel_id"]
                ),
                data=data,
                lifecycle=lifecycle,
            )

    @staticmethod
    def _send_conclusion_to_threads(*, run_id: int) -> None:
        """
        Posts the conclusion of a completed investigation in each subscribed Slack thread
        that doesn't have it yet.
        """
        try:
            run = InvestigationOrchestrationRun.objects.select_related("investigation").get(
                id=run_id
            )
        except InvestigationOrchestrationRun.DoesNotExist:
            return
        if run.status != InvestigationOrchestrationStatus.COMPLETED:
            return
        organization_id = run.investigation.organization_id
        threads = _get_destination_threads(run.investigation)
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
                if _post_reply(
                    install=install,
                    thread=SlackThreadDetails(
                        thread_ts=thread.thread_identifier, channel_id=thread.target_id
                    ),
                    data=data,
                    lifecycle=lifecycle,
                ):
                    investigation_thread.update(provider_data={**state, "final_sent": True})

    @staticmethod
    def _announce_on_start(*, run_id: int) -> None:
        """Opens a thread for a running metric investigation in the organization's channel."""
        try:
            run = InvestigationOrchestrationRun.objects.select_related(
                "investigation__organization"
            ).get(id=run_id)
        except InvestigationOrchestrationRun.DoesNotExist:
            return
        investigation = run.investigation
        # TODO: Announce when Seer's fast prove/disprove step says the run needs attention, not on start.
        if (
            investigation.source_type != NotebookSourceType.METRIC_OPEN_PERIOD
            or run.status not in ACTIVE_INVESTIGATION_STATUSES
            or not has_live_updates(investigation.organization)
        ):
            return
        destination = get_announce_destination(investigation.organization)
        if destination is None or _is_followed_in_slack(run.investigation_id):
            return
        # A failed announcement is tried again on the next update while the run is active.
        announce_investigation(run=run, **destination)

    @staticmethod
    def _send_to_announced_threads(*, run_id: int) -> None:
        """Posts Seer's new updates, then the conclusion, in each thread Seer announced."""
        try:
            run = InvestigationOrchestrationRun.objects.select_related("investigation").get(
                id=run_id
            )
        except InvestigationOrchestrationRun.DoesNotExist:
            return
        organization_id = run.investigation.organization_id
        if not has_live_updates(run.investigation.organization):
            return
        for thread in _get_announced_threads(run.investigation_id):
            with SlackEntrypointEventLifecycleMetric(
                interaction_type=SlackEntrypointInteractionType.SEND_INVESTIGATION_UPDATE,
                integration_id=thread.integration_id,
                organization_id=organization_id,
            ).capture() as lifecycle:
                lifecycle.add_extras(
                    {"investigation_id": run.investigation_id, "notification_thread_id": thread.id}
                )
                install = (
                    _get_install(
                        integration_id=thread.integration_id, organization_id=organization_id
                    )
                    if thread.integration_id is not None
                    else None
                )
                if install is None:
                    lifecycle.record_halt(halt_reason="integration_not_found")
                    continue
                slack_thread = SlackThreadDetails(
                    thread_ts=thread.thread_identifier, channel_id=thread.target_id
                )
                _refresh_announcement(run=run, install=install, thread=thread, lifecycle=lifecycle)
                sequence_before = thread.provider_data.get("last_update_sequence")
                sent = _send_pending_updates(
                    run=run,
                    install=install,
                    thread=thread,
                    slack_thread=slack_thread,
                    lifecycle=lifecycle,
                )
                # Slack clears the status when the app replies, so a reply means setting it again.
                _set_thread_status(
                    run=run,
                    install=install,
                    thread=thread,
                    replied=thread.provider_data.get("last_update_sequence") != sequence_before,
                )
                if not sent:
                    continue
                state: SlackInvestigationThreadState = thread.provider_data
                if run.status != InvestigationOrchestrationStatus.COMPLETED or state.get(
                    "final_sent"
                ):
                    continue
                conclusion = build_investigation_conclusion(run)
                if conclusion is not None and _post_reply(
                    install=install, thread=slack_thread, data=conclusion, lifecycle=lifecycle
                ):
                    thread.update(provider_data={**state, "final_sent": True})


def has_live_updates(organization: Organization) -> bool:
    return features.has("organizations:investigations-slack", organization) and features.has(
        "organizations:investigations-first-class-slack", organization
    )


def get_announce_destination(organization: Organization) -> AnnounceDestination | None:
    """Where the organization wants new investigations announced, if it has said."""
    destination = organization.get_option(ANNOUNCE_CHANNEL_OPTION)
    if not isinstance(destination, dict):
        return None
    integration_id, channel_id = destination.get("integration_id"), destination.get("channel_id")
    if not isinstance(integration_id, int) or not isinstance(channel_id, str) or not channel_id:
        return None
    return AnnounceDestination(integration_id=integration_id, channel_id=channel_id)


def announce_investigation(
    *, run: InvestigationOrchestrationRun, integration_id: int, channel_id: str
) -> None:
    """Posts the channel message whose thread gets Seer's updates. The caller holds the lock."""
    investigation_id = run.investigation_id
    organization_id = run.investigation.organization_id
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.ANNOUNCE_INVESTIGATION,
        integration_id=integration_id,
        organization_id=organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras({"investigation_id": investigation_id, "channel_id": channel_id})
        install = _get_install(integration_id=integration_id, organization_id=organization_id)
        if install is None:
            lifecycle.record_halt(halt_reason="integration_not_found")
            return
        # Only the staging app gets the scopes that what is planned for this thread will need.
        if install.model.provider != IntegrationProviderSlug.SLACK_STAGING:
            lifecycle.record_halt(halt_reason="not_staging_app")
            return
        provider_key = NotificationProviderKey(install.model.provider)
        data = build_investigation_announcement(run)
        renderable, links = NotificationService.render_template(
            data=data,
            template=SeerInvestigationAnnouncementTemplate(),
            provider=provider_registry.get(NotificationProviderKey.SLACK),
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
        _record_sent(data=data, links=links, provider=provider_key)
        thread = _get_investigation_thread(
            investigation_id=investigation_id,
            integration_id=integration_id,
            channel_id=channel_id,
            thread_ts=message_ts,
            provider_key=provider_key,
        )
        thread.update(
            provider_data=SlackInvestigationThreadState(
                live_updates=True, announced=[data.headline, data.summary]
            )
        )


def _get_announced_threads(investigation_id: int) -> list[NotificationThread]:
    return [
        thread
        for thread in ThreadingService.get_threads_for_object(
            object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation_id
        )
        if thread.provider_data.get("live_updates")
    ]


def _is_followed_in_slack(investigation_id: int) -> bool:
    """Whether a thread already follows the run: one announced, or the one it was started from."""
    # Only the thread a run was started from gets status messages, and its cache can expire first.
    return any(
        thread.provider_data.get("live_updates") or thread.provider_data.get("status_message_ts")
        for thread in ThreadingService.get_threads_for_object(
            object_type=NotificationThreadObjectType.INVESTIGATION, object_id=investigation_id
        )
    )


def _refresh_announcement(
    *,
    run: InvestigationOrchestrationRun,
    install: SlackIntegration,
    thread: NotificationThread,
    lifecycle: EventLifecycle,
) -> None:
    """Edits the announcement when what it shows of the investigation has changed."""
    state: SlackInvestigationThreadState = thread.provider_data
    data = build_investigation_announcement(run)
    shown = [data.headline, data.summary]
    if shown == state.get("announced"):
        return
    try:
        edit_thread_message(
            install=install,
            channel_id=thread.target_id,
            message_ts=thread.thread_identifier,
            data=data,
        )
    except (IntegrationError, IntegrationConfigurationError) as e:
        # The next update tries again, since the saved text still differs.
        lifecycle.record_halt(halt_reason=e)
        return
    thread.update(provider_data={**state, "announced": shown})


def _set_thread_status(
    *,
    run: InvestigationOrchestrationRun,
    install: SlackIntegration,
    thread: NotificationThread,
    replied: bool,
) -> None:
    """Shows what Seer is doing as the thread's status, and clears it once the run stops."""
    state: SlackInvestigationThreadState = thread.provider_data
    status = build_thread_status(run)
    if status is None:
        if state.get("thread_status"):
            install.set_thread_status(
                channel_id=thread.target_id, thread_ts=thread.thread_identifier, status=""
            )
            thread.update(provider_data={**state, "thread_status": None})
        return
    text, line = status
    shown = f"{text}\n{line}"
    now = time.time()
    # Slack drops a status after two minutes, so an unchanged one is sent again before then.
    is_current = (
        shown == state.get("thread_status")
        and now - state.get("thread_status_set_at", 0) < THREAD_STATUS_REFRESH_SECONDS
    )
    if is_current and not replied:
        return
    # In a channel thread Slack shows only the loading lines, and one line has nothing to rotate to.
    install.set_thread_status(
        channel_id=thread.target_id,
        thread_ts=thread.thread_identifier,
        status=text,
        loading_messages=[line],
    )
    thread.update(provider_data={**state, "thread_status": shown, "thread_status_set_at": now})
    # Seer can go quiet for longer than Slack keeps a status, so come back to renew it.
    from sentry.seer.entrypoints.operator import process_investigation_updates

    process_investigation_updates.apply_async(
        kwargs={"investigation_id": run.investigation_id},
        countdown=THREAD_STATUS_REFRESH_SECONDS,
    )


def _send_pending_updates(
    *,
    run: InvestigationOrchestrationRun,
    install: SlackIntegration,
    thread: NotificationThread,
    slack_thread: SlackThreadDetails,
    lifecycle: EventLifecycle,
) -> bool:
    """Replies with each update the thread hasn't had, in order. Returns False if one didn't send."""
    state: SlackInvestigationThreadState = thread.provider_data
    events = InvestigationOrchestrationEvent.objects.filter(
        orchestration_run=run,
        type=NOTIFICATION_REQUESTED,
        application_status=InvestigationOrchestrationEventStatus.APPLIED,
        sequence__gt=state.get("last_update_sequence", 0),
    ).order_by("sequence")
    for event in events:
        notification = event.payload.get("payload") or {}
        if notification.get("text"):
            data = SeerInvestigationUpdate(
                organization_id=run.investigation.organization_id, text=notification["text"]
            )
            if not _post_reply(
                install=install,
                thread=slack_thread,
                data=data,
                lifecycle=lifecycle,
                not_sent_reason="update_not_sent",
            ):
                return False
        state = {**state, "last_update_sequence": event.sequence}
        thread.update(provider_data=state)
    return True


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
    *,
    investigation_id: int,
    integration_id: int,
    channel_id: str,
    thread_ts: str,
    provider_key: NotificationProviderKey = NotificationProviderKey.SLACK,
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
            provider_key=provider_key,
            target_id=channel_id,
            thread_identifier=thread_ts,
            provider_data=None,
            object_type=NotificationThreadObjectType.INVESTIGATION,
            object_id=investigation_id,
            integration_id=integration_id,
        )
    )


def _get_install(*, integration_id: int, organization_id: int) -> SlackIntegration | None:
    from sentry.integrations.slack.integration import SlackIntegration

    active = integration_service.organization_context(
        integration_id=integration_id, organization_id=organization_id
    ).active()
    if active is None:
        return None
    integration, _ = active
    return SlackIntegration(model=integration, organization_id=organization_id)


def _post_reply(
    *,
    install: SlackIntegration,
    thread: SlackThreadDetails,
    data: NotificationData,
    lifecycle: EventLifecycle,
    not_sent_reason: str = "conclusion_not_sent",
) -> bool:
    try:
        message_ts = send_thread_update(install=install, thread=thread, data=data)
    except IntegrationError as e:
        lifecycle.record_halt(halt_reason=e)
        return False
    if message_ts is None:
        lifecycle.record_halt(halt_reason=not_sent_reason)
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
