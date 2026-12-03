from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from slack_sdk.models.metadata import EntityMetadata

from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLink,
    match_work_object_link,
    resolve_organization,
)
from sentry.integrations.slack.work_objects.investigations import (
    build_investigation_entity,
    get_notebook,
)
from sentry.models.organization import Organization

logger = logging.getLogger(__name__)


def build_work_object_entity(
    *,
    link_type: SlackWorkObjectLink,
    organization: Organization,
    object_id: str,
    integration: Integration | RpcIntegration,
    url: str,
) -> EntityMetadata | None:
    if link_type == SlackWorkObjectLink.INVESTIGATION:
        notebook = get_notebook(organization=organization, notebook_id=object_id)
        if notebook is None:
            return None
        return build_investigation_entity(
            notebook=notebook, integration=integration, app_unfurl_url=url
        )


def get_slack_urls(*, slack_data: Mapping[str, Any]) -> list[str]:
    return [link["url"] for link in slack_data.get("links", []) if isinstance(link.get("url"), str)]


def get_work_object_entities(
    *, integration: Integration | RpcIntegration, slack_data: Mapping[str, Any]
) -> list[EntityMetadata]:
    """
    Looks at the slack data and extracts links, attempting to create Work Objects from them.
    See https://docs.slack.dev/messaging/work-objects-implementation
    """
    entities: dict[str, EntityMetadata] = {}
    for url in get_slack_urls(slack_data=slack_data):
        match = match_work_object_link(url=url)
        if match is None or url in entities:
            continue
        org_slug = match["organization_slug"]
        try:
            organization = resolve_organization(integration=integration, organization_slug=org_slug)
            entity = (
                build_work_object_entity(
                    link_type=match["link_type"],
                    organization=organization,
                    object_id=match["object_id"],
                    integration=integration,
                    url=url,
                )
                if organization is not None
                else None
            )
        except Exception:
            logger.exception(
                "slack.work_object.build_failed",
                extra={"integration_id": integration.id, "org_slug": org_slug},
            )
            entity = None
        if entity is not None:
            entities[url] = entity
    return list(entities.values())
