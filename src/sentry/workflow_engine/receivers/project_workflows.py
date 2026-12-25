import logging
from typing import Any

from django.db import router, transaction

from sentry.models.project import Project
from sentry.signals import alert_rule_created, project_created
from sentry.workflow_engine.defaults.workflows import ensure_default_workflows
from sentry.workflow_engine.models import Workflow

logger = logging.getLogger(__name__)


def create_default_workflows(
    project: Project,
    default_rules: bool = True,
    **kwargs: Any,
) -> None:
    if not default_rules:
        return

    with transaction.atomic(router.db_for_write(Workflow)):
        workflows = ensure_default_workflows(project)

    try:
        user = project.organization.get_default_owner()
    except IndexError:
        logger.warning(
            "workflow_engine.default_workflow_created.missing_owner",
            extra={"organization_id": project.organization_id},
        )
        return

    # Creating a project with the default alert completes the quick start's
    # "Configure an Issue Alert" task.
    for workflow in workflows:
        alert_rule_created.send_robust(
            sender=type(project),
            user=user,
            organization=project.organization,
            project=project,
            rule_id=workflow.id,
            rule_type="issue",
            is_api_token=False,
        )


project_created.connect(
    create_default_workflows,
    dispatch_uid="create_default_workflows",
    weak=False,
)
