"""
Let the person approving an OAuth request authorize one of their organization's service
accounts instead of themselves. The token is still an ordinary OAuth token, with refresh,
but it carries the account's ID, and authentication swaps its identity for the account's.

The checks match the ones for minting a service account token by hand, because an OAuth
token is also a credential handed to the caller.
"""

from collections.abc import Sequence
from enum import Enum

from sentry import features
from sentry.auth import access
from sentry.auth.access import Access
from sentry.models.apiapplication import ApiApplication
from sentry.organizations.services.organization import (
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.service_accounts.endpoints.organization_service_accounts import (
    FEATURE_FLAG,
    hidden_project_ids,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.users.services.user.service import user_service


class ServiceAccountSelectionError(Enum):
    ORGANIZATION_REQUIRED = "organization_required"
    INVALID = "invalid"
    NOT_PERMITTED = "not_permitted"
    SCOPES_NOT_GRANTABLE = "scopes_not_grantable"


class InvalidServiceAccountSelection(Exception):
    def __init__(self, reason: ServiceAccountSelectionError) -> None:
        self.reason = reason
        self.public_message = {
            ServiceAccountSelectionError.ORGANIZATION_REQUIRED: "Service accounts can only be authorized for an organization.",
            ServiceAccountSelectionError.INVALID: "Invalid service account selection.",
            ServiceAccountSelectionError.NOT_PERMITTED: "You can't authorize this service account.",
            ServiceAccountSelectionError.SCOPES_NOT_GRANTABLE: "The service account or you lack scopes this application requests.",
        }[reason]
        super().__init__(self.public_message)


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


def _can_authorize(
    user_access: Access, service_account: ServiceAccount, scopes: Sequence[str]
) -> bool:
    requested = set(scopes)
    return (
        requested <= set(service_account.scope_list)
        and requested <= user_access.scopes
        # The token reaches every project the account does, so the approver must too.
        and (user_access.has_global_access or not service_account.all_projects)
        and not hidden_project_ids(user_access, service_account)
    )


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
        raise InvalidServiceAccountSelection(ServiceAccountSelectionError.ORGANIZATION_REQUIRED)

    try:
        service_account_id = int(selected_service_account_id)
    except ValueError:
        raise InvalidServiceAccountSelection(ServiceAccountSelectionError.INVALID)

    user_access = _get_manager_access(user_id, organization_id)
    if user_access is None:
        raise InvalidServiceAccountSelection(ServiceAccountSelectionError.NOT_PERMITTED)

    try:
        service_account = ServiceAccount.objects.get(
            id=service_account_id, organization_id=organization_id, is_active=True
        )
    except ServiceAccount.DoesNotExist:
        raise InvalidServiceAccountSelection(ServiceAccountSelectionError.INVALID)

    if not _can_authorize(user_access, service_account, scopes):
        raise InvalidServiceAccountSelection(ServiceAccountSelectionError.SCOPES_NOT_GRANTABLE)

    return service_account.id
