from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

import sentry_sdk

from sentry import analytics, features, options
from sentry.analytics.events.alert_sent import AlertSentEvent
from sentry.analytics.events.base_notification_sent import BaseNotificationSent
from sentry.constants import ISSUE_ALERTS_THREAD_DEFAULT, METRIC_ALERTS_THREAD_DEFAULT
from sentry.incidents.charts import build_metric_alert_chart
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.incident import IncidentStatus
from sentry.incidents.typings.metric_detector import NotificationContext
from sentry.integrations.discord.analytics import DiscordIntegrationNotificationSent
from sentry.integrations.msteams.analytics import MSTeamsIntegrationNotificationSent
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.slack.analytics import SlackIntegrationNotificationSent
from sentry.integrations.types import ExternalProviders
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organization import Organization
from sentry.notifications.models.notificationthread import NotificationThreadObjectType
from sentry.notifications.notification_action.metric_alert_registry.handlers.utils import (
    get_detector_serializer,
)
from sentry.notifications.notification_action.utils import (
    issue_notification_data_factory,
    metric_alert_notification_data_factory,
)
from sentry.notifications.platform.provider import SendFailure, SendSuccessResult
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.target import (
    GenericNotificationTarget,
    IntegrationNotificationTarget,
)
from sentry.notifications.platform.templates.issue import (
    IssueAlertEmailRecipient,
    IssueNotificationData,
    SerializableRuleProxy,
)
from sentry.notifications.platform.threading import ThreadingOptions, ThreadKey
from sentry.notifications.platform.types import (
    SLACK_PROVIDERS,
    NotificationData,
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.notifications.types import TEST_NOTIFICATION_ID, NotificationOrigin
from sentry.notifications.utils.issue_notification_context import IssueNotificationContext
from sentry.notifications.utils.open_period import open_period_start_for_group
from sentry.seer.entrypoints.operator import SeerAutofixOperator
from sentry.seer.entrypoints.slack.entrypoint import prepare_slack_thread_for_autofix_updates
from sentry.seer.entrypoints.types import SeerEntrypointKey
from sentry.services.eventstore.models import GroupEvent
from sentry.types.actor import Actor
from sentry.uptime.grouptype import UptimeDomainCheckFailure
from sentry.utils import metrics
from sentry.utils.email.manager import get_email_addresses
from sentry.workflow_engine.types import ActionInvocation

if TYPE_CHECKING:
    from sentry.notifications.notifications.rules import AlertRuleNotification

logger = logging.getLogger(__name__)

# Maps a NotificationSource to the providers whose alerts it sends through the platform. Only
# email reads it: Slack, Discord, and Teams alerts always use the platform.
ALERT_PROVIDERS_OPTION = "notifications.platform.alert-providers"

CHART_PROVIDERS = frozenset(
    {
        NotificationProviderKey.SLACK,
        NotificationProviderKey.SLACK_STAGING,
        NotificationProviderKey.DISCORD,
    }
)

# The legacy issue alert analytics per provider: (provider name, sent event, metric instance)
LEGACY_ISSUE_ALERT_ANALYTICS: dict[
    NotificationProviderKey, tuple[str, type[BaseNotificationSent], str]
] = {
    NotificationProviderKey.SLACK: (
        "slack",
        SlackIntegrationNotificationSent,
        "slack.notification",
    ),
    NotificationProviderKey.SLACK_STAGING: (
        "slack",
        SlackIntegrationNotificationSent,
        "slack.notification",
    ),
    NotificationProviderKey.DISCORD: (
        "discord",
        DiscordIntegrationNotificationSent,
        "discord.notifications",
    ),
    NotificationProviderKey.MSTEAMS: (
        "msteams",
        MSTeamsIntegrationNotificationSent,
        "msteams.notification",
    ),
}


def _build_target(
    provider: NotificationProviderKey,
    organization: Organization,
    notification_context: NotificationContext,
) -> IntegrationNotificationTarget | None:
    # Match the legacy sends: skip actions whose channel or integration is gone, rather than
    # raising and retrying on every alert.
    if (
        notification_context.integration_id is None
        or notification_context.target_identifier is None
    ):
        logger.warning(
            "notification_action.platform_dispatch.missing_target",
            extra={
                "action_id": notification_context.id,
                "integration_id": notification_context.integration_id,
                "target_identifier": notification_context.target_identifier,
                "provider": str(provider),
            },
        )
        return None
    integration_context = integration_service.organization_context(
        organization_id=organization.id, integration_id=notification_context.integration_id
    )

    integration = integration_context.integration
    org_integration = integration_context.organization_integration

    if integration_context.active() is None:
        integration_status = integration.status if integration is not None else None
        org_integration_status = org_integration.status if org_integration is not None else None
        logger.warning(
            "notification_action.platform_dispatch.integration_inactive",
            extra={
                "action_id": notification_context.id,
                "integration_id": notification_context.integration_id,
                "organization_id": organization.id,
                "provider": str(provider),
                "has_integration": integration is not None,
                "has_org_integration": org_integration is not None,
                "integration_status": integration_status,
                "org_integration_status": org_integration_status,
            },
        )
        return None

    return IntegrationNotificationTarget(
        provider_key=provider,
        resource_type=NotificationTargetResourceType.CHANNEL,
        resource_id=notification_context.target_identifier,
        integration_id=notification_context.integration_id,
        organization_id=organization.id,
    )


def _should_thread(
    provider: NotificationProviderKey,
    organization: Organization,
    action_id: int,
    key: str,
    default: bool,
) -> bool:
    # Only Slack threads. Test notifications always start a new message.
    return (
        provider in SLACK_PROVIDERS
        and action_id != TEST_NOTIFICATION_ID
        and OrganizationOption.objects.get_value(
            organization=organization, key=key, default=default
        )
    )


def _send(
    data: NotificationData,
    target: IntegrationNotificationTarget,
    threading_options: ThreadingOptions | None,
    action_id: int,
    group_id: int,
) -> SendSuccessResult | SendFailure:
    service = NotificationService(data=data)
    result = service.notify_target(target=target, threading_options=threading_options)

    if isinstance(result, SendFailure):
        logger.warning(
            "notification_action.platform_dispatch.send_failed",
            extra={
                "action_id": action_id,
                "group_id": group_id,
                "provider": target.provider_key,
                "status": result.status.value,
            },
        )

    return result


def send_metric_alert(context: IssueNotificationContext, provider: NotificationProviderKey) -> None:
    organization = context.organization
    notification_context = context.notification_context
    metric_issue_context = context.metric_issue_context
    open_period_context = context.open_period_context

    target = _build_target(provider, organization, notification_context)
    if target is None:
        return

    # for notifications that include a chart
    chart_url = None
    if provider in CHART_PROVIDERS and features.has(
        "organizations:metric-alert-chartcuterie", organization
    ):
        try:
            chart_url = build_metric_alert_chart(
                organization=organization,
                snuba_query=metric_issue_context.snuba_query,
                alert_context=context.alert_context,
                open_period_context=open_period_context,
                subscription=metric_issue_context.subscription,
                detector_serialized_response=get_detector_serializer(context.detector),
            )
        except Exception as e:
            sentry_sdk.capture_exception(e)

    data = metric_alert_notification_data_factory(
        action_type=context.action_type,
        notification_context=notification_context,
        alert_context=context.alert_context,
        metric_issue_context=metric_issue_context,
        open_period_context=open_period_context,
        organization=organization,
        notification_uuid=context.notification_uuid,
        chart_url=chart_url,
    )

    threading_options = None
    if _should_thread(
        provider,
        organization,
        notification_context.id,
        "sentry:metric_alerts_thread_flag",
        METRIC_ALERTS_THREAD_DEFAULT,
    ):
        threading_options = ThreadingOptions(
            thread_key=ThreadKey(
                key_type=NotificationSource.METRIC_ALERT,
                key_data={
                    "action_id": notification_context.id,
                    "group_id": metric_issue_context.id,
                    "open_period_start": open_period_context.date_started.isoformat(),
                },
                object_type=NotificationThreadObjectType.GROUP,
                object_id=metric_issue_context.id,
            ),
            reply_broadcast=(metric_issue_context.new_status == IncidentStatus.CRITICAL),
        )

    _send(data, target, threading_options, notification_context.id, metric_issue_context.id)


def send_issue_alert(invocation: ActionInvocation, provider: NotificationProviderKey) -> None:
    group = invocation.event_data.require_group()
    organization = group.project.organization

    target = _build_target(
        provider, organization, NotificationContext.from_action_model(invocation.action)
    )
    if target is None:
        return

    # Same thread as the legacy send: one per action and issue, plus the open period for uptime
    # and metric issues.
    threading_options = None
    if _should_thread(
        provider,
        organization,
        invocation.action.id,
        "sentry:issue_alerts_thread_flag",
        ISSUE_ALERTS_THREAD_DEFAULT,
    ):
        key_data: dict[str, Any] = {"action_id": invocation.action.id, "group_id": group.id}
        if group.issue_type.type_id in (UptimeDomainCheckFailure.type_id, MetricIssue.type_id):
            open_period_start = open_period_start_for_group(group)
            key_data["open_period_start"] = (
                open_period_start.isoformat() if open_period_start else None
            )
        threading_options = ThreadingOptions(
            thread_key=ThreadKey(
                key_type=NotificationSource.ISSUE,
                key_data=key_data,
                object_type=NotificationThreadObjectType.GROUP,
                object_id=group.id,
            ),
            reply_broadcast=True,
        )

    result = _send(
        issue_notification_data_factory(invocation),
        target,
        threading_options,
        invocation.action.id,
        group.id,
    )
    _record_legacy_issue_alert_sent(invocation, provider, target.resource_id)

    # Cache the thread for Seer autofix updates
    if not (
        isinstance(result, SendSuccessResult)
        and result.provider_message_id
        and provider in SLACK_PROVIDERS
        and SeerAutofixOperator.has_access(
            organization=organization, entrypoint_key=SeerEntrypointKey.SLACK
        )
    ):
        return

    # A threaded reply returns its own ts; Seer needs the root ts, like the legacy send.
    thread_ts = result.thread_identifier or result.provider_message_id
    prepare_slack_thread_for_autofix_updates(
        thread_ts=thread_ts,
        channel_id=target.resource_id,
        group=group,
        organization_id=organization.id,
        integration_id=target.integration_id,
    )


def _record_legacy_issue_alert_sent(
    invocation: ActionInvocation, provider: NotificationProviderKey, channel_id: str
) -> None:
    """
    Keep the legacy issue alert analytics and metric, recorded whether or not the send succeeded
    like the legacy sends, until notification tracking covers issue alerts.
    """
    provider_name, sent_event_class, metric_instance = LEGACY_ISSUE_ALERT_ANALYTICS[provider]
    group = invocation.event_data.require_group()
    metrics.incr(
        "notifications.sent",
        instance=metric_instance,
        tags={"issue_type": group.issue_type.slug},
        skip_internal=False,
    )
    try:
        analytics.record(
            sent_event_class(
                organization_id=group.project.organization_id,
                project_id=group.project_id,
                group_id=group.id,
                notification_uuid=invocation.notification_uuid,
                alert_id=invocation.action.id,
                category="issue_alert",
            )
        )
        analytics.record(
            AlertSentEvent(
                provider=provider_name,
                alert_id=invocation.action.id,
                alert_type="issue_alert",
                organization_id=group.project.organization_id,
                project_id=group.project_id,
                external_id=channel_id,
                notification_uuid=invocation.notification_uuid,
            )
        )
    except Exception as e:
        sentry_sdk.capture_exception(e)


def should_send_issue_alert_email(
    organization: Organization, rules: Sequence[NotificationOrigin]
) -> bool:
    """
    Returns whether to send an issue alert's emails through the notification platform instead of
    the legacy MessageBuilder send. Test notifications keep the legacy send.
    """
    return (
        NotificationProviderKey.EMAIL
        in options.get(ALERT_PROVIDERS_OPTION).get(NotificationSource.ISSUE, [])
        and bool(rules)
        and not any(rule.is_test_notification() for rule in rules)
        and NotificationService.has_access(organization, NotificationSource.ISSUE)
    )


def send_issue_alert_email(
    notification: AlertRuleNotification, recipients: Iterable[Actor]
) -> None:
    """
    Queues one platform email for each user recipient of an issue alert, at the address the user
    picked for the project. Like the legacy send, teams get no email here: get_send_to already
    expanded them to their members.
    """
    project = notification.project
    event = notification.event
    users = [recipient for recipient in recipients if recipient.is_user]
    rules = [
        SerializableRuleProxy.from_notification_origin(rule, project_id=project.id)
        for rule in notification.rules
    ]
    email_by_user_id = get_email_addresses([user.id for user in users], project=project)

    for user in users:
        logger.info("mail.adapter.notify.mail_user", extra={**notification.get_log_params(user)})
        email = email_by_user_id.get(user.id)
        if email:
            data = IssueNotificationData(
                organization_id=project.organization_id,
                group_id=notification.group.id,
                event_id=event.event_id,
                occurrence_id=event.occurrence_id if isinstance(event, GroupEvent) else None,
                rule=rules[0],
                notification_uuid=notification.notification_uuid,
                email_recipient=IssueAlertEmailRecipient(
                    user_id=user.id,
                    email=email,
                    rules=rules,
                    target_type=notification.target_type.value,
                    target_identifier=notification.target_identifier,
                    fallthrough_choice=notification.fallthrough_choice,
                ),
            )
            target = GenericNotificationTarget(
                provider_key=NotificationProviderKey.EMAIL,
                resource_type=NotificationTargetResourceType.EMAIL,
                resource_id=email,
                specific_data={"user_id": user.id},
            )
            NotificationService(data=data).notify_async(targets=[target])
        notification.record_notification_sent(user, ExternalProviders.EMAIL)
