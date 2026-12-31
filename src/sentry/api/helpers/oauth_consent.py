from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, TypedDict

from django.conf import settings
from django.db import IntegrityError, router, transaction

from sentry.api.helpers.token_organization_selection import (
    OrganizationSelection,
    are_token_organizations_enabled,
    get_organization_names,
    lock_added_memberships,
    save_authorization_organizations,
)
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apidevicecode import ApiDeviceCode
from sentry.models.apigrant import ApiGrant
from sentry.models.apisetupcode import ApiSetupCode
from sentry.models.apitoken import ApiToken
from sentry.security.utils import capture_security_activity
from sentry.users.models.user import User
from sentry.users.services.user.service import user_service

OAuthDecision = Literal["approve", "deny"]


class OrganizationSelectionError(Enum):
    REQUIRED = "required"
    INVALID = "invalid"
    NOT_ACCESSIBLE = "not_accessible"


class InvalidOrganizationSelection(Exception):
    def __init__(self, reason: OrganizationSelectionError) -> None:
        self.reason = reason
        self.public_message = {
            OrganizationSelectionError.REQUIRED: "Please select an organization.",
            OrganizationSelectionError.INVALID: "Invalid organization selection.",
            OrganizationSelectionError.NOT_ACCESSIBLE: "You don't have access to the selected organization.",
        }[reason]
        super().__init__(self.public_message)


def get_permission_descriptions(scopes: Sequence[str]) -> list[str]:
    """Describe each requested scope group once, in configured display order."""
    permissions = []
    pending_scopes = set(scopes)
    for scope_set in settings.SENTRY_SCOPE_SETS:
        matched = [description for scope, description in scope_set if scope in pending_scopes]
        if matched:
            permissions.append(matched[0])
            pending_scopes.difference_update(scope for scope, _ in scope_set)

    if pending_scopes:
        raise NotImplementedError(f"{pending_scopes} scopes did not have descriptions")

    return permissions


class OAuthPermissionGroup(TypedDict):
    """One consent row: a stable resource ID, its label, and requested scopes.

    Actions summarize access for display; they do not expand token scopes.
    Descriptions explain capabilities that actions alone cannot convey.
    Access descriptions define each supported action, including unrequested
    actions, so clients can explain access levels and identify inapplicable ones.
    """

    resource: str
    label: str
    scopes: list[str]
    actions: list[str]
    description: str | None
    accessDescriptions: dict[str, str]


@dataclass(frozen=True)
class OAuthPermissionResource:
    """Define a consent resource and its scopes in stable display order.

    Special capabilities such as releases have their own row even when their
    scope prefix matches another resource, such as projects.
    """

    resource: str
    label: str
    scopes: tuple[str, ...]
    # Includes supported but unrequested actions so consent can distinguish
    # unavailable access levels from access the application did not request.
    access_descriptions: Mapping[str, str] = field(default_factory=dict)


_PERMISSION_RESOURCES = (
    OAuthPermissionResource(
        "organization",
        "Organization details",
        ("org:read", "org:write", "org:admin"),
        access_descriptions={
            "read": "View organization details and settings.",
            "write": "Create and update organization resources and settings. Some organization resources, such as alert rules, can also be deleted.",
            "admin": "Includes write access and allows deleting the organization and managing API keys, authentication providers, and service accounts.",
        },
    ),
    OAuthPermissionResource(
        "ci",
        "CI workflows",
        ("org:ci",),
    ),
    OAuthPermissionResource(
        "tokens",
        "CI organization auth tokens",
        ("org:tokens",),
    ),
    OAuthPermissionResource(
        "integrations",
        "Organization integrations",
        ("org:integrations",),
        access_descriptions={
            "read": "View organization integrations and repositories.",
            "write": "Install and update organization integrations and manage repositories.",
            "admin": "Remove organization integrations and repositories.",
        },
    ),
    OAuthPermissionResource(
        "installed_integrations",
        "Installed integrations",
        ("integration:read", "integration:write", "integration:admin"),
        access_descriptions={
            "read": "View installed integrations, such as GitHub, Jira, and Slack, and their settings.",
            "write": "Install integrations and update their settings.",
            "admin": "Uninstall integrations.",
        },
    ),
    OAuthPermissionResource(
        "members",
        "Organization members",
        ("member:read", "member:write", "member:admin", "member:invite"),
        access_descriptions={
            "read": "View organization members and their membership details.",
            "write": "Invite members and update their organization membership.",
            "admin": "Includes write access and allows removing organization members.",
            "invite": "Invite organization members.",
        },
    ),
    OAuthPermissionResource(
        "teams",
        "Teams",
        ("team:read", "team:write", "team:admin"),
        access_descriptions={
            "read": "View teams and their membership.",
            "write": "Create and update teams and manage team membership.",
            "admin": "Includes write access and allows deleting teams.",
        },
    ),
    OAuthPermissionResource(
        "member_directory",
        "Member directory",
        ("member_directory:read",),
        access_descriptions={
            "read": "View organization members, including their emails and teams, and pending invite requests.",
        },
    ),
    OAuthPermissionResource(
        "membership",
        "Organization and team membership",
        ("membership:read", "membership:write", "membership:admin", "membership:invite"),
        access_descriptions={
            "read": "View organization members, invites, invite requests, and team access requests.",
            "write": "Invite members, handle invite and team access requests, and manage team membership.",
            "admin": "Change member roles and remove organization members.",
            "invite": "Invite organization members.",
        },
    ),
    OAuthPermissionResource(
        "organization_meta",
        "Organization details (read-only)",
        ("organization_meta:read",),
        access_descriptions={
            "read": "View organization details and settings. Doesn't include members, projects' data, or API keys.",
        },
    ),
    OAuthPermissionResource(
        "projects",
        "Projects",
        ("project:read", "project:write", "project:admin"),
        access_descriptions={
            "read": "View projects and their settings.",
            "write": "Create and update projects. Manage project settings and alert rules, including deleting them.",
            "admin": "Includes write access and allows deleting projects and removing ownership rules.",
        },
    ),
    OAuthPermissionResource(
        "project_meta",
        "Project details",
        ("project_meta:read",),
        access_descriptions={
            "read": "View projects, their details and settings, and their teams. Doesn't include client keys or events.",
        },
    ),
    OAuthPermissionResource(
        "releases",
        "Project releases",
        ("project:releases",),
        access_descriptions={
            "read": "View releases and their files.",
            "write": "Create and update releases and upload release files.",
            "admin": "Delete releases and release files.",
        },
    ),
    OAuthPermissionResource(
        "release_details",
        "Release details",
        ("release:read", "release:write"),
        access_descriptions={
            "read": "View releases, their commits and deploys, and release threshold statuses. Doesn't include release files, source maps, or debug files.",
            "write": "Create, update, and delete releases, set their commits, and create deploys.",
        },
    ),
    OAuthPermissionResource(
        "distribution",
        "App distribution",
        ("project:distribution",),
    ),
    OAuthPermissionResource(
        "events",
        "Events",
        ("event:read", "event:write", "event:admin"),
        access_descriptions={
            "read": "View events, issues, and user feedback.",
            "write": "Update issues, including their status and assignment.",
            "admin": "Includes write access and allows deleting issues and events.",
        },
    ),
    OAuthPermissionResource(
        "alerts",
        "Alerts",
        ("alerts:read", "alerts:write"),
        access_descriptions={
            "read": "View alert rules.",
            "write": "Create, update, and delete alert rules.",
        },
    ),
    OAuthPermissionResource(
        "attachments",
        "Attachments",
        ("attachment:read", "attachment:write"),
        access_descriptions={
            "read": "View and download event and profile attachments.",
            "write": "Delete event attachments.",
        },
    ),
    OAuthPermissionResource(
        "dashboards",
        "Dashboards",
        ("dashboard:read", "dashboard:write"),
        access_descriptions={
            "read": "View dashboards and record visits to them.",
            "write": "Create, update, and delete dashboards.",
        },
    ),
    OAuthPermissionResource(
        "replays",
        "Session replays",
        ("replay:read", "replay:write"),
        access_descriptions={
            "read": "View session replays.",
            "write": "Delete session replays.",
        },
    ),
    OAuthPermissionResource(
        "saved_queries",
        "Saved queries",
        ("saved_query:read", "saved_query:write"),
        access_descriptions={
            "read": "View saved queries in Discover and Explore and issue views, and record visits to them.",
            "write": "Create, update, and delete saved queries.",
        },
    ),
    OAuthPermissionResource(
        "seer",
        "Seer",
        ("seer:read", "seer:write"),
        access_descriptions={
            "read": "View Seer-generated work, including Autofix analysis.",
            "write": "Run and update Seer-generated work, including Autofix analysis.",
        },
    ),
    OAuthPermissionResource(
        "sentry_apps",
        "Custom integrations",
        ("sentry_app:read", "sentry_app:write", "sentry_app:admin", "sentry_app:publish"),
        access_descriptions={
            "read": "View custom integrations and their stats.",
            "write": "Create and update custom integrations, rotate their secrets, and manage their tokens and webhook logs.",
            "admin": "Delete custom integrations.",
            "publish": "Request to publish custom integrations.",
        },
    ),
    OAuthPermissionResource(
        "service_accounts",
        "Service accounts",
        ("service_account:read", "service_account:write"),
        access_descriptions={
            "read": "View service accounts and their project access.",
            "write": "Create, update, and delete service accounts.",
        },
    ),
    OAuthPermissionResource(
        "telemetry",
        "Telemetry",
        ("telemetry:read",),
        access_descriptions={
            "read": "View errors, spans, logs, trace metrics, profiles, release health sessions, and issue occurrences, including user feedback.",
        },
    ),
    OAuthPermissionResource(
        "inbox",
        "Your inbox",
        ("inbox:read", "inbox:write"),
        access_descriptions={
            "read": "View items and activity in your personal inbox.",
            "write": "Archive or unarchive inbox items and mark them as read or unread.",
        },
    ),
    OAuthPermissionResource(
        "user_preferences",
        "Your preferences",
        ("user_preference:read", "user_preference:write"),
        access_descriptions={
            "read": "View your starred dashboards and issue views, recent searches, and dismissed prompts.",
            "write": "Star and unstar dashboards, saved queries, issue views, and Insights segments, and reorder your starred items. Save recent searches and dismiss prompts.",
        },
    ),
    OAuthPermissionResource(
        "read_only_bundle",
        "Read-only bundle",
        ("bundle:read_only",),
    ),
    OAuthPermissionResource(
        "openid",
        "Authentication",
        ("openid",),
    ),
    OAuthPermissionResource(
        "profile",
        "Personal information",
        ("profile",),
    ),
    OAuthPermissionResource(
        "email",
        "Email address",
        ("email",),
    ),
)
# Match the access described by SENTRY_SCOPE_SETS. Full scope keys describe
# special capabilities; suffix keys describe standard access levels.
_PERMISSION_ACTIONS = {
    "read": ("read",),
    "write": ("read", "write"),
    "admin": ("read", "write", "admin"),
    "create": ("read", "create"),
    "delete": ("read", "create", "write", "delete"),
    "invite": ("invite",),
    # Granular write scopes do not imply read.
    "attachment:write": ("write",),
    "dashboard:write": ("write",),
    "inbox:write": ("write",),
    "release:write": ("write",),
    "replay:write": ("write",),
    "saved_query:write": ("write",),
    "service_account:write": ("write",),
    "user_preference:write": ("write",),
    "membership:write": ("write",),
    "membership:admin": ("admin",),
    "integration:write": ("write",),
    "integration:admin": ("admin",),
    "sentry_app:write": ("write",),
    "sentry_app:admin": ("admin",),
    "sentry_app:publish": ("publish",),
    "org:integrations": ("read", "write", "admin"),
    "project:releases": ("read", "write", "admin"),
}


def get_permission_groups(scopes: Sequence[str]) -> list[OAuthPermissionGroup]:
    """Group consent display metadata without changing the requested token scopes."""
    pending = set(scopes)
    groups: list[OAuthPermissionGroup] = []
    for resource in _PERMISSION_RESOURCES:
        matched = [scope for scope in resource.scopes if scope in pending]
        if not matched:
            continue

        actions = list(
            dict.fromkeys(
                action
                for scope in matched
                for action in _PERMISSION_ACTIONS.get(
                    scope, _PERMISSION_ACTIONS.get(scope.partition(":")[2], ())
                )
            )
        )
        groups.append(
            {
                "resource": resource.resource,
                "label": resource.label,
                "scopes": matched,
                "actions": actions,
                "accessDescriptions": dict(resource.access_descriptions),
                "description": " ".join(get_permission_descriptions(matched))
                if not actions or resource.resource == "seer"
                else None,
            }
        )
        pending.difference_update(matched)

    if pending:
        raise NotImplementedError(f"{pending} scopes did not have permission groups")

    return groups


def get_organization_options(
    application: ApiApplication, user_id: int
) -> list[RpcOrganizationMapping]:
    if not application.requires_org_level_access:
        return []

    return user_service.get_organizations(user_id=user_id, only_visible=True)


def resolve_organization(
    application: ApiApplication, user_id: int, selected_organization_id: str | None
) -> int | None:
    """Return the selected organization ID for organization-scoped applications.

    Require a selection, parse its integer ID, and check it against the user's
    currently visible organization memberships. User-scoped applications use
    no organization regardless of the supplied selection.
    """
    if not application.requires_org_level_access:
        return None

    if not selected_organization_id:
        raise InvalidOrganizationSelection(OrganizationSelectionError.REQUIRED)

    try:
        organization_id = int(selected_organization_id)
    except ValueError:
        raise InvalidOrganizationSelection(OrganizationSelectionError.INVALID)

    organizations = get_organization_options(application, user_id)
    if organization_id not in {org.id for org in organizations}:
        raise InvalidOrganizationSelection(OrganizationSelectionError.NOT_ACCESSIBLE)

    return organization_id


def has_existing_consent(application: ApiApplication, user_id: int, scopes: Sequence[str]) -> bool:
    # Organization-scoped consent requires an explicit selection on each request.
    if application.requires_org_level_access:
        return False

    try:
        authorization = ApiAuthorization.objects.get(application=application, user_id=user_id)
    except ApiAuthorization.DoesNotExist:
        return False

    # The user has to choose when they never did, or when nothing they chose is left.
    if are_token_organizations_enabled():
        available_ids = {
            org.id for org in user_service.get_organizations(user_id=user_id, only_visible=True)
        }
        if available_ids.isdisjoint(authorization.organization_ids or ()):
            return False

    return all(authorization.has_scope(scope) for scope in scopes)


def persist_authorization(
    application: ApiApplication,
    user_id: int,
    scopes: Sequence[str],
    organization_id: int | None,
    selection: OrganizationSelection | None = None,
) -> bool:
    """
    Save the user's consent. Returns whether it gave the application access it didn't have:
    a first authorization, or one with new scopes or organizations.
    """
    using = router.db_for_write(ApiAuthorization)
    with outbox_context(transaction.atomic(using), flush=False, drain_soon=True):
        if selection is not None:
            lock_added_memberships(user_id, selection)
        # Catch outside the savepoint so a conflicting insert doesn't prevent the update.
        try:
            with transaction.atomic(using):
                authorization = ApiAuthorization.objects.create(
                    application=application,
                    user_id=user_id,
                    scope_list=list(scopes),
                    organization_id=organization_id,
                    # Without a selection, the caller relies on an earlier choice. If the user
                    # revoked it since, the application must not reach every organization.
                    all_organizations=not are_token_organizations_enabled(),
                )
            gained_access = True
        except IntegrityError:
            # Serialize scope merges so concurrent approvals retain each other's scopes.
            authorization = ApiAuthorization.objects.select_for_update().get(
                application=application, user_id=user_id, organization_id=organization_id
            )
            gained_access = not set(scopes).issubset(authorization.scope_list)
            if scopes:
                authorization.scope_list = list(dict.fromkeys([*authorization.scope_list, *scopes]))
                authorization.save(update_fields=["scope_list"])

        if selection is not None:
            save_authorization_organizations(authorization, selection)
            gained_access = gained_access or bool(selection.added)
    return gained_access


def send_authorization_notice(
    application: ApiApplication,
    user_id: int,
    ip_address: str,
    selection: OrganizationSelection | None = None,
) -> None:
    """Tell the user that an application got access. Call it after the authorization commits."""
    user = User.objects.get(id=user_id)
    added = selection.added if selection is not None else ()
    capture_security_activity(
        account=user,
        type="oauth-application-authorized",
        actor=user,
        ip_address=ip_address,
        context={
            "application": application,
            "organizations": get_organization_names(user_id, added) if added else [],
        },
    )


def revoke_authorization(
    user_id: int, application_id: int, *, scoping_organization_id: int | None
) -> set[int]:
    """
    Remove a user's authorization of an application, its tokens, and the codes that could
    still be exchanged for one. Returns the IDs of the deleted tokens.

    `scoping_organization_id` is the one organization that the authorization is limited to.
    It is None for apps without org-level access, whose authorization covers the whole account.

    Run it in a transaction, so that a failure can't leave some of them behind.
    """
    # Codes go first. Deleting one waits for an exchange that has already deleted it, so the
    # token from that exchange is visible below.
    for model in (ApiGrant, ApiDeviceCode, ApiSetupCode):
        model.objects.filter(
            user_id=user_id, application_id=application_id, organization_id=scoping_organization_id
        ).delete()

    # Wait for an edit that is adding an organization. Its row would otherwise be missed here
    # and stop the authorization from being deleted.
    authorizations = ApiAuthorization.objects.filter(
        user_id=user_id, application_id=application_id, organization_id=scoping_organization_id
    )
    list(authorizations.select_for_update().values_list("id"))
    authorizations.delete()

    deleted = set()
    for token in ApiToken.objects.filter(
        user_id=user_id,
        application_id=application_id,
        scoping_organization_id=scoping_organization_id,
    ):
        deleted.add(token.id)
        token.delete()

    return deleted
