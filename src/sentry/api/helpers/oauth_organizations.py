"""The organizations a user gives an application when they approve it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rest_framework import serializers
from rest_framework.request import Request

from sentry.api.helpers.oauth_consent import resolve_organization
from sentry.api.helpers.token_organization_selection import (
    OrganizationSelection,
    are_token_organizations_enabled,
    check_organization_selection,
    get_organization_names,
    get_sso_login_urls,
)
from sentry.api.serializers.rest_framework.oauth_consent import ConsentDecision
from sentry.auth.principal import is_organization_allowed, require_user
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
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


@dataclass(frozen=True)
class OrganizationOption:
    """An organization the user can give an application access to."""

    organization: RpcOrganizationMapping
    # Where to complete SSO before choosing the organization. None when nothing is left to do.
    sso_login_url: str | None


@dataclass(frozen=True, eq=False)
class ApplicationOrganizationOptions:
    options: Sequence[OrganizationOption]
    # What the user chose before. None when they haven't chosen yet.
    selected_ids: Sequence[int] | None


def _get_organization_options(request: Request) -> list[OrganizationOption]:
    organizations = [
        org
        for org in user_service.get_organizations(
            user_id=require_user(request).id, only_visible=True
        )
        if is_organization_allowed(request, org.id)
    ]
    login_urls = get_sso_login_urls(request, {org.id for org in organizations})
    return [
        OrganizationOption(organization=org, sso_login_url=login_urls[org.id])
        for org in sorted(organizations, key=lambda org: org.name.lower())
    ]


def get_application_organization_options(
    request: Request, application: ApiApplication
) -> ApplicationOrganizationOptions | None:
    """What the user can choose from, or None while choosing is off."""
    if not are_token_organizations_enabled():
        return None

    options = _get_organization_options(request)
    selected_ids = None
    if not application.requires_org_level_access:
        authorization = ApiAuthorization.objects.get_or_none(
            application=application, user_id=require_user(request).id, organization_id=None
        )
        if authorization is not None:
            selected_ids = authorization.organization_ids
    if selected_ids is not None:
        # One that is being deleted is still in the list, but can't be approved again.
        available_ids = {option.organization.id for option in options}
        selected_ids = [org_id for org_id in selected_ids if org_id in available_ids]
    return ApplicationOrganizationOptions(options=options, selected_ids=selected_ids)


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
