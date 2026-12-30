from __future__ import annotations

from typing import Literal, TypedDict

from django.db import router, transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import ValidationError

from sentry import audit_log, features, quotas, ratelimits, roles
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationMemberEndpoint
from sentry.api.serializers import serialize
from sentry.api.serializers.models.organization_member import OrganizationMemberWithRolesSerializer
from sentry.api.serializers.models.organization_member.response import OrganizationMemberResponse
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_TOO_MANY_REQUESTS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.organization_examples import OrganizationExamples
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
)
from sentry.auth.access import has_member_scope
from sentry.auth.principal import has_user, require_user
from sentry.auth.services.auth import auth_service
from sentry.auth.superuser import is_active_superuser
from sentry.core.endpoints.organization_member_index import (
    OrganizationMemberRequestSerializer,
    TeamAssignmentsField,
)
from sentry.core.endpoints.organization_member_utils import (
    ROLE_CHOICES,
    RelaxedMemberPermission,
    TeamAssignment,
    TeamAssignmentDiff,
    get_allowed_org_roles,
    save_team_assignments,
)
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.models.organization import Organization
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.project import Project
from sentry.roles import organization_roles, team_roles
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user_option import user_option_service
from sentry.utils import metrics

ERR_INSUFFICIENT_ROLE = "You cannot remove a member who has more access than you."
ERR_INSUFFICIENT_SCOPE = "You are missing the member:admin scope."
ERR_MEMBER_INVITE = "You cannot modify invitations sent by someone else."
ERR_EDIT_WHEN_REINVITING = (
    "You cannot modify member details when resending an invitation. Separate requests are required."
)
ERR_ONLY_OWNER = "You cannot remove the only remaining owner of the organization."
ERR_ONLY_OWNER_OR_MANAGER = (
    "You cannot remove the only remaining owner or manager of the organization."
)
ERR_UNINVITABLE = "You cannot send an invitation to a user who is already a full member."
ERR_EXPIRED = "You cannot resend an expired invitation without regenerating the token."
ERR_RATE_LIMITED = "You are being rate limited for too many invitations."

_team_roles_description = """
Configures the team role of the member. The two roles are:
- `contributor` - Can view and act on issues. Depending on organization settings, they can also add team members.
- `admin` - Has full management access to their team's membership and projects.
```json
{
    "teamRoles": [
        {
            "teamSlug": "ancient-gabelers",
            "role": "admin"
        },
        {
            "teamSlug": "powerful-abolitionist",
            "role": "contributor"
        }
    ]
}
```
"""


@sentry_schema_serializer(
    omit_from_public_schema={
        "email": "Validated as it is for an invite, but an update never changes a member's email.",
        "role": "The deprecated spelling of `orgRole`, still read when `orgRole` is absent.",
        "teams": (
            "The deprecated slug-only form of `teamRoles`, still read when `teamRoles` is absent."
        ),
        "sendInvite": "Read only when adding a member; an update ignores it.",
        "referrer": "Only used to attribute new invitations; updates ignore it.",
        "reinvite": (
            "Resends a pending invitation for Sentry's members page, and cannot be combined "
            "with a role change."
        ),
        "regenerate": (
            "Reissues the token of an invitation resent with `reinvite`, for Sentry's members page."
        ),
    }
)
class UpdateOrgMemberRolesSerializer(OrganizationMemberRequestSerializer):
    referrer = serializers.CharField(read_only=True)
    # Redeclared for the update's own wording, and without the invite's default role: a partial
    # update applies no defaults.
    orgRole = serializers.ChoiceField(
        help_text="The organization role of the member. The options are:",
        choices=ROLE_CHOICES,
        required=False,
    )
    teamRoles = TeamAssignmentsField(
        help_text=_team_roles_description,
        required=False,
    )


class OrganizationMemberDetailsQuerySerializer(serializers.Serializer):
    demo_label = serializers.CharField(
        default="",
        allow_blank=True,
        trim_whitespace=False,
        help_text="Echoed back in the X-Demo-Label response header.",
    )


class _RoleErrorResponse(TypedDict):
    role: str


@extend_schema(tags=["Organizations"])
@cell_silo_endpoint
class OrganizationMemberDetailsEndpoint(OrganizationMemberEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    project_scope = {"GET": "org-metadata"}
    idempotent_methods = frozenset()
    owner = ApiOwner.FOUNDATIONS
    permission_classes = (RelaxedMemberPermission,)

    def _get_member(
        self,
        request_user: User | RpcUser,
        organization: Organization,
        member_id: int | Literal["me"],
        invite_status: InviteStatus | None = None,
    ) -> OrganizationMember:
        try:
            return super()._get_member(
                request_user, organization, member_id, invite_status=InviteStatus.APPROVED
            )
        except ValueError:
            raise OrganizationMember.DoesNotExist()

    @extend_schema(
        operation_id="getOrganizationMember",
        summary="Retrieve an Organization Member",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the organization member."),
            OrganizationMemberDetailsQuerySerializer,
        ],
        responses={
            200: OrganizationMemberWithRolesSerializer,  # The Sentry response serializer
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationExamples.UPDATE_ORG_MEMBER,
    )
    def get(
        self,
        request: Request,
        organization: Organization,
        member: OrganizationMember,
    ) -> Response[OrganizationMemberResponse]:
        """
        Retrieve an organization member's details.

        Response will be a pending invite if it has been approved by organization owners or managers but is waiting to be accepted by the invitee.
        """
        query_serializer = OrganizationMemberDetailsQuerySerializer(data=request.GET)
        query_serializer.is_valid(raise_exception=True)

        allowed_roles = get_allowed_org_roles(request, organization, member)
        body: OrganizationMemberResponse = serialize(
            member,
            request.user,
            OrganizationMemberWithRolesSerializer(allowed_roles),
        )
        response = Response(body)
        response["X-Demo-Label"] = query_serializer.validated_data["demo_label"]
        return response

    @extend_schema(
        operation_id="updateOrganizationMember",
        summary="Update an Organization Member's Roles",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to update."),
        ],
        request=UpdateOrgMemberRolesSerializer,
        responses={
            200: OrganizationMemberWithRolesSerializer,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            429: RESPONSE_TOO_MANY_REQUESTS,
        },
        examples=OrganizationExamples.UPDATE_ORG_MEMBER,
    )
    def put(
        self,
        request: Request,
        organization: Organization,
        member: OrganizationMember,
    ) -> (
        Response[OrganizationMemberResponse]
        | Response[None]
        | Response[DetailResponse]
        | Response[_RoleErrorResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Update a member's [organization-level](https://docs.sentry.io/organization/membership/#organization-level-roles) and [team-level](https://docs.sentry.io/organization/membership/#team-level-roles) roles.

        Note that for changing organization-roles, this endpoint is restricted to
        [user auth tokens](https://docs.sentry.io/account/auth-tokens/#user-auth-tokens).
        Additionally, both the original and desired organization role must have
        the same or lower permissions than the role of the organization user making the request

        For example, an organization Manager may change someone's role from
        Member to Manager, but not to Owner.
        """
        if not request.user.is_authenticated:
            return Response(status=status.HTTP_400_BAD_REQUEST)
        request_user = require_user(request)

        allowed_roles = get_allowed_org_roles(request, organization)
        serializer = UpdateOrgMemberRolesSerializer(
            data=request.data,
            partial=True,
            context={
                "organization": organization,
                "allowed_roles": allowed_roles,
            },
        )

        if not serializer.is_valid():
            raise ValidationError(serializer.errors)

        auth_provider = auth_service.get_auth_provider(organization_id=organization.id)

        result = serializer.validated_data
        team_assignments: tuple[TeamAssignment, ...] | None = result.get("teamRoles")

        if getattr(member.flags, "partnership:restricted"):
            return Response(
                {
                    "detail": "This member is managed by an active partnership and cannot be modified until the end of the partnership."
                },
                status=403,
            )

        is_member = not has_member_scope(request.access, "member:admin") and (
            has_member_scope(request.access, "member:invite")
        )
        members_can_invite = not organization.flags.disable_member_invite
        # Members can only resend invites
        is_reinvite_request_only = set(result.keys()).issubset({"reinvite", "regenerate"})
        # Members can only resend invites that they sent
        is_invite_from_user = member.inviter_id == request_user.id

        if is_member:
            if not (members_can_invite and member.is_pending and is_reinvite_request_only):
                raise PermissionDenied
            if not is_invite_from_user:
                return Response({"detail": ERR_MEMBER_INVITE}, status=403)

        # XXX(dcramer): if/when this expands beyond reinvite we need to check
        # access level
        if result.get("reinvite"):
            if not is_reinvite_request_only:
                return Response({"detail": ERR_EDIT_WHEN_REINVITING}, status=403)
            if member.is_pending:
                assert member.email is not None
                if ratelimits.for_organization_member_invite(
                    organization=organization,
                    email=member.email,
                    user=request_user,
                    auth=request.auth,
                ):
                    metrics.incr(
                        "member-invite.attempt",
                        instance="rate_limited",
                        skip_internal=True,
                        sample_rate=1.0,
                    )
                    return Response({"detail": ERR_RATE_LIMITED}, status=429)

                if result.get("regenerate"):
                    if has_member_scope(request.access, "member:admin"):
                        with transaction.atomic(router.db_for_write(OrganizationMember)):
                            member.regenerate_token()
                            member.save()
                    else:
                        return Response({"detail": ERR_INSUFFICIENT_SCOPE}, status=400)
                if member.token_expired:
                    return Response({"detail": ERR_EXPIRED}, status=400)
                member.send_invite_email()
            elif auth_provider and not getattr(member.flags, "sso:linked"):
                member.send_sso_link_email(request_user.email, auth_provider)
            else:
                # TODO(dcramer): proper error message
                return Response({"detail": ERR_UNINVITABLE}, status=400)

            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=member.id,
                target_user_id=member.user_id,
                event=audit_log.get_event_id("MEMBER_REINVITE"),
                data=member.get_audit_log_data(),
            )

            reinvite_body: OrganizationMemberResponse = serialize(
                member,
                request.user,
                OrganizationMemberWithRolesSerializer(allowed_roles=allowed_roles),
            )
            return Response(reinvite_body)

        assigned_org_role = result.get("orgRole") or result.get("role")

        team_roles: tuple[TeamAssignment, ...] | None = None
        teams = None
        if team_assignments is not None:
            # If orgs do not have the flag, we'll set their team-roles to None
            team_roles = (
                team_assignments
                if features.has("organizations:team-roles", organization)
                else tuple(TeamAssignment(assignment.team, None) for assignment in team_assignments)
            )
        elif "teams" in result:
            teams = result.get("teams")

        if teams or team_roles or (teams is None and team_roles is None and member.get_teams()):
            new_role = assigned_org_role if assigned_org_role else member.role
            if not organization_roles.get(new_role).is_team_roles_allowed:
                return Response(
                    {
                        "detail": f"The user with a '{new_role}' role cannot have team-level permissions."
                    },
                    status=400,
                )

        is_update_org_role = assigned_org_role and assigned_org_role != member.role

        if is_update_org_role:
            # TODO(adas): Reenable idp lockout once all scim role bugs are resolved.

            allowed_role_ids = {r.id for r in allowed_roles}

            # A user cannot promote others above themselves
            if assigned_org_role not in allowed_role_ids:
                return Response(
                    {"role": "You do not have permission to assign the given role."}, status=403
                )

            # A user cannot demote a superior
            if member.role not in allowed_role_ids:
                return Response(
                    {"role": "You do not have permission to assign a role to the given user."},
                    status=403,
                )

            if member.user_id == request_user.id and (assigned_org_role != member.role):
                return Response({"detail": "You cannot make changes to your own role."}, status=400)

            if (
                features.has("organizations:team-roles", organization)
                and organization_roles.get(assigned_org_role).is_retired
                and assigned_org_role != member.role
            ):
                message = (
                    f"The role '{assigned_org_role}' is deprecated and may no longer be assigned."
                )
                return Response({"detail": message}, status=400)

        # Set the team-role before org-role. If the org-role has elevated permissions
        # on the teams, the team-roles can be overwritten later
        if team_roles is not None:
            diff = save_team_assignments(member, None, team_roles)
        elif "teams" in result:
            diff = save_team_assignments(member, teams)
        else:
            diff = TeamAssignmentDiff([], [])

        for change in diff.added:
            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=change.omt_id,
                target_user_id=member.user_id,
                event=audit_log.get_event_id("MEMBER_JOIN_TEAM"),
                data={"email": member.get_email(), "team_slug": change.team.slug},
            )
        for change in diff.removed:
            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=change.omt_id,
                target_user_id=member.user_id,
                event=audit_log.get_event_id("MEMBER_LEAVE_TEAM"),
                data={"email": member.get_email(), "team_slug": change.team.slug},
            )

        if is_update_org_role:
            previous_role = member.role
            self._change_org_role(member, assigned_org_role)

            # Run any Subscription logic that needs to happen when a role is changed.
            quotas.backend.on_role_change(
                organization=organization,
                organization_member=member,
                previous_role=previous_role,
                new_role=assigned_org_role,
            )

        self.create_audit_entry(
            request=request,
            organization=organization,
            target_object=member.id,
            target_user_id=member.user_id,
            event=audit_log.get_event_id("MEMBER_EDIT"),
            data=member.get_audit_log_data(),
        )

        body: OrganizationMemberResponse = serialize(
            member,
            request.user,
            OrganizationMemberWithRolesSerializer(allowed_roles=allowed_roles),
        )
        return Response(body)

    @staticmethod
    def _change_org_role(member: OrganizationMember, role: str) -> None:
        new_minimum_team_role = roles.get_minimum_team_role(role)
        lesser_team_roles = [
            r.id for r in team_roles.get_all() if r.priority <= new_minimum_team_role.priority
        ]

        with transaction.atomic(router.db_for_write(OrganizationMemberTeam)):
            # If the member has any existing team roles that are less than or equal
            # to their new minimum role, overwrite the redundant team roles with
            # null. We do this because such a team role would be effectively
            # invisible in the UI, and would be surprising if it were left behind
            # after the user's org role is lowered again.
            omts: list[OrganizationMemberTeam] = []
            for omt in OrganizationMemberTeam.objects.filter(
                organizationmember=member, role__in=lesser_team_roles
            ):
                omt.role = None
                omts.append(omt)
            OrganizationMemberTeam.objects.bulk_update(omts, fields=["role"])
            omt_update_count = len(omts)
            # Control reads the owner role, so changes to or from owner replicate right away.
            top_dog = organization_roles.get_top_dog().id
            owner_change = member.role != role and top_dog in (member.role, role)
            member.role = role
            with outbox_context(
                transaction.atomic(router.db_for_write(OrganizationMember)),
                flush=True if owner_change else None,
            ):
                member.save()
        if omt_update_count > 0:
            metrics.incr(
                "team_roles.update_to_minimum",
                tags={"target_org_role": role, "count": omt_update_count},
            )

    def _handle_deletion_by_member(
        self,
        request: Request,
        organization: Organization,
        member: OrganizationMember,
        acting_member: OrganizationMember,
    ) -> Response[None] | Response[DetailResponse]:
        # Members can only delete invitations
        if not member.is_pending:
            return Response({"detail": ERR_INSUFFICIENT_SCOPE}, status=400)
        # Members can only delete invitations that they sent
        if member.inviter_id != acting_member.user_id:
            return Response({"detail": ERR_MEMBER_INVITE}, status=400)

        audit_data = member.get_audit_log_data()
        member.delete()
        self.create_audit_entry(
            request=request,
            organization=organization,
            target_object=member.id,
            target_user_id=member.user_id,
            event=audit_log.get_event_id("MEMBER_REMOVE"),
            data=audit_data,
        )
        return Response(status=204)

    @extend_schema(
        operation_id="deleteOrganizationMember",
        summary="Delete an Organization Member",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to delete."),
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self,
        request: Request,
        organization: Organization,
        member: OrganizationMember,
    ) -> Response[None] | Response[DetailResponse]:
        """
        Remove an organization member.
        """
        # with superuser read write separation, superuser read cannot hit this endpoint
        # so we can keep this as is_active_superuser
        if has_user(request.user) and not is_active_superuser(request):
            try:
                acting_member = OrganizationMember.objects.get(
                    organization=organization, user_id=request.user.id
                )
            except OrganizationMember.DoesNotExist:
                return Response({"detail": ERR_INSUFFICIENT_ROLE}, status=400)
            else:
                if acting_member != member:
                    if not has_member_scope(request.access, "member:admin"):
                        if not organization.flags.disable_member_invite and has_member_scope(
                            request.access, "member:invite"
                        ):
                            return self._handle_deletion_by_member(
                                request, organization, member, acting_member
                            )
                        return Response({"detail": ERR_INSUFFICIENT_SCOPE}, status=400)
                    else:
                        can_manage = roles.can_manage(acting_member.role, member.role)

                        if not can_manage:
                            return Response({"detail": ERR_INSUFFICIENT_ROLE}, status=400)

        # TODO(dcramer): do we even need this check?
        elif not has_member_scope(request.access, "member:admin"):
            return Response({"detail": ERR_INSUFFICIENT_SCOPE}, status=400)

        if member.is_only_member_with_org_write():
            return Response({"detail": ERR_ONLY_OWNER_OR_MANAGER}, status=403)

        if getattr(member.flags, "idp:provisioned"):
            return Response(
                {"detail": "This user is managed through your organization's identity provider."},
                status=403,
            )

        if getattr(member.flags, "partnership:restricted"):
            return Response(
                {
                    "detail": "This member is managed by an active partnership and cannot be modified until the end of the partnership."
                },
                status=403,
            )

        audit_data = member.get_audit_log_data()

        proj_list = list(
            Project.objects.filter(organization=organization).values_list("id", flat=True)
        )

        if member.user_id is None:
            uos = []
        else:
            uos = user_option_service.get_many(
                filter=dict(user_ids=[member.user_id], project_ids=proj_list, key="mail:email")
            )

        with transaction.atomic(router.db_for_write(Project)):
            # Delete instances of `UserOption` that are scoped to the projects within the
            # organization when corresponding member is removed from org

            member.delete()
            transaction.on_commit(
                lambda: user_option_service.delete_options(option_ids=[uo.id for uo in uos]),
                using=router.db_for_write(Project),
            )

        with transaction.atomic(router.db_for_write(OrganizationMember)):
            if member.user_id:
                # Delete any invite requests and pending invites by the deleted member
                existing_invites = OrganizationMember.objects.filter(
                    Q(invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value)
                    | Q(token__isnull=False),
                    inviter_id=member.user_id,
                    organization=organization,
                )
                for om in existing_invites:
                    om.delete()

        self.create_audit_entry(
            request=request,
            organization=organization,
            target_object=member.id,
            target_user_id=member.user_id,
            event=audit_log.get_event_id("MEMBER_REMOVE"),
            data=audit_data,
        )

        return Response(status=204)
