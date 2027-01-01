"""The organizations a user gives an application when they approve it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from rest_framework import serializers
from rest_framework.request import Request

from sentry.api.helpers.oauth_consent import resolve_organization
from sentry.api.helpers.token_organization_selection import (
    OrganizationSelection,
    are_token_organizations_enabled,
    check_organization_selection,
    get_organization_names,
)
from sentry.api.serializers.rest_framework.oauth_consent import ConsentDecision
from sentry.auth.principal import require_user
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.security.utils import capture_security_activity
from sentry.users.services.user.service import user_service


@dataclass(frozen=True)
class ApplicationOrganizations:
    """The organizations a user chose for an application."""

    # Set for an application that only gets one organization. Its tokens are bound to it.
    organization_id: int | None
    # None while choosing is off. A new authorization then covers all of the user's.
    selection: OrganizationSelection | None


class TokenOrganizationsResponse(TypedDict):
    # What the user chose before, or null when they haven't chosen yet.
    selectedIds: list[str] | None


def get_token_organizations(
    request: Request, application: ApiApplication
) -> TokenOrganizationsResponse | None:
    """What the user chose for the application before, or None while choosing is off."""
    if not are_token_organizations_enabled():
        return None

    user_id = require_user(request).id
    selected_ids = None
    if not application.requires_org_level_access:
        authorization = ApiAuthorization.objects.get_or_none(
            application=application, user_id=user_id, organization_id=None
        )
        if authorization is not None:
            selected_ids = authorization.organization_ids
    if selected_ids is None:
        return {"selectedIds": None}

    # One that is being deleted is still in the list, but can't be approved again.
    available_ids = {
        org.id for org in user_service.get_organizations(user_id=user_id, only_visible=True)
    }
    return {"selectedIds": [str(org_id) for org_id in selected_ids if org_id in available_ids]}


def check_application_organizations(
    request: Request, application: ApiApplication, decision: ConsentDecision
) -> ApplicationOrganizations:
    """
    Check that the user may give the application the organizations they chose.

    This can call other cells, so don't call it in a transaction.
    """
    user_id = require_user(request).id
    organization_id = resolve_organization(
        application, user_id, decision["selected_organization_id"]
    )
    if not are_token_organizations_enabled():
        return ApplicationOrganizations(organization_id=organization_id, selection=None)

    chosen = decision["organization_ids"] if organization_id is None else [organization_id]
    if chosen is None:
        raise serializers.ValidationError(
            {"organizationIds": ["Choose the organizations this application can access."]}
        )
    authorization = ApiAuthorization.objects.get_or_none(
        application=application, user_id=user_id, organization_id=organization_id
    )
    current_ids = authorization.organization_ids if authorization is not None else None
    return ApplicationOrganizations(
        organization_id=organization_id,
        selection=check_organization_selection(request, chosen, current_ids or ()),
    )


def notify_organizations_added(
    request: Request, application: ApiApplication, selection: OrganizationSelection | None
) -> None:
    if selection is None or not selection.added:
        return
    user = require_user(request)
    capture_security_activity(
        account=user,
        type="token-organizations-added",
        actor=user,
        ip_address=request.META["REMOTE_ADDR"],
        context={
            "token_label": f'The application "{application.name}"',
            "organizations": get_organization_names(user.id, selection.added),
        },
    )
