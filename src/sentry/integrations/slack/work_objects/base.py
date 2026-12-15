from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, TypedDict

from slack_sdk.models.metadata import (
    ContentItemEntityFields,
    EntityActionButton,
    EntityActions,
    EntityAttributes,
    EntityCustomField,
    EntityMetadata,
    EntityPayload,
    EntityTitle,
    ExternalRef,
    FileEntityFields,
    IncidentEntityFields,
    TaskEntityFields,
)

from sentry import features
from sentry.constants import ObjectStatus
from sentry.identity.services.identity import identity_service
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration, integration_service
from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.investigations.types import InvestigationParticipant
from sentry.models.organization import Organization, OrganizationStatus
from sentry.notebooks.models import Notebook
from sentry.users.services.user.service import user_service

WORK_OBJECTS_FEATURE = "organizations:investigations-first-class-slack"
MAX_USERS = 3


EntityFields = ContentItemEntityFields | FileEntityFields | IncidentEntityFields | TaskEntityFields


class SlackWorkObjectLinkType(StrEnum):
    INVESTIGATION = "investigation"


class LabelledCustomField(EntityCustomField):
    """
    slack_sdk leaves empty strings out of `to_dict()`, but Slack drops custom fields without a
    label, so this always sends one.
    """

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, **super().to_dict()}


class RefreshableEntityMetadata(EntityMetadata):
    """slack_sdk has no `is_refreshable` yet, so this sends it when it's set."""

    def __init__(self, *, is_refreshable: bool | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.is_refreshable = is_refreshable

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        if self.is_refreshable is not None:
            data["is_refreshable"] = self.is_refreshable
        return data


def _org_link_regexes(path: str) -> list[re.Pattern[str]]:
    """Matchers for an org-scoped Sentry path, with and without customer domains."""
    end = r"/?(?=[?#]|$)"
    return [
        re.compile(rf"^https?\://[^/]+/organizations/(?P<org_slug>[^/]+)/{path}{end}"),
        re.compile(rf"^https?\://(?P<org_slug>[^.]+?)\.[^/]+/{path}{end}"),
    ]


# The path after the org for each link type, with an `id` group.
_LINK_REGEXES = {
    SlackWorkObjectLinkType.INVESTIGATION: _org_link_regexes(r"seer/investigations/(?P<id>\d+)"),
}


class ParsedSlackWorkObject(TypedDict):
    """
    What a link or `external_ref` points at, parsed without any lookups so the control silo can
    route on it too. Unverified: the organization may not exist or be installed, and the object
    may not belong to it. Use `SlackWorkObject` for anything beyond routing.
    """

    link_type: SlackWorkObjectLinkType
    # A URL carries the slug, an `external_ref` the id; the other is None.
    organization_slug: str | None
    organization_id: int | None
    object_id: str


class SlackWorkObject(TypedDict):
    """A Work Object whose organization and object have been checked against the integration."""

    link_type: SlackWorkObjectLinkType
    organization: Organization
    object_id: str


def _validate_organization(
    *,
    integration: Integration | RpcIntegration,
    organization_slug: str | None = None,
    organization_id: int | None = None,
) -> Organization | None:
    lookup = {"slug": organization_slug} if organization_id is None else {"id": organization_id}
    organization = Organization.objects.get_or_none(**lookup, status=OrganizationStatus.ACTIVE)
    if organization is None or not features.has(WORK_OBJECTS_FEATURE, organization):
        return None
    if not integration_service.get_organization_integrations(
        integration_id=integration.id, organization_id=organization.id, status=ObjectStatus.ACTIVE
    ):
        return None
    return organization


def _validate_work_object(
    *,
    link_type: SlackWorkObjectLinkType,
    object_id: str,
    organization: Organization | None,
) -> SlackWorkObject | None:
    if organization is None:
        return None

    if not object_id.isdigit():
        return None

    belongs_to_organization = False
    match link_type:
        case SlackWorkObjectLinkType.INVESTIGATION:
            belongs_to_organization = Notebook.objects.filter(
                id=int(object_id), organization_id=organization.id
            ).exists()

    if not belongs_to_organization:
        return None

    return SlackWorkObject(link_type=link_type, organization=organization, object_id=object_id)


def parse_work_object_url(url: str) -> ParsedSlackWorkObject | None:
    for link_type, regexes in _LINK_REGEXES.items():
        for regex in regexes:
            if match := regex.match(url):
                return ParsedSlackWorkObject(
                    link_type=link_type,
                    organization_slug=match["org_slug"],
                    organization_id=None,
                    object_id=match["id"],
                )
    return None


def parse_external_ref(external_ref: Any) -> ParsedSlackWorkObject | None:
    """Parses a `create_external_ref` value."""
    if not isinstance(external_ref, dict):
        return None
    organization_id, _, object_id = str(external_ref.get("id", "")).partition(":")
    try:
        link_type = SlackWorkObjectLinkType(str(external_ref.get("type")))
    except ValueError:
        return None
    if not organization_id.isdigit() or not object_id:
        return None
    return ParsedSlackWorkObject(
        link_type=link_type,
        organization_slug=None,
        organization_id=int(organization_id),
        object_id=object_id,
    )


def _verify(
    parsed: ParsedSlackWorkObject | None, integration: Integration | RpcIntegration
) -> SlackWorkObject | None:
    if parsed is None:
        return None
    return _validate_work_object(
        link_type=parsed["link_type"],
        object_id=parsed["object_id"],
        organization=_validate_organization(
            integration=integration,
            organization_slug=parsed["organization_slug"],
            organization_id=parsed["organization_id"],
        ),
    )


def get_work_object_from_url(
    *, url: str, integration: Integration | RpcIntegration
) -> SlackWorkObject | None:
    return _verify(parse_work_object_url(url), integration)


def get_work_object_from_external_ref(
    *, external_ref: Any, integration: Integration | RpcIntegration
) -> SlackWorkObject | None:
    return _verify(parse_external_ref(external_ref), integration)


def create_external_ref(
    *, organization_id: int, link_type: SlackWorkObjectLinkType, object_id: str
) -> ExternalRef:
    """
    Stable reference for Slack's Work Objects, since the "id" needs to be globally unique, and we
    can use this for routing from the control silo.
    """
    return ExternalRef(id=f"{organization_id}:{object_id}", type=link_type.value)


def slack_users(
    *,
    integration: Integration | RpcIntegration,
    organization_id: int,
    people: Sequence[InvestigationParticipant],
    limit: int = MAX_USERS,
) -> str | None:
    """
    The first `limit` people, then "+N more", as markdown. A person whose email belongs to a
    verified org member with a linked Slack identity is @mentioned; anyone else shows by name,
    since Slack's user type renders names alone as external users.
    """
    total = len(people)
    people = people[:limit]
    emails = [person["email"] for person in people if "email" in person]
    user_ids = {
        useremail.email.lower(): user.id
        for user in (
            user_service.get_many_by_email(emails=emails, organization_id=organization_id)
            if emails
            else []
        )
        for useremail in user.useremails
        if useremail.is_verified
    }
    users: list[str] = []
    for person in people:
        user_id = user_ids.get(person.get("email", "").lower())
        # TODO(Leander): We can't replace this with one RPC call yet, since `get_identities` expects
        # one user, so looping this for now.
        identity = (
            identity_service.get_identity(
                filter={
                    "user_id": user_id,
                    "provider_type": integration.provider,
                    "provider_ext_id": integration.external_id,
                }
            )
            if user_id is not None
            else None
        )
        if identity is not None:
            users.append(f"<@{identity.external_id}>")
        else:
            users.append(escape_slack_text(person["name"]))
    if total > limit:
        users.append(f"+{total - limit} more")
    return ", ".join(users) or None


def text_field(
    *, key: str, label: str, value: str | None, long: bool = True, tag_color: str | None = None
) -> EntityCustomField | None:
    # Plain strings, not markdown: generated text must not be able to mention people or channels.
    if not value:
        return None
    return LabelledCustomField(
        key=key, label=label, type="string", long=long or None, tag_color=tag_color, value=value
    )


def markdown_field(*, key: str, label: str, value: str | None) -> EntityCustomField | None:
    # Callers must escape anything user-supplied, so it can't mention people or channels.
    if not value:
        return None
    return LabelledCustomField(key=key, label=label, type="string", format="markdown", value=value)


def users_field(*, key: str, label: str, users: str | None) -> EntityCustomField | None:
    # Markdown so the mentions render; slack_users escapes the names.
    return markdown_field(key=key, label=label, value=users)


def image_field(
    *, key: str, label: str, image_url: str | None, alt_text: str | None = None
) -> EntityCustomField | None:
    # Slack fetches the image itself, so the URL must be publicly reachable.
    if not image_url:
        return None
    return LabelledCustomField(
        key=key,
        label=label,
        type="slack#/types/image",
        image_url=image_url,
        alt_text=alt_text or label,
    )


def build_entity(
    *,
    organization: Organization,
    object_id: str,
    link_type: SlackWorkObjectLinkType,
    entity_type: str,
    display_type: str,
    url: str,
    app_unfurl_url: str | None,
    title: str,
    last_modified: datetime,
    fields: EntityFields,
    custom_fields: Sequence[EntityCustomField | None],
    display_order: Sequence[str],
    is_refreshable: bool | None = None,
) -> EntityMetadata:
    """
    A Work Object entity, sent as `metadata=EventAndEntityMetadata(entities=[...])` to
    `chat.unfurl` or `chat.postMessage`, or as the flexpane's `metadata` to
    `entity.presentDetails`. `is_refreshable=False` hides the card's refresh button.
    """
    present_custom_fields = [field for field in custom_fields if field is not None]
    present = {*fields.to_dict(), *(field.key for field in present_custom_fields)}
    return RefreshableEntityMetadata(
        is_refreshable=is_refreshable,
        url=url,
        app_unfurl_url=app_unfurl_url or None,
        external_ref=create_external_ref(
            organization_id=organization.id, link_type=link_type, object_id=object_id
        ),
        entity_type=entity_type,
        entity_payload=EntityPayload(
            attributes=EntityAttributes(
                title=EntityTitle(text=title),
                display_type=display_type,
                product_name="Sentry",
                # Slack refreshes on this, so cards can leave out date_updated.
                metadata_last_modified=int(last_modified.timestamp()),
            ),
            fields=fields,
            custom_fields=list(present_custom_fields),
            display_order=[key for key in display_order if key in present],
            actions=EntityActions(
                primary_actions=[
                    EntityActionButton(
                        text="Open in Sentry",
                        action_id="work_object_open_in_sentry",
                        url=url,
                    )
                ]
            ),
        ),
    )
