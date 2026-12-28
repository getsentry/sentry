"""The organizations a user gives an application when they approve it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rest_framework import serializers
from rest_framework.request import Request

from sentry.api.helpers.oauth_consent import resolve_organization
from sentry.api.helpers.token_organization_grants import (
    OrganizationOption,
    OrganizationSelection,
    are_token_organizations_enabled,
    check_organization_selection,
    get_organization_names,
    get_token_organization_options,
)
from sentry.api.serializers.rest_framework.oauth_consent import ConsentDecision
from sentry.auth.principal import require_user
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiorganizationgrant import get_authorization_grants, get_current_grants
from sentry.security.utils import capture_security_activity


@dataclass(frozen=True)
class ApplicationOrganizations:
    """The organizations a user chose for an application."""

    # Set for an application that only gets one organization. Its tokens are bound to it.
    organization_id: int | None
    # None while choosing is off. A new authorization then covers all of the user's.
    selection: OrganizationSelection | None


@dataclass(frozen=True, eq=False)
class ApplicationOrganizationOptions:
    options: Sequence[OrganizationOption]
    # What the user chose before. None when they haven't chosen yet.
    selected_ids: Sequence[int] | None


def get_application_organization_options(
    request: Request, application: ApiApplication
) -> ApplicationOrganizationOptions | None:
    """What the user can choose from, or None while choosing is off."""
    if not are_token_organizations_enabled():
        return None

    selected_ids = None
    if not application.requires_org_level_access:
        user_id = require_user(request).id
        authorization = ApiAuthorization.objects.get_or_none(
            application=application, user_id=user_id, organization_id=None
        )
        if authorization is not None and not authorization.all_organizations:
            grants = get_current_grants(get_authorization_grants(application.id, user_id, None))
            selected_ids = [grant.organization_id for grant in grants]
    return ApplicationOrganizationOptions(
        options=get_token_organization_options(request), selected_ids=selected_ids
    )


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
    return ApplicationOrganizations(
        organization_id=organization_id,
        selection=check_organization_selection(
            request, chosen, get_authorization_grants(application.id, user_id, organization_id)
        ),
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
            "token_label": f"The application {application.name}",
            "organizations": get_organization_names(user.id, selection.added),
        },
    )
