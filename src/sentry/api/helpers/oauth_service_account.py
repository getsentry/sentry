"""
Let the person approving an OAuth request authorize one of their organization's service
accounts instead of themselves. The token endpoint then issues a service account token for
the application, with refresh, which authenticates as the account.

The checks match the ones for minting a service account token by hand, because an OAuth
token is also a credential handed to the caller. That includes the SSO and 2FA state the
organization's endpoints require of the approver's session.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from django.http import HttpRequest

from sentry import audit_log
from sentry.auth import access
from sentry.auth.access import Access
from sentry.auth.principal import require_user
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
from sentry.models.apiapplication import ApiApplication
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import organization_service
from sentry.roles import organization_roles
from sentry.service_accounts.audit import oauth_approval_audit_log_data
from sentry.service_accounts.endpoints.organization_service_accounts import (
    authorizable_service_accounts,
    reaches_account_projects,
)
from sentry.service_accounts.identity import get_service_account
from sentry.service_accounts.models import ServiceAccount, ServiceAccountOwnerKind
from sentry.users.services.user.service import user_service
from sentry.utils.audit import create_audit_entry
from sentry.utils.auth import has_completed_sso


@dataclass(frozen=True)
class ServiceAccountSelection:
    service_account_id: int
    organization_id: int


class InvalidServiceAccountSelection(Exception):
    def __init__(self, public_message: str) -> None:
        # Shown to the approver.
        self.public_message = public_message
        super().__init__(public_message)


def _get_manager_access(request: HttpRequest, organization_id: int) -> Access:
    """The approver's access in the org, when they may hand out its service accounts."""
    user = require_user(request)
    org_context = organization_service.get_organization_by_id(id=organization_id, user_id=user.id)
    if org_context is None or org_context.member is None:
        raise InvalidServiceAccountSelection("Invalid service account selection.")

    user_access = access.from_request_org_and_scopes(
        request=request, rpc_user_org_context=org_context
    )
    if user_access.requires_sso and not (
        has_completed_sso(request, organization_id) and user_access.sso_is_valid
    ):
        raise InvalidServiceAccountSelection(
            "Sign in with your organization's single sign-on to authorize a service account."
        )
    if org_context.organization.flags.require_2fa and not user.has_2fa():
        raise InvalidServiceAccountSelection(
            "Enable two-factor authentication to authorize a service account."
        )
    if not user_access.has_scope("service_account:write"):
        raise InvalidServiceAccountSelection("You can't authorize this service account.")
    return user_access


def get_service_account_organizations(
    user_id: int, scopes: Sequence[str]
) -> list[RpcOrganizationMapping]:
    """
    The approver's organizations where their role may hand out service accounts and an account
    they may hand out has every requested scope. A service account belongs to one organization,
    so the consent page asks for one when the approver picks the service account option, even
    when the application isn't organization-scoped. Only a hint: approval checks the selection in
    full, including SSO, 2FA and project access.
    """
    organization_ids = {
        mapping.organization_id
        for mapping in OrganizationMemberMapping.objects.filter(user_id=user_id)
        if "service_account:write" in organization_roles.get(mapping.role).scopes
    }
    if not organization_ids:
        return []

    requested = set(scopes)
    with_account = {
        organization_id
        for organization_id, scope_list in authorizable_service_accounts()
        .filter(organization_id__in=organization_ids)
        .values_list("organization_id", "scope_list")
        if requested <= set(scope_list)
    }
    if not with_account:
        return []

    return [
        organization
        for organization in user_service.get_organizations(user_id=user_id, only_visible=True)
        if organization.id in with_account
    ]


def resolve_service_account_selection(
    request: HttpRequest,
    selected_organization_id: str | None,
    selected_service_account_id: str | None,
    scopes: Sequence[str],
) -> ServiceAccountSelection | None:
    """
    Return the service account the approver chose, or None when they authorize themselves.
    Works for any application: the account's organization is the one the grant is for.
    It calls other silos, so call it outside a transaction.
    """
    if selected_service_account_id is None:
        return None

    if selected_organization_id is None:
        raise InvalidServiceAccountSelection("Select the service account's organization.")

    try:
        organization_id = int(selected_organization_id)
    except ValueError:
        raise InvalidServiceAccountSelection("Invalid service account selection.")

    user_access = _get_manager_access(request, organization_id)

    service_account = get_service_account(organization_id, selected_service_account_id)
    # Matches `authorizable_service_accounts`: automations own their accounts.
    if (
        service_account is None
        or service_account.owner_kind != ServiceAccountOwnerKind.ORGANIZATION
    ):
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

    return ServiceAccountSelection(
        service_account_id=service_account.id, organization_id=organization_id
    )


def audit_service_account_authorization(
    request: HttpRequest,
    application: ApiApplication,
    selection: ServiceAccountSelection | None,
    scopes: Sequence[str],
) -> None:
    """Record that the approver handed a service account to an application."""
    if selection is None:
        return
    service_account = ServiceAccount.objects.get(id=selection.service_account_id)
    create_audit_entry(
        request,
        organization_id=service_account.organization_id,
        target_object=service_account.id,
        event=audit_log.get_event_id("SERVICE_ACCOUNT_TOKEN_ADD"),
        data=oauth_approval_audit_log_data(service_account, application, scopes),
    )
