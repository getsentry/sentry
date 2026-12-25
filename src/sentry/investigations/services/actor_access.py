from __future__ import annotations

from collections.abc import Iterable

from rest_framework.exceptions import PermissionDenied

from sentry.auth.access import ServiceAccountAccess, from_service_account_auth, from_user
from sentry.investigations.models import WorkflowRun
from sentry.models.organization import Organization
from sentry.notebooks.access import (
    NOTEBOOK_SCOPES,
    NOTEBOOK_WRITE_SCOPES,
    has_notebooks_access,
    service_account_reaches,
    service_account_reaches_notebook,
)
from sentry.notebooks.models import Notebook
from sentry.notebooks.services.notebooks import (
    NotebookValidationError,
    _validate_project_ids,
)
from sentry.service_accounts.auth import resolve_service_account
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service
from sentry.viewer_context import Actor, ActorId, ActorType, ViewerContext


def user_can_investigate(organization: Organization, user: RpcUser | None) -> bool:
    """Open membership gives a member with an investigation scope every active project."""
    access = from_user(user, organization=organization)
    return any(access.has_scope(scope) for scope in NOTEBOOK_SCOPES) and (
        has_notebooks_access(organization, actor=user)
    )


def _investigation_service_account_access(
    organization: Organization, account_id: int | None
) -> ServiceAccountAccess | None:
    if account_id is None:
        return None
    authenticated = resolve_service_account(account_id, organization.id)
    if authenticated is None:
        return None
    _, token = authenticated
    access = from_service_account_auth(token, organization.id)
    if (
        not isinstance(access, ServiceAccountAccess)
        or not any(access.has_scope(scope) for scope in NOTEBOOK_SCOPES)
        or not has_notebooks_access(organization)
    ):
        return None
    return access


def resolve_investigation_service_account(
    *, organization: Organization, account_id: int | None, project_ids: Iterable[int]
) -> ViewerContext:
    """Resolve the saved account and validate its current investigation project access."""
    access = _investigation_service_account_access(organization, account_id)
    if (
        access is None
        or not any(access.has_scope(scope) for scope in NOTEBOOK_WRITE_SCOPES)
        or not service_account_reaches(access, _validate_project_ids(organization.id, project_ids))
    ):
        raise PermissionDenied
    return ViewerContext(
        organization_id=organization.id,
        actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account_id),
    )


def service_account_can_read_notebook(notebook: Notebook) -> bool:
    """Whether the service account that created the notebook can still read all of it."""
    access = _investigation_service_account_access(
        notebook.organization, notebook.created_by_service_account_id
    )
    return access is not None and service_account_reaches_notebook(access, notebook)


def workflow_owner_has_project_access(organization: Organization, run: WorkflowRun) -> bool:
    if run.service_account_id is None:
        return True
    # Storage owner views are called as SYSTEM. Resolve the saved owner's current grants.
    access = _investigation_service_account_access(organization, run.service_account_id)
    if access is None:
        return False
    notebook = Notebook.objects.filter(
        organization=organization,
        notebookworkflowrun__organization=organization,
        notebookworkflowrun__run_id=run.uuid,
    ).get_or_none()
    if notebook is None:
        # A run without a notebook has no recorded evidence scope.
        return access.has_all_projects
    return service_account_reaches_notebook(access, notebook)


def actor_can_investigate(
    *, organization: Organization, actor: ActorId | None, project_ids: Iterable[int]
) -> bool:
    """Whether an investigation's creator could still create it with these projects."""
    if actor is None or actor.id is None:
        return False
    if actor.type == ActorType.USER:
        return user_can_investigate(organization, user_service.get_user(user_id=actor.id))
    try:
        resolve_investigation_service_account(
            organization=organization, account_id=actor.id, project_ids=project_ids
        )
    except (PermissionDenied, NotebookValidationError):
        return False
    return True
