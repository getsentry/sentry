import logging
from typing import Any

from django.db import router, transaction

from sentry.auth.principal import RequestPrincipal, has_user
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.models.project import Project
from sentry.signals import alert_rule_created, project_created
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service
from sentry.workflow_engine.defaults.workflows import ensure_default_workflows
from sentry.workflow_engine.models import Workflow

logger = logging.getLogger(__name__)


def _get_project_creator(
    project: Project, user: RequestPrincipal | None, user_id: int | None
) -> User | RpcUser:
    """Attribute the default alert to the same user as the `project.created` event."""
    if user_id is not None:
        with in_test_hide_transaction_boundary():
            creator = user_service.get_user(user_id=user_id)
        if creator is not None:
            return creator
    elif user is not None and has_user(user):
        return user

    return project.organization.get_default_owner()


def create_default_workflows(
    project: Project,
    default_rules: bool = True,
    user: RequestPrincipal | None = None,
    user_id: int | None = None,
    **kwargs: Any,
) -> None:
    if not default_rules:
        return

    with transaction.atomic(router.db_for_write(Workflow)):
        workflows = ensure_default_workflows(project)

    try:
        creator = _get_project_creator(project, user, user_id)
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
            user=creator,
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
