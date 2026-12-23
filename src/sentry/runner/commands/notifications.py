#!/usr/bin/env python
import os
import sys
from typing import Any

import click
from django.conf import settings


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Show INFO logs (on stderr)")
def notifications(verbose: bool) -> None:
    """
    Utilities to debug notifications locally.
    Command output goes to stdout and logs go to stderr.
    """
    if not verbose:
        os.environ.setdefault("SENTRY_LOG_LEVEL", "WARNING")


def _configure() -> None:
    import structlog

    from sentry.runner import configure

    configure()
    # Keep logs out of stdout, so the command output can be piped or parsed.
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(sys.stderr))


data_option = click.option(
    "-d",
    "--data",
    "data_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="JSON file of notification data to send instead of the source's example data "
    "(start from `sentry notifications example -s <source>`)",
)


@notifications.command("example")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
def example(source: str) -> None:
    """
    Print a source's example data as JSON, to edit and pass to `send --data`.
    """
    _configure()

    click.echo(_get_template(source).example_data.json(indent=2, exclude={"notification_uuid"}))


@notifications.command("render")
@click.argument("provider", type=click.Choice(["email", "slack", "discord", "msteams"]))
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
def render(provider: str, source: str, data_path: str | None) -> None:
    """
    Print the payload a provider would send for a notification as JSON, without sending it.
    Needs no integration or network access.
    """
    _configure()

    import meteorjson as orjson
    from django.core.mail import EmailMultiAlternatives

    from sentry.notifications.platform.registry import provider_registry
    from sentry.notifications.platform.service import NotificationService

    data = _load_data(source, data_path)
    renderable, _ = NotificationService.render_template(
        data=data, template=_get_template(source)(), provider=provider_registry.get(provider)
    )
    if isinstance(renderable, EmailMultiAlternatives):
        renderable = {
            "subject": renderable.subject,
            "headers": renderable.extra_headers,
            "text": renderable.body,
            "html": renderable.alternatives[0][0],
        }
    # Slack payloads hold slack_sdk objects.
    click.echo(
        orjson.dumps(renderable, option=orjson.OPT_INDENT_2, default=lambda obj: obj.to_dict())
    )


@notifications.group("send")
def send_cmd() -> None:
    """
    Send debugging notification through a provider.
    """


@send_cmd.command("email")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
@click.option("-e", "--email", help="Recipient email address", default="user@example.com")
@click.option(
    "--preview",
    is_flag=True,
    help="Open the email in the local mail client (macOS) instead of sending it. "
    "Needs no SMTP settings.",
)
def send_email(source: str, data_path: str | None, email: str, preview: bool) -> None:
    """
    Send an email notification.
    Without --preview, this sends through the SMTP settings (`mail.*`) in .sentry/config.yml.
    """
    from sentry import options

    _configure()

    from sentry.notifications.platform.target import GenericNotificationTarget
    from sentry.notifications.platform.types import (
        NotificationProviderKey,
        NotificationTargetResourceType,
    )
    from sentry.utils.email.backend import get_mail_backend, is_smtp_enabled

    preview_backend = settings.SENTRY_EMAIL_BACKEND_ALIASES["preview"]
    if preview:
        settings.EMAIL_BACKEND = preview_backend

    backend = get_mail_backend()
    if backend == preview_backend:
        pass
    elif not is_smtp_enabled(backend):
        click.echo(
            f"Warning: the {backend} mail backend doesn't send email. Pass --preview, or set "
            "`mail.backend: smtp` in .sentry/config.yml.",
            err=True,
        )
    elif missing := [
        key
        for key in ["mail.host", "mail.port", "mail.username", "mail.password"]
        if options.get(key) is None
    ]:
        click.echo(
            f"Warning: email may not send without {', '.join(missing)} in .sentry/config.yml. "
            "Pass --preview to open it in the local mail client instead.",
            err=True,
        )

    email_target = GenericNotificationTarget(
        provider_key=NotificationProviderKey.EMAIL,
        resource_type=NotificationTargetResourceType.EMAIL,
        resource_id=email,
    )
    _send(
        data=_load_data(source, data_path),
        target=email_target,
        sent_message=(
            f"'{source}' email opened in the local mail client."
            if backend == preview_backend
            else f"'{source}' email sent to {email}."
        ),
    )


def _send(*, data: Any, target: Any, sent_message: str) -> str | None:
    from sentry.notifications.platform.provider import SendFailure
    from sentry.notifications.platform.service import NotificationService

    result = NotificationService(data=data).notify_target(target=target)
    if isinstance(result, SendFailure):
        details = ", ".join(
            f"{key}: {value}"
            for key, value in [
                ("status", result.status.value),
                ("error code", result.error_code),
                ("error", result.exception),
            ]
            if value is not None
        )
        raise click.ClickException(f"Failed to send notification ({details})")
    click.echo(sent_message)
    if result.provider_message_id:
        click.echo(f"Message ID: {result.provider_message_id}")
    return result.provider_message_id


def _get_template(source: str) -> Any:
    from sentry.notifications.platform.registry import template_registry
    from sentry.utils.registry import NoRegistrationExistsError

    try:
        return template_registry.get(source)
    except NoRegistrationExistsError:
        raise click.ClickException(
            f"Unknown source '{source}'. List the valid sources with `sentry notifications list registry`."
        )


def _load_data(source: str, data_path: str | None) -> Any:
    from pydantic import ValidationError

    template_cls = _get_template(source)
    if data_path is None:
        return template_cls.example_data
    try:
        return template_cls.get_data_class().parse_file(data_path)
    except ValidationError as e:
        raise click.ClickException(f"Invalid data in {data_path}: {e}")


def _get_organization_id(organization_slug: str) -> int:
    from sentry.models.organizationmapping import OrganizationMapping

    try:
        return OrganizationMapping.objects.get(slug=organization_slug).organization_id
    except OrganizationMapping.DoesNotExist:
        raise click.ClickException(f"Organization '{organization_slug}' not found!")


def _get_option_value(value: str | None, *, option_key: str, description: str, flag: str) -> str:
    from sentry import options

    value = value or options.get(option_key)
    if not value:
        raise click.ClickException(
            f"This command requires a {description}. Provide it with `{flag}`, "
            f"or set `{option_key}` in .sentry/config.yml."
        )
    return value


def _get_integration(
    *, organization_id: int, provider_slug: str, provider_label: str, name: str
) -> Any:
    from sentry.constants import ObjectStatus
    from sentry.integrations.models.integration import Integration

    integrations = list(
        Integration.objects.filter(
            organizationintegration__organization_id=organization_id,
            provider=provider_slug,
            status=ObjectStatus.ACTIVE,
        )
    )
    integration = next((i for i in integrations if i.name == name), None)
    if integration is None:
        available = ", ".join(f"'{i.name}'" for i in integrations) or "none"
        raise click.ClickException(
            f"{provider_label} integration '{name}' not found! Available: {available}."
        )
    return integration


def _send_slack_notification(
    source: str,
    data_path: str | None,
    organization_slug: str,
    integration_name: str | None,
    channel_name: str | None,
    provider_slug: str,
    provider_key: Any,
    provider_label: str,
) -> None:
    from slack_sdk.errors import SlackApiError

    from sentry.integrations.slack.sdk_client import SlackSdkClient
    from sentry.integrations.slack.utils.channel import get_channel_id
    from sentry.notifications.platform.target import IntegrationNotificationTarget
    from sentry.notifications.platform.types import NotificationTargetResourceType

    data = _load_data(source, data_path)
    organization_id = _get_organization_id(organization_slug)
    integration = _get_integration(
        organization_id=organization_id,
        provider_slug=provider_slug,
        provider_label=provider_label,
        name=_get_option_value(
            integration_name,
            option_key="slack.debug-workspace",
            description=f"{provider_label} integration name",
            flag="-i",
        ),
    )
    channel_name = _get_option_value(
        channel_name,
        option_key="slack.debug-channel",
        description="Slack channel name",
        flag="-c",
    )

    try:
        channel_data = get_channel_id(integration=integration, channel_name=channel_name)
    except Exception as e:
        raise click.ClickException(f"Error getting channel ID: {e}")

    if channel_data.channel_id is None:
        raise click.ClickException(f"Channel '{channel_name}' not found!")

    slack_target = IntegrationNotificationTarget(
        provider_key=provider_key,
        resource_type=NotificationTargetResourceType.CHANNEL,
        integration_id=integration.id,
        resource_id=channel_data.channel_id,
        organization_id=organization_id,
    )

    message_id = _send(
        data=data,
        target=slack_target,
        sent_message=f"'{source}' {provider_label} message sent to {integration.name}.",
    )
    if message_id:
        try:
            permalink = SlackSdkClient(integration_id=integration.id).chat_getPermalink(
                channel=channel_data.channel_id, message_ts=message_id
            )["permalink"]
        except SlackApiError:
            return
        click.echo(f"Permalink: {permalink}")


@send_cmd.command("slack")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
@click.option("-o", "--organization_slug", help="Organization slug", required=True)
@click.option("-i", "--integration_name", help="Slack integration name", default=None)
@click.option("-c", "--channel_name", help="Slack channel name", default=None)
def send_slack(
    source: str,
    data_path: str | None,
    organization_slug: str,
    integration_name: str | None,
    channel_name: str | None,
) -> None:
    """
    Send a Slack notification.
    """

    _configure()

    from sentry.integrations.types import IntegrationProviderSlug
    from sentry.notifications.platform.types import NotificationProviderKey

    _send_slack_notification(
        source=source,
        data_path=data_path,
        organization_slug=organization_slug,
        integration_name=integration_name,
        channel_name=channel_name,
        provider_slug=IntegrationProviderSlug.SLACK.value,
        provider_key=NotificationProviderKey.SLACK,
        provider_label="Slack",
    )


@send_cmd.command("slack-staging")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
@click.option("-o", "--organization_slug", help="Organization slug", required=True)
@click.option("-i", "--integration_name", help="Slack (Staging) integration name", default=None)
@click.option("-c", "--channel_name", help="Slack channel name", default=None)
def send_slack_staging(
    source: str,
    data_path: str | None,
    organization_slug: str,
    integration_name: str | None,
    channel_name: str | None,
) -> None:
    """
    Send a Slack (Staging) notification.
    """

    _configure()

    from sentry.integrations.types import IntegrationProviderSlug
    from sentry.notifications.platform.types import NotificationProviderKey

    _send_slack_notification(
        source=source,
        data_path=data_path,
        organization_slug=organization_slug,
        integration_name=integration_name,
        channel_name=channel_name,
        provider_slug=IntegrationProviderSlug.SLACK_STAGING.value,
        provider_key=NotificationProviderKey.SLACK_STAGING,
        provider_label="Slack (Staging)",
    )


@send_cmd.command("msteams")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
@click.option("-o", "--organization_slug", help="Organization slug", required=True)
@click.option("-i", "--integration_name", help="Microsoft Teams integration name", default=None)
@click.option(
    "-c", "--channel_name", help="Teams channel name, or a user's name for a DM", default=None
)
def send_msteams(
    source: str,
    data_path: str | None,
    organization_slug: str,
    integration_name: str | None,
    channel_name: str | None,
) -> None:
    """
    Send a Microsoft Teams notification.
    """
    _configure()

    from sentry.integrations.msteams.utils import find_channel_id
    from sentry.integrations.types import IntegrationProviderSlug
    from sentry.notifications.platform.target import IntegrationNotificationTarget
    from sentry.notifications.platform.types import (
        NotificationProviderKey,
        NotificationTargetResourceType,
    )

    data = _load_data(source, data_path)
    organization_id = _get_organization_id(organization_slug)
    integration = _get_integration(
        organization_id=organization_id,
        provider_slug=IntegrationProviderSlug.MSTEAMS.value,
        provider_label="Microsoft Teams",
        name=_get_option_value(
            integration_name,
            option_key="msteams.debug-team",
            description="Microsoft Teams integration name",
            flag="-i",
        ),
    )
    channel_name = _get_option_value(
        channel_name,
        option_key="msteams.debug-channel",
        description="Teams channel name",
        flag="-c",
    )

    try:
        conversation_id = find_channel_id(integration, channel_name)
    except Exception as e:
        raise click.ClickException(f"Error getting channel ID: {e}")

    if conversation_id is None:
        raise click.ClickException(f"Channel '{channel_name}' not found!")

    msteams_target = IntegrationNotificationTarget(
        provider_key=NotificationProviderKey.MSTEAMS,
        resource_type=NotificationTargetResourceType.CHANNEL,
        resource_id=conversation_id,
        integration_id=integration.id,
        organization_id=organization_id,
    )

    _send(
        data=data,
        target=msteams_target,
        sent_message=f"'{source}' Microsoft Teams message sent to {integration.name}.",
    )


@send_cmd.command("discord")
@click.option(
    "-s",
    "--source",
    help="Registered template source (see `sentry notifications list registry`)",
    default="error-alert-service",
)
@data_option
@click.option("-o", "--organization_slug", help="Organization slug", required=True)
@click.option("-i", "--integration_name", help="Discord integration name", default=None)
@click.option("-c", "--channel_id", help="Discord channel ID", default=None)
def send_discord(
    source: str,
    data_path: str | None,
    organization_slug: str,
    integration_name: str | None,
    channel_id: str | None,
) -> None:
    """
    Send a Discord notification.
    """
    _configure()

    from sentry.integrations.types import IntegrationProviderSlug
    from sentry.notifications.platform.target import IntegrationNotificationTarget
    from sentry.notifications.platform.types import (
        NotificationProviderKey,
        NotificationTargetResourceType,
    )

    data = _load_data(source, data_path)
    organization_id = _get_organization_id(organization_slug)
    integration = _get_integration(
        organization_id=organization_id,
        provider_slug=IntegrationProviderSlug.DISCORD.value,
        provider_label="Discord",
        name=_get_option_value(
            integration_name,
            option_key="discord.debug-server",
            description="Discord integration name",
            flag="-i",
        ),
    )
    channel_id = _get_option_value(
        channel_id,
        option_key="discord.debug-channel",
        description="Discord channel ID",
        flag="-c",
    )

    discord_target = IntegrationNotificationTarget(
        provider_key=NotificationProviderKey.DISCORD,
        resource_type=NotificationTargetResourceType.CHANNEL,
        resource_id=channel_id,
        integration_id=integration.id,
        organization_id=organization_id,
    )

    _send(
        data=data,
        target=discord_target,
        sent_message=f"'{source}' Discord message sent to channel with ID {channel_id}.",
    )


@send_cmd.command("push")
@click.option("--user-id", type=int, required=True, help="ID of the user who owns the device")
@click.option(
    "--device-id", type=int, required=True, help="ID of the device, returned when it registered"
)
def send_push(user_id: int, device_id: int) -> None:
    """
    Send a test push notification to one registered iOS device.
    Needs the SENTRY_APNS_* settings.
    """
    _configure()

    from sentry.notifications.platform.push.apns import (
        ApnsDeadToken,
        ApnsFailure,
        ApnsSuccess,
        get_apns_client,
    )
    from sentry.notifications.services import notifications_service

    client = get_apns_client()
    if client is None:
        raise click.ClickException(
            "Push notifications need SENTRY_APNS_KEY_ID, SENTRY_APNS_TEAM_ID and "
            "SENTRY_APNS_PRIVATE_KEY in the Django settings."
        )
    device = notifications_service.get_push_device(device_id=device_id, user_id=user_id)
    if device is None:
        raise click.ClickException(f"User {user_id} has no device with ID {device_id}.")

    alert = {"title": "Test notification", "body": "Push notifications from Sentry work."}
    match client.send(device=device, payload={"aps": {"alert": alert, "sound": "default"}}):
        case ApnsSuccess(apns_id=apns_id):
            click.echo(f"Push notification sent to device {device_id}. APNs ID: {apns_id}")
        case ApnsDeadToken(dead_since=dead_since):
            raise click.ClickException(f"The device's token stopped working on {dead_since}.")
        case ApnsFailure(reason=reason, status_code=status_code):
            raise click.ClickException(
                f"Failed to send notification (status: {status_code}, reason: {reason})"
            )


@notifications.group("list")
def list_cmd() -> None:
    """
    Lists notification data.
    """


json_option = click.option("--json", "as_json", is_flag=True, help="Print the list as JSON")


def _echo_json(value: Any) -> None:
    import meteorjson as orjson

    click.echo(orjson.dumps(value, option=orjson.OPT_INDENT_2))


@list_cmd.command("registry")
@json_option
def list_registry(as_json: bool) -> None:
    """
    Lists all registered notification providers and templates.
    """
    _configure()

    from sentry.notifications.platform.registry import provider_registry, template_registry
    from sentry.notifications.platform.types import NotificationCategory

    if as_json:
        _echo_json(
            {
                "providers": [
                    {"key": key, "class": provider_cls.__name__}
                    for key, provider_cls in provider_registry.registrations.items()
                ],
                "templates": [
                    {
                        "source": source,
                        "category": template_cls.category,
                        "class": template_cls.__name__,
                    }
                    for source, template_cls in template_registry.registrations.items()
                ],
            }
        )
        return

    click.echo("\nRegistered notification providers:")
    for provider_key, provider_cls in provider_registry.registrations.items():
        click.echo(f"• key: {provider_key}, class: {provider_cls.__name__}")

    click.echo("\nRegistered notification templates:")
    # XXX: For some reason, using a defaultdict(list) here causes the command to interpret
    # the .append() as new arguments, causing an early exit and error.
    category_to_sources: dict[NotificationCategory, Any] = {}
    for source, template_cls in template_registry.registrations.items():
        category = template_cls.category
        if category not in category_to_sources:
            category_to_sources[category] = []
        category_to_sources[category].append({"source": source, "class": template_cls.__name__})
    for category, sources in category_to_sources.items():
        click.echo(f"• category: {category}")
        for source in sources:
            click.echo(f"  ◦ source: {source['source']}, class: {source['class']}")


@list_cmd.command("integrations")
@click.option("-o", "--organization_slug", help="Organization slug", required=True)
@json_option
def list_integrations(organization_slug: str, as_json: bool) -> None:
    """
    Lists integration data for an organization.
    """
    _configure()

    from sentry.constants import ObjectStatus
    from sentry.integrations.models.organization_integration import OrganizationIntegration

    # Get organization integrations that belong to this organization and match our provider
    organization_integrations = OrganizationIntegration.objects.filter(
        integration__status=ObjectStatus.ACTIVE,
        organization_id=_get_organization_id(organization_slug),
    ).select_related("integration")

    if as_json:
        _echo_json(
            [
                {
                    "id": oi.integration.id,
                    "provider": oi.integration.provider,
                    "name": oi.integration.name,
                }
                for oi in organization_integrations
            ]
        )
        return

    click.echo(f"\nIntegration data for '{organization_slug}' organization:")
    for oi in organization_integrations:
        click.echo(
            f"• id: {oi.integration.id}, provider: {oi.integration.provider}, name: {oi.integration.name}"
        )
