"""
Let the person approving an OAuth request authorize one of their organization's service
accounts instead of themselves. The token endpoint then issues a service account token for
the application, with refresh, which authenticates as the account.

The checks match the ones for minting a service account token by hand, because an OAuth
token is also a credential handed to the caller. That includes the SSO and 2FA state the
organization's endpoints require of the approver's session.
"""

from collections.abc import Sequence

from django.http import HttpRequest

from sentry import audit_log, features
from sentry.auth import access
from sentry.auth.access import Access
from sentry.auth.principal import require_user
from sentry.models.apiapplication import ApiApplication
from sentry.organizations.services.organization import organization_service
from sentry.service_accounts.audit import oauth_approval_audit_log_data
from sentry.service_accounts.endpoints.organization_service_accounts import (
    FEATURE_FLAG,
    reaches_account_projects,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.utils.audit import create_audit_entry
from sentry.utils.auth import has_completed_sso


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
    if not features.has(FEATURE_FLAG, org_context.organization, actor=user):
        raise InvalidServiceAccountSelection("You can't authorize this service account.")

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


def resolve_service_account_selection(
    request: HttpRequest,
    application: ApiApplication,
    selected_organization_id: str | None,
    selected_service_account_id: str | None,
    scopes: Sequence[str],
) -> int | None:
    """
    Return the service account the approver chose, or None when they authorize themselves.
    It calls other silos, so call it outside a transaction.
    """
    if selected_service_account_id is None:
        return None

    if not application.requires_org_level_access or selected_organization_id is None:
        raise InvalidServiceAccountSelection(
            "Service accounts can only be authorized for an organization."
        )

    try:
        organization_id = int(selected_organization_id)
        service_account_id = int(selected_service_account_id)
    except ValueError:
        raise InvalidServiceAccountSelection("Invalid service account selection.")

    user_access = _get_manager_access(request, organization_id)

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
    service_account_id: int | None,
    scopes: Sequence[str],
) -> None:
    """Record that the approver handed a service account to an application."""
    if service_account_id is None:
        return
    service_account = ServiceAccount.objects.get(id=service_account_id)
    create_audit_entry(
        request,
        organization_id=service_account.organization_id,
        target_object=service_account.id,
        event=audit_log.get_event_id("SERVICE_ACCOUNT_TOKEN_ADD"),
        data=oauth_approval_audit_log_data(service_account, application, scopes),
    )
