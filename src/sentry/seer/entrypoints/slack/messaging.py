from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from copy import deepcopy
from typing import TYPE_CHECKING, Any, assert_never

from pydantic import ValidationError
from slack_sdk.models.blocks import ActionsBlock, ButtonElement, LinkButtonElement, MarkdownBlock
from slack_sdk.models.blocks.blocks import Block
from taskbroker_client.retry import Retry

from sentry.constants import ObjectStatus
from sentry.integrations.messaging.metrics import SeerSlackHaltReason
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.integration.service import integration_service
from sentry.notifications.platform.registry import provider_registry, template_registry
from sentry.notifications.platform.service import (
    NotificationService,
    NotificationServiceError,
    deserialize_notification_data,
    serialize_notification_data,
)
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.slack.renderers.seer import SeerSlackRenderer
from sentry.notifications.platform.templates.seer import (
    SeerAgentWriteApproval,
    SeerAutofixUpdate,
    SeerInvestigationStarted,
)
from sentry.notifications.platform.tracking import (
    NotificationLinkDecorator,
    NotificationTrackingContext,
    record_sent,
)
from sentry.notifications.platform.types import NotificationData, NotificationProviderKey
from sentry.seer.autofix.utils import AutofixStoppingPoint
from sentry.seer.entrypoints.metrics import (
    SlackEntrypointEventLifecycleMetric,
    SlackEntrypointInteractionType,
)
from sentry.seer.entrypoints.slack.cache import (
    SlackSeerAgentMessageCache,
    SlackSeerAgentMessageCachePayload,
)
from sentry.shared_integrations.exceptions import (
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationResourceNotFoundError,
)
from sentry.silo.base import all_silo_function
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_tasks
from sentry.utils.http import absolute_uri
from sentry.utils.registry import NoRegistrationExistsError

if TYPE_CHECKING:
    from sentry.integrations.slack.integration import SlackIntegration
    from sentry.integrations.slack.requests.action import SlackActionRequest
    from sentry.seer.entrypoints.slack.types import SlackThreadDetails


logger = logging.getLogger(__name__)


def get_latest_thread_per_channel(
    threads: Sequence[SlackThreadDetails],
) -> list[SlackThreadDetails]:
    # Every alert adds a thread, so an often-alerting issue would fan one update out to thousands.
    # Possible bad UX: older alert threads in the same channel stop getting Autofix updates.
    return list({thread["channel_id"]: thread for thread in threads}.values())


def _render_tracked(
    data: NotificationData,
) -> tuple[SlackRenderable, NotificationTrackingContext, set[str]]:
    """
    Renders a Seer Slack message with its callback buttons marked with the notification. Returns
    the renderable, the context to record its send with, and the links and buttons it contains.
    """
    provider = provider_registry.get(NotificationProviderKey.SLACK)
    template_cls = template_registry.get(data.source)
    renderable, links = NotificationService.render_template(
        data=data, template=template_cls(), provider=provider
    )
    tracking_context = NotificationTrackingContext(
        source=data.source,
        provider=NotificationProviderKey.SLACK,
        category=template_cls.category,
        notification_uuid=data.notification_uuid,
        organization_id=data.organization_id,
    )
    tracked: set[str] = {
        *links,
        *provider.track_actions(renderable=renderable, context=tracking_context),
    }
    return renderable, tracking_context, tracked


def send_thread_update(
    *,
    install: SlackIntegration,
    thread: SlackThreadDetails,
    data: NotificationData,
    ephemeral_user_id: str | None = None,
) -> str | None:
    """
    Actually sends the update, but requires a SlackIntegration, so we can't schedule it as a task.
    Returns the posted message's ts, or None if it wasn't posted.
    """
    message_ts: str | None = None
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.SEND_THREAD_UPDATE,
        integration_id=install.model.id,
        organization_id=install.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {
                "thread_ts": thread["thread_ts"],
                "channel_id": thread["channel_id"],
                "data_source": data.source,
                "ephemeral_user_id": ephemeral_user_id,
            }
        )
        renderable, tracking_context, tracked = _render_tracked(data)
        try:
            if ephemeral_user_id:
                response = install.send_threaded_ephemeral_message(
                    channel_id=thread["channel_id"],
                    thread_ts=thread["thread_ts"],
                    renderable=renderable,
                    slack_user_id=ephemeral_user_id,
                )
                message_ts = response.get("message_ts") if response else None
            else:
                response = install.send_threaded_message(
                    channel_id=thread["channel_id"],
                    thread_ts=thread["thread_ts"],
                    renderable=renderable,
                )
                message_ts = response.get("ts") if response else None
            if response is not None:
                record_sent(tracking_context, links=tracked)
            run_id = getattr(data, "run_id", None)
            if (
                message_ts
                and run_id is not None
                and (not ephemeral_user_id or isinstance(data, SeerAgentWriteApproval))
            ):
                cache_payload = SlackSeerAgentMessageCachePayload(
                    thread_ts=thread["thread_ts"],
                    run_id=run_id,
                )
                if isinstance(data, SeerAgentWriteApproval):
                    cache_payload["input_id"] = data.input_id
                SlackSeerAgentMessageCache.set(
                    integration_id=install.model.id,
                    channel_id=thread["channel_id"],
                    message_ts=message_ts,
                    payload=cache_payload,
                )
        except IntegrationConfigurationError as e:
            lifecycle.record_halt(halt_reason=e)
        except TimeoutError as e:
            lifecycle.record_failure(failure_reason=e)
            raise IntegrationError("Slack request timed out") from e
        except IntegrationError as e:
            lifecycle.record_failure(failure_reason=e)
            # Retry, hopefully it's transient
            raise
    return message_ts


def edit_thread_message(
    *, install: SlackIntegration, channel_id: str, message_ts: str, data: NotificationData
) -> None:
    """
    Re-render a message we already posted from new data, recording the edit as a send of the
    data's notification, since the re-rendered links and buttons carry its ID.
    Returns once there's nothing left to do, including when the message is gone. Raises
    IntegrationError otherwise, so the caller can retry.
    """
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.EDIT_THREAD_MESSAGE,
        integration_id=install.model.id,
        organization_id=install.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {"channel_id": channel_id, "message_ts": message_ts, "data_source": data.source}
        )
        renderable, tracking_context, tracked = _render_tracked(data)
        try:
            install.update_message(
                channel_id=channel_id, message_ts=message_ts, renderable=renderable
            )
            record_sent(tracking_context, links=tracked)
        except IntegrationResourceNotFoundError as e:
            lifecycle.record_halt(halt_reason=e)
        except TimeoutError as e:
            lifecycle.record_failure(failure_reason=e)
            raise IntegrationError("Slack request timed out") from e
        except IntegrationConfigurationError as e:
            # Halts like rate limits can clear, and the edit may carry the run's final PR status.
            lifecycle.record_halt(halt_reason=e)
            raise
        except IntegrationError as e:
            lifecycle.record_failure(failure_reason=e)
            raise


@instrumented_task(
    name="sentry.seer.entrypoints.slack.process_thread_update",
    alias="sentry.seer.entrypoints.integrations.slack.process_thread_update",
    namespace=integrations_tasks,
    processing_deadline_duration=30,
    retry=Retry(times=2, delay=30),
)
def process_thread_update(
    *,
    integration_id: int,
    organization_id: int,
    thread: SlackThreadDetails,
    serialized_data: dict[str, Any],
    ephemeral_user_id: str | None = None,
) -> None:
    """
    Wraps 'send_thread_update' to get a SlackIntegration, so both the task and function can use the same
    sending logic.
    """

    from sentry.integrations.slack.integration import SlackIntegration

    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.PROCESS_THREAD_UPDATE,
        integration_id=integration_id,
        organization_id=organization_id,
    ).capture() as lifecycle:
        try:
            notification_data = deserialize_notification_data(serialized_data)
        except (NotificationServiceError, NoRegistrationExistsError, ValidationError) as e:
            lifecycle.record_failure(failure_reason=e)
            return

        integration = integration_service.get_integration(
            integration_id=integration_id,
            organization_id=organization_id,
            status=ObjectStatus.ACTIVE,
        )
        if not integration:
            lifecycle.record_failure(failure_reason="integration_not_found")
            return

    send_thread_update(
        install=SlackIntegration(model=integration, organization_id=organization_id),
        thread=thread,
        data=notification_data,
        ephemeral_user_id=ephemeral_user_id,
    )


def schedule_all_thread_updates(
    *,
    threads: list[SlackThreadDetails],
    integration_id: int,
    organization_id: int,
    data: NotificationData,
    ephemeral_user_id: str | None = None,
) -> None:
    """Schedules a task for each thread update to allow retries."""
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.SCHEDULE_ALL_THREAD_UPDATES,
        integration_id=integration_id,
        organization_id=organization_id,
    ).capture() as lifecycle:
        serialized_data = serialize_notification_data(data)
        # Bound here too, so an already oversized cache entry can't fan out.
        latest_threads = get_latest_thread_per_channel(threads)
        lifecycle.add_extra("thread_count", len(latest_threads))
        lifecycle.add_extra("dropped_thread_count", len(threads) - len(latest_threads))
        for thread in latest_threads:
            process_thread_update.apply_async(
                kwargs={
                    "integration_id": integration_id,
                    "organization_id": organization_id,
                    "thread": thread,
                    "serialized_data": serialized_data,
                    "ephemeral_user_id": ephemeral_user_id,
                },
            )


def send_all_thread_updates_in_order(
    *,
    threads: list[SlackThreadDetails],
    integration_id: int,
    organization_id: int,
    updates: Sequence[NotificationData],
) -> None:
    """
    Posts the updates to each thread now, in order: each post waits for Slack to answer the one
    before it. Use it for updates that happen at once, which separate tasks could post out of order.
    """
    from sentry.integrations.slack.integration import SlackIntegration

    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.SEND_ALL_THREAD_UPDATES_IN_ORDER,
        integration_id=integration_id,
        organization_id=organization_id,
    ).capture() as lifecycle:
        integration = integration_service.get_integration(
            integration_id=integration_id,
            organization_id=organization_id,
            status=ObjectStatus.ACTIVE,
        )
        if not integration:
            lifecycle.record_failure(failure_reason="integration_not_found")
            return
        latest_threads = get_latest_thread_per_channel(threads)
        lifecycle.add_extra("thread_count", len(latest_threads))
        lifecycle.add_extra("update_count", len(updates))

    install = SlackIntegration(model=integration, organization_id=organization_id)
    for thread in latest_threads:
        for data in updates:
            try:
                send_thread_update(install=install, thread=thread, data=data)
            except IntegrationError:
                # send_thread_update records the failure. The updates after it still belong in
                # the thread, so a failed root cause post doesn't drop the PR link.
                continue


def _transform_block_actions(
    blocks: Sequence[dict[str, Any]],
    transform_fn: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """
    Transform action elements within top-level action blocks. Does not traverse nested blocks.
    """
    result = []
    for block in blocks:
        if block["type"] != "actions":
            result.append(block)
            continue

        transformed_elements = []
        for elem in block["elements"]:
            transformed = transform_fn(elem)
            if transformed is not None:
                transformed_elements.append(transformed)

        if transformed_elements:
            result.append({**block, "elements": transformed_elements})

    return result


def update_existing_message(
    *,
    request: SlackActionRequest,
    install: SlackIntegration,
    channel_id: str,
    message_ts: str,
    data: SeerAutofixUpdate,
    has_complete_stage: bool,
    slack_user_id: str | None,
) -> None:
    from sentry.integrations.slack.message_builder.types import SlackAction

    autofix_button_prefixes = (
        SlackAction.SEER_AUTOFIX_START.value,
        SlackAction.SEER_AUTOFIX_HANDOFF.value,
    )

    def remove_autofix_button_transformer(elem: dict[str, Any]) -> dict[str, Any] | None:
        if elem.get("action_id", "").startswith(autofix_button_prefixes):
            return None
        return elem

    def remove_all_buttons_transformer(_elem: dict[str, Any]) -> dict[str, Any] | None:
        return None

    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.UPDATE_EXISTING_MESSAGE,
        integration_id=install.model.id,
        organization_id=data.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {
                "channel_id": channel_id,
                "message_ts": message_ts,
                "organization_id": data.organization_id,
            }
        )

        transformer: Callable[[dict[str, Any]], dict[str, Any] | None]
        # The RCA button is on an issue alert, so we just remove the button from the list of actions.
        # Later updates only have autofix buttons (View, Start), so we remove the whole actions block.
        # This is because we add the View button back to the footer, along with some status text.
        transformer = remove_all_buttons_transformer
        if data.current_point == AutofixStoppingPoint.ROOT_CAUSE and data.handoff_target is None:
            transformer = remove_autofix_button_transformer

        try:
            message_data = request.data["message"]
            original_blocks = message_data["blocks"]
            original_text = message_data["text"]
        except (KeyError, TypeError) as e:
            lifecycle.record_failure(failure_reason=e)
            return

        blocks = _transform_block_actions(original_blocks, transformer)

        parsed_blocks = [Block.parse(block) for block in blocks]
        footer_extra_text = f"(ty <@{slack_user_id}>)" if slack_user_id else None
        link_decorator = NotificationLinkDecorator(
            data=data, provider=NotificationProviderKey.SLACK
        )
        footer_blocks = SeerSlackRenderer.render_footer_blocks(
            data=data,
            link_decorator=link_decorator,
            extra_text=footer_extra_text,
            has_complete_stage=has_complete_stage,
        )
        parsed_blocks.extend(footer_blocks)

        renderable = SlackRenderable(
            blocks=[block for block in parsed_blocks if block is not None],
            text=original_text,
        )

        try:
            install.update_message(
                channel_id=channel_id, message_ts=message_ts, renderable=renderable
            )
        except (IntegrationError, IntegrationConfigurationError) as e:
            lifecycle.record_halt(halt_reason=e)
            return

        record_sent(
            NotificationTrackingContext(
                source=data.source,
                provider=NotificationProviderKey.SLACK,
                category=template_registry.get(data.source).category,
                notification_uuid=data.notification_uuid,
                organization_id=data.organization_id,
            ),
            links=link_decorator.links,
        )


def replace_investigation_buttons(
    *, message: SlackRenderable, link_button: ButtonElement
) -> SlackRenderable | None:
    """Replace metric alert start buttons without mutating the supplied content.

    Return None when the message has no investigation-start button.
    """
    # Slack action registration imports the entrypoint that imports this module.
    from sentry.integrations.slack.message_builder.routing import decode_action_id
    from sentry.integrations.slack.message_builder.types import SlackAction

    changed = False

    def replace_button(element: dict[str, Any]) -> dict[str, Any]:
        nonlocal changed
        action_id = element.get("action_id", "")
        if (
            element["type"] == "button"
            and decode_action_id(action_id).action == SlackAction.SEER_INVESTIGATION_START.value
        ):
            changed = True
            return deepcopy(link_button.to_dict())
        return element

    attachments = [
        {
            **attachment,
            "blocks": _transform_block_actions(attachment["blocks"], replace_button),
        }
        if "blocks" in attachment
        else attachment
        for attachment in message.get("attachments", [])
    ]

    if not changed:
        return None

    return SlackRenderable(blocks=message["blocks"], text=message["text"], attachments=attachments)


def update_investigation_alert_message(
    *,
    request: SlackActionRequest,
    install: SlackIntegration,
    channel_id: str,
    message_ts: str,
    data: SeerInvestigationStarted,
) -> None:
    link_decorator = NotificationLinkDecorator(data=data, provider=NotificationProviderKey.SLACK)
    link_button = SeerSlackRenderer.render_investigation_link_button(
        investigation_url=data.investigation_url, link_decorator=link_decorator
    )

    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.UPDATE_EXISTING_MESSAGE,
        integration_id=install.model.id,
        organization_id=data.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras({"channel_id": channel_id, "message_ts": message_ts})
        try:
            original_message = request.data["message"]
            message = SlackRenderable(
                blocks=[],
                text=original_message["text"],
                attachments=original_message["attachments"],
            )
        except (KeyError, TypeError) as e:
            lifecycle.record_failure(failure_reason=e)
            return

        message_data = replace_investigation_buttons(message=message, link_button=link_button)
        if message_data is None:
            return

        try:
            install.update_message(
                channel_id=channel_id,
                message_ts=message_ts,
                renderable=message_data,
            )
        except (IntegrationError, IntegrationConfigurationError) as e:
            lifecycle.record_halt(halt_reason=e)
            return

        record_sent(
            NotificationTrackingContext(
                source=data.source,
                provider=NotificationProviderKey.SLACK,
                category=template_registry.get(data.source).category,
                notification_uuid=data.notification_uuid,
                organization_id=data.organization_id,
            ),
            links=link_decorator.links,
        )


@all_silo_function
def send_halt_message(
    *,
    integration: RpcIntegration,
    slack_user_id: str,
    channel_id: str,
    thread_ts: str | None,
    halt_reason: SeerSlackHaltReason,
) -> None:
    from sentry.integrations.slack.message_builder.types import SlackAction
    from sentry.integrations.slack.views.link_identity import build_linking_url
    from sentry.integrations.slack.workspace import send_threaded_ephemeral_message

    link_button: LinkButtonElement
    message: str
    logging_ctx = {
        "integration_id": integration.id,
        "channel_id": channel_id,
        "thread_ts": thread_ts,
        "slack_user_id": slack_user_id,
        "halt_reason": halt_reason,
    }

    match halt_reason:
        case SeerSlackHaltReason.IDENTITY_NOT_LINKED:
            message = "I'd love to help, but I don't know you like that — link your Slack account to Sentry first."
            associate_url = build_linking_url(
                integration=integration,
                slack_id=slack_user_id,
                channel_id=channel_id,
                response_url=None,
            )
            link_button = LinkButtonElement(
                text="Connect to Sentry",
                url=associate_url,
                style="primary",
                action_id=SlackAction.LINK_IDENTITY.value,
            )
        case SeerSlackHaltReason.NO_VALID_ORGANIZATION:
            message = "Couldn't find an organization you belong to with Seer Agent access."
            reinstall_url = absolute_uri("/settings/seer/")
            link_button = LinkButtonElement(
                text="Check Settings",
                url=reinstall_url,
                style="primary",
                action_id=SlackAction.LINK_TO_SEER.value,
            )
        case SeerSlackHaltReason.NO_VALID_INTEGRATION:
            message = (
                "It doesn't look like things are set up correctly, try re-installing from Sentry."
            )
            reinstall_url = absolute_uri(f"/settings/integrations/{integration.provider}/")
            link_button = LinkButtonElement(
                text="Re-Install",
                style="primary",
                url=reinstall_url,
                action_id=SlackAction.LINK_TO_INTEGRATION.value,
            )
        case SeerSlackHaltReason.MISSING_MEMBERSHIP:
            # TODO(leander): Handle this case when implementing link parsing
            return
        case SeerSlackHaltReason.MISSING_EVENT_DATA:
            # This assumes the slack event is malformed, or unexpected.
            # Avoid sending irrelevant messages for what could be inconsequential.
            return
        case SeerSlackHaltReason.EMPTY_PROMPT:
            # Answered at the webhook by send_empty_prompt_message.
            return
        case _:
            assert_never(halt_reason)

    renderable = SlackRenderable(
        blocks=[
            MarkdownBlock(text=message),
            ActionsBlock(elements=[ButtonElement(text="Cancel", value="ignore"), link_button]),
        ],
        text=message,
    )
    try:
        send_threaded_ephemeral_message(
            integration_id=integration.id,
            channel_id=channel_id,
            thread_ts=thread_ts,
            renderable=renderable,
            slack_user_id=slack_user_id,
        )
    except Exception:
        logger.exception("send_halt_message.error", extra=logging_ctx)
    else:
        logger.info("send_halt_message.success", extra=logging_ctx)


@all_silo_function
def send_empty_prompt_message(
    *,
    integration_id: int,
    slack_user_id: str,
    channel_id: str,
    thread_ts: str | None,
) -> None:
    """Send an ephemeral nudge when someone mentions us without asking anything."""
    from sentry.integrations.slack.workspace import send_threaded_ephemeral_message

    message = "Looks like your message came through empty — mention me again with a question and I'll take it from there."
    renderable = SlackRenderable(
        blocks=[MarkdownBlock(text=message)],
        text=message,
    )
    try:
        send_threaded_ephemeral_message(
            integration_id=integration_id,
            channel_id=channel_id,
            thread_ts=thread_ts,
            renderable=renderable,
            slack_user_id=slack_user_id,
        )
    except Exception as e:
        logger.warning("seer.slack.send_empty_prompt_message_failed", exc_info=e)


@all_silo_function
def send_not_org_member_message(
    *,
    integration_id: int,
    slack_user_id: str,
    channel_id: str,
    thread_ts: str | None,
    org_name: str,
) -> None:
    """Send an ephemeral message informing the user they are not a member of the organization."""
    from sentry.integrations.slack.workspace import send_threaded_ephemeral_message

    message = (
        f"You must be a member of the *{org_name}* Sentry organization to use Seer Agent in Slack."
    )
    renderable = SlackRenderable(
        blocks=[MarkdownBlock(text=message)],
        text=message,
    )
    try:
        send_threaded_ephemeral_message(
            integration_id=integration_id,
            channel_id=channel_id,
            thread_ts=thread_ts,
            renderable=renderable,
            slack_user_id=slack_user_id,
        )
    except Exception as e:
        logger.warning("seer.slack.send_not_org_member_message_failed", exc_info=e)
