from __future__ import annotations

from typing import Any

from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLink,
    build_entity,
    slack_users,
    text_field,
    users_field,
)
from sentry.investigations.models.orchestration import InvestigationOrchestrationStatus
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook
from sentry.notebooks.models.notebook import NotebookStatus
from sentry.seer.entrypoints.slack.investigation_status import _build_next_step


def get_status(*, investigation: Notebook) -> str:
    if investigation.status == NotebookStatus.ARCHIVED:
        return "Archived"
    run = getattr(investigation, "orchestration_run", None)
    if run is None:
        return "Draft"
    match run.status:
        case InvestigationOrchestrationStatus.AWAITING_INPUT:
            return "Needs input"
        case InvestigationOrchestrationStatus.PENDING | InvestigationOrchestrationStatus.PROCESSING:
            return "Investigating"
        case InvestigationOrchestrationStatus.COMPLETED:
            return "Complete"
        case InvestigationOrchestrationStatus.FAILED:
            return "Failed"
        case InvestigationOrchestrationStatus.CANCELLED:
            return "Cancelled"
    return "Investigating"


def build_investigation_entity(
    *,
    organization: Organization,
    object_id: str,
    integration: Integration | RpcIntegration,
    app_unfurl_url: str,
) -> dict[str, Any] | None:
    if not has_notebooks_access(organization):
        return None
    investigation = Notebook.objects.select_related(
        "organization", "orchestration_run"
    ).get_or_none(id=int(object_id), organization_id=organization.id)
    if investigation is None:
        return None

    run = getattr(investigation, "orchestration_run", None)
    next_step = _build_next_step(run=run) if run else None
    # Viewer rows outlive org membership, so drop people who have left the org.
    viewers = investigation.seen_by.filter(
        user_id__in=OrganizationMember.objects.filter(organization_id=organization.id).values(
            "user_id"
        )
    ).order_by("-last_seen")
    return build_entity(
        organization=organization,
        object_id=object_id,
        link_type=SlackWorkObjectLink.INVESTIGATION,
        entity_type="slack#/entities/incident",
        display_type="Investigation",
        url=investigation.get_absolute_url(),
        app_unfurl_url=app_unfurl_url,
        title=investigation.title,
        last_modified=max(investigation.date_updated, run.date_updated)
        if run
        else investigation.date_updated,
        fields={"status": {"value": get_status(investigation=investigation)}},
        custom_fields=[
            # Slack labels the standard description field, so the summary is a custom field.
            text_field(key="summary", label="", value=investigation.summary),
            text_field(
                key="next_step",
                label="Next step",
                value=next_step["title"] if next_step else None,
            ),
            users_field(
                key="participants",
                label="Participants",
                users=slack_users(
                    integration=integration,
                    user_ids=list(viewers.values_list("user_id", flat=True)),
                ),
            ),
        ],
        display_order=["summary", "next_step", "status", "participants"],
    )
