"""
Let the person approving an OAuth request authorize one of their organization's service
accounts instead of themselves. The token is still an ordinary OAuth token, with refresh,
but it carries the account's ID, and authentication swaps its identity for the account's.

The checks match the ones for minting a service account token by hand, because an OAuth
token is also a credential handed to the caller.
"""

from collections.abc import Sequence

from django.http import HttpRequest

from sentry import audit_log, features
from sentry.auth import access
from sentry.auth.access import Access
from sentry.models.apiapplication import ApiApplication
from sentry.organizations.services.organization import (
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.service_accounts.audit import oauth_token_audit_log_data
from sentry.service_accounts.endpoints.organization_service_accounts import (
    FEATURE_FLAG,
    reaches_account_projects,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.users.services.user.service import user_service
from sentry.utils.audit import create_audit_entry


class InvalidServiceAccountSelection(Exception):
    """The message is shown to the approver."""


def _get_manager_access(user_id: int, organization_id: int) -> Access | None:
    """The approver's access in the org, when they may hand out its service accounts."""
    user = user_service.get_user(user_id=user_id)
    org_context: RpcUserOrganizationContext | None = organization_service.get_organization_by_id(
        id=organization_id, user_id=user_id
    )
    if user is None or org_context is None or org_context.member is None:
        return None
    if not features.has(FEATURE_FLAG, org_context.organization, actor=user):
        return None
    user_access = access.from_user_and_rpc_user_org_context(
        user=user, rpc_user_org_context=org_context
    )
    if not user_access.has_scope("service_account:write"):
        return None
    return user_access


def resolve_service_account_selection(
    application: ApiApplication,
    user_id: int,
    organization_id: int | None,
    selected_service_account_id: str | None,
    scopes: Sequence[str],
) -> int | None:
    """
    Return the service account the approver chose, or None when they authorize themselves.
    It calls other silos, so call it outside a transaction.
    """
    if selected_service_account_id is None:
        return None

    if not application.requires_org_level_access or organization_id is None:
        raise InvalidServiceAccountSelection(
            "Service accounts can only be authorized for an organization."
        )

    try:
        service_account_id = int(selected_service_account_id)
    except ValueError:
        raise InvalidServiceAccountSelection("Invalid service account selection.")

    user_access = _get_manager_access(user_id, organization_id)
    if user_access is None:
        raise InvalidServiceAccountSelection("You can't authorize this service account.")

    try:
        service_account = ServiceAccount.objects.get(
            id=service_account_id, organization_id=organization_id, is_active=True
        )
    except ServiceAccount.DoesNotExist:
        raise InvalidServiceAccountSelection("Invalid service account selection.")

    requested = set(scopes)
    if not (
        requested <= set(service_account.scope_list)
        and requested <= user_access.scopes
        and reaches_account_projects(user_access, service_account)
    ):
        raise InvalidServiceAccountSelection(
            "The service account or you lack scopes this application requests."
        )

    return service_account.id


def audit_service_account_authorization(
    request: HttpRequest,
    application: ApiApplication,
    selected_organization_id: str | None,
    selected_service_account_id: str | None,
    scopes: Sequence[str],
) -> None:
    """
    Record that the approver handed a service account to an application. Call it once the
    approval succeeded, which means the selection was valid.
    """
    if selected_organization_id is None or selected_service_account_id is None:
        return
    organization_id = int(selected_organization_id)
    service_account = ServiceAccount.objects.get(
        id=int(selected_service_account_id), organization_id=organization_id
    )
    create_audit_entry(
        request,
        organization_id=organization_id,
        target_object=service_account.id,
        event=audit_log.get_event_id("SERVICE_ACCOUNT_TOKEN_ADD"),
        data=oauth_token_audit_log_data(service_account, application, scopes),
    )
