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
    EntityArrayItemField,
    EntityAttributes,
    EntityCustomField,
    EntityMetadata,
    EntityPayload,
    EntityTitle,
    EntityUserField,
    EntityUserIDField,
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
from sentry.models.organization import Organization, OrganizationStatus
from sentry.users.services.user.service import user_service

WORK_OBJECTS_FEATURE = "organizations:investigations-first-class-slack"
USER_TYPE = "slack#/types/user"
MAX_USERS = 3


EntityFields = ContentItemEntityFields | FileEntityFields | IncidentEntityFields | TaskEntityFields


class SlackWorkObjectLink(StrEnum):
    INVESTIGATION = "investigation"


class LabeledCustomField(EntityCustomField):
    """
    slack_sdk leaves empty strings out of `to_dict()`, but Slack drops custom fields without a
    label, so this always sends one.
    """

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, **super().to_dict()}


def _org_link_regexes(path: str) -> list[re.Pattern[str]]:
    """Matchers for an org-scoped Sentry path, with and without customer domains."""
    end = r"/?(?=[?#]|$)"
    return [
        re.compile(rf"^https?\://[^/]+/organizations/(?P<org_slug>[^/]+)/{path}{end}"),
        re.compile(rf"^https?\://(?P<org_slug>[^.]+?)\.[^/]+/{path}{end}"),
    ]


# The path after the org for each link type, with an `id` group.
_LINK_REGEXES = {
    SlackWorkObjectLink.INVESTIGATION: _org_link_regexes(r"seer/investigations/(?P<id>\d+)"),
}


class WorkObjectLinkMatch(TypedDict):
    link_type: SlackWorkObjectLink
    organization_slug: str
    object_id: str


def match_work_object_link(*, url: str) -> WorkObjectLinkMatch | None:
    """The link type, org slug and object id of a Work Object link, or None for other links."""
    for link_type, regexes in _LINK_REGEXES.items():
        for regex in regexes:
            if match := regex.match(url):
                return WorkObjectLinkMatch(
                    link_type=link_type, organization_slug=match["org_slug"], object_id=match["id"]
                )
    return None


def resolve_organization(
    *, integration: Integration | RpcIntegration, organization_slug: str
) -> Organization | None:
    organization = Organization.objects.get_or_none(
        slug=organization_slug, status=OrganizationStatus.ACTIVE
    )
    if organization is None or not features.has(WORK_OBJECTS_FEATURE, organization):
        return None
    if not integration_service.get_organization_integrations(
        integration_id=integration.id, organization_id=organization.id, status=ObjectStatus.ACTIVE
    ):
        return None
    return organization


def create_external_ref(
    *, organization_id: int, link_type: SlackWorkObjectLink, object_id: str
) -> ExternalRef:
    """
    Stable reference for Slack's Work Objects, since the "id" needs to be globally unique, and we
    can use this for routing from the control silo.
    """
    return ExternalRef(id=f"{organization_id}:{object_id}", type=link_type.value)


def slack_users(
    *, integration: Integration | RpcIntegration, user_ids: Sequence[int]
) -> list[EntityArrayItemField]:
    """
    The first MAX_USERS users as their linked Slack user or their name, then "+N more".
    """
    total = len(user_ids)
    user_ids = user_ids[:MAX_USERS]
    names = {user.id: user.name for user in user_service.get_many_by_id(ids=list(user_ids))}
    users: list[EntityUserIDField | EntityUserField] = []
    for user_id in user_ids:
        # TODO(Leander): We can't replace this with one RPC call yet, since `get_identities` expects
        # one user, so looping this for now.
        identity = identity_service.get_identity(
            filter={
                "user_id": user_id,
                "provider_type": integration.provider,
                "provider_ext_id": integration.external_id,
            }
        )
        if identity is not None:
            users.append(EntityUserIDField(user_id=identity.external_id))
        elif names.get(user_id):
            users.append(EntityUserField(text=names[user_id]))
    if total > len(users):
        users.append(EntityUserField(text=f"+{total - len(users)} more"))
    return [EntityArrayItemField(type=USER_TYPE, user=user) for user in users]


def text_field(*, key: str, label: str, value: str | None) -> EntityCustomField | None:
    # Plain strings, not markdown: generated text must not be able to mention people or channels.
    if not value:
        return None
    return LabeledCustomField(key=key, label=label, type="string", long=True, value=value)


def users_field(
    *, key: str, label: str, users: list[EntityArrayItemField]
) -> EntityCustomField | None:
    if not users:
        return None
    return LabeledCustomField(
        key=key, label=label, type="array", item_type=USER_TYPE, value=list(users)
    )


def image_field(*, key: str, label: str, image_url: str | None) -> EntityCustomField | None:
    # Slack fetches the image itself, so the URL must be publicly reachable.
    if not image_url:
        return None
    return LabeledCustomField(
        key=key, label=label, type="slack#/types/image", image_url=image_url, alt_text=label
    )


def build_entity(
    *,
    organization: Organization,
    object_id: str,
    link_type: SlackWorkObjectLink,
    entity_type: str,
    display_type: str,
    url: str,
    app_unfurl_url: str | None,
    title: str,
    last_modified: datetime,
    fields: EntityFields,
    custom_fields: Sequence[EntityCustomField | None],
    display_order: Sequence[str],
) -> EntityMetadata:
    """
    A Work Object entity, sent as `metadata=EventAndEntityMetadata(entities=[...])` to
    `chat.unfurl` or `chat.postMessage`. Only unfurls have an `app_unfurl_url`.
    """
    present_custom_fields = [field for field in custom_fields if field is not None]
    present = {*fields.to_dict(), *(field.key for field in present_custom_fields)}
    return EntityMetadata(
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
