from __future__ import annotations

import logging
from typing import Any

from slack_sdk.models.metadata import EntityMetadata

from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.slack.requests.event import SlackEventRequest
from sentry.integrations.slack.views.link_identity import build_linking_url
from sentry.integrations.slack.work_objects.base import (
    SlackWorkObject,
    SlackWorkObjectLinkType,
    get_work_object_from_external_ref,
    get_work_object_from_url,
)
from sentry.integrations.slack.work_objects.investigations import (
    build_investigation_details,
    build_investigation_entity,
    get_notebook,
)
from sentry.models.organizationmember import InviteStatus, OrganizationMember

logger = logging.getLogger(__name__)

# TODO(Leander): We can add some custom language or disclose partial info if we want
# Per https://docs.slack.dev/reference/methods/entity.presentdetails#errors
NOT_FOUND = {"error": {"status": "not_found"}}
RESTRICTED = {"error": {"status": "restricted"}}


def build_work_object_entity(
    *,
    work_object: SlackWorkObject,
    integration: Integration | RpcIntegration,
    url: str,
) -> EntityMetadata | None:
    # TODO(Leander): Support other link types for Work Objects
    if work_object["link_type"] == SlackWorkObjectLinkType.INVESTIGATION:
        notebook = get_notebook(
            organization=work_object["organization"], notebook_id=work_object["object_id"]
        )
        if notebook is None:
            return None
        return build_investigation_entity(
            notebook=notebook, integration=integration, app_unfurl_url=url
        )


def get_work_object_details(*, slack_request: SlackEventRequest) -> dict[str, Any]:
    """
    Returns SlackSdkClient().entity_presentDetails arguments for a work object flexpane.
    Displays a missing resource error, prompts account linking, or displays work object contents.
    See https://docs.slack.dev/messaging/work-objects-implementation#implementation-flexpane
    """
    integration = slack_request.integration
    work_object = get_work_object_from_external_ref(
        external_ref=slack_request.dm_data.get("external_ref"), integration=integration
    )
    if work_object is None:
        return NOT_FOUND
    organization = work_object["organization"]

    user = slack_request.get_identity_user()
    if user is None:
        return {
            "user_auth_required": True,
            "user_auth_url": build_linking_url(
                integration=integration,
                slack_id=slack_request.user_id,
                channel_id=slack_request.channel_id or None,
                response_url=None,
            ),
        }

    if not OrganizationMember.objects.filter(
        organization_id=organization.id,
        user_id=user.id,
        invite_status=InviteStatus.APPROVED.value,
    ).exists():
        return RESTRICTED

    metadata = None
    # TODO(Leander): Support other link types for Work Objects
    if work_object["link_type"] == SlackWorkObjectLinkType.INVESTIGATION:
        notebook = get_notebook(
            organization=organization, notebook_id=work_object["object_id"], actor=user
        )
        if notebook is not None:
            metadata = build_investigation_details(notebook=notebook, integration=integration)

    if not metadata:
        return NOT_FOUND

    return {"metadata": metadata}


def get_work_object_entities(*, slack_request: SlackEventRequest) -> list[EntityMetadata]:
    """
    Looks at the slack data and extracts links, attempting to create Work Objects from them.
    See https://docs.slack.dev/messaging/work-objects-implementation
    """
    integration = slack_request.integration
    data = slack_request.data.get("event", {})
    urls = [link["url"] for link in data.get("links", []) if isinstance(link.get("url"), str)]

    entities: dict[str, EntityMetadata] = {}
    for url in urls:
        if url in entities:
            continue
        try:
            work_object = get_work_object_from_url(url=url, integration=integration)
            entity = (
                build_work_object_entity(work_object=work_object, integration=integration, url=url)
                if work_object is not None
                else None
            )
        except Exception:
            logger.exception(
                "slack.work_object.build_failed",
                extra={"integration_id": integration.id, "url": url},
            )
            entity = None
        if entity is not None:
            entities[url] = entity
    return list(entities.values())
