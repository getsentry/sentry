from __future__ import annotations

from typing import Any, Literal

from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationMemberEndpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.serializers import serialize
from sentry.api.serializers.models.organization_member import OrganizationMemberWithTeamsSerializer
from sentry.core.endpoints.organization_member_index import OrganizationMemberRequestSerializer
from sentry.core.endpoints.organization_member_utils import (
    TeamAssignment,
    get_allowed_org_roles,
    save_team_assignments,
)
from sentry.exceptions import UnableToAcceptMemberInvitationException
from sentry.models.organization import Organization
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.roles import organization_roles
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.utils.audit import get_api_key_for_audit_log


class _AuthenticatedRequest(Request):
    user: User


class ApproveInviteRequestSerializer(serializers.Serializer[dict[str, Any]]):
    approve = serializers.BooleanField(required=True, write_only=True)

    def validate_approve(self, approve: bool) -> bool:
        request = self.context["request"]
        member = self.context["member"]
        allowed_roles = self.context["allowed_roles"]

        try:
            member.validate_invitation(request.user, allowed_roles)
        except UnableToAcceptMemberInvitationException as err:
            raise serializers.ValidationError(str(err))

        return approve


class InviteRequestPermissions(OrganizationPermission):
    scope_map = {
        "GET": [
            "member:read",
            "member:write",
            "member:admin",
            "membership:read",
            "member_directory:read",
        ],
        "PUT": ["member:write", "member:admin", "membership:write"],
        "DELETE": ["member:write", "member:admin", "membership:write"],
    }


@cell_silo_endpoint
class OrganizationInviteRequestDetailsEndpoint(OrganizationMemberEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (InviteRequestPermissions,)

    def _get_member(
        self,
        request_user: User | RpcUser,
        organization: Organization,
        member_id: int | Literal["me"],
        invite_status: InviteStatus | None = None,
    ) -> OrganizationMember:
        if member_id == "me":  # not supported for invites!
            raise OrganizationMember.DoesNotExist()
        try:
            return OrganizationMember.objects.get_member_invite_query(member_id).get(
                organization=organization
            )
        except ValueError:
            raise OrganizationMember.DoesNotExist()

    def get(
        self,
        request: Request,
        organization: Organization,
        member: OrganizationMember,
    ) -> Response:
        return Response(
            serialize(member, serializer=OrganizationMemberWithTeamsSerializer()),
            status=status.HTTP_200_OK,
        )

    def put(
        self,
        request: _AuthenticatedRequest,
        organization: Organization,
        member: OrganizationMember,
    ) -> Response:
        """
        Update an invite request to Organization
        ````````````````````````````````````````

        Update and/or approve an invite request to an organization.

        :pparam string organization_id_or_slug: the id or slug of the organization the member will belong to
        :param string member_id: the member ID
        :param boolean approve: allows the member to be invited
        :param string role: the suggested role of the new member
        :param string orgRole: the suggested org-role of the new member
        :param array teams: the teams which the member should belong to.
        :param array teamRoles: the teams and team-roles assigned to the member
        :auth: required
        """

        allowed_roles = get_allowed_org_roles(request, organization, creating_org_invite=True)

        # Integration tokens are not associated with an OrganizationMember, so
        # get_allowed_org_roles cannot resolve their invitable roles. Mirror the
        # POST handler in OrganizationMemberIndexEndpoint and restrict them to
        # the member role.
        if not allowed_roles and request.access.is_integration_token:
            allowed_roles = [organization_roles.get("member")]

        serializer = OrganizationMemberRequestSerializer(
            data=request.data,
            context={
                "organization": organization,
                "allowed_roles": allowed_roles,
            },
            partial=True,
        )

        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        result = serializer.validated_data
        team_assignments: tuple[TeamAssignment, ...] | None = result.get("teamRoles")

        assigned_org_role = result.get("orgRole") or result.get("role")
        if assigned_org_role:
            # Check approval against the proposed role before saving it.
            member.role = assigned_org_role

        approve = False
        if "approve" in request.data:
            allowed_roles = get_allowed_org_roles(request, organization)

            approve_serializer = ApproveInviteRequestSerializer(
                data=request.data,
                context={
                    "request": request,
                    "organization": organization,
                    "member": member,
                    "allowed_roles": allowed_roles,
                },
            )

            if not approve_serializer.is_valid():
                return Response(approve_serializer.errors, status=status.HTTP_400_BAD_REQUEST)

            approve = approve_serializer.validated_data["approve"]

        if assigned_org_role:
            member.save()

        # Do not set team-roles when inviting members
        if "teamRoles" in result or "teams" in result:
            teams = (
                [assignment.team for assignment in team_assignments]
                if team_assignments
                else result.get("teams")
            )
            save_team_assignments(member, teams)

        if approve and not member.invite_approved:
            api_key = get_api_key_for_audit_log(request)
            member.approve_member_invitation(
                request.user,
                api_key,
                request.META["REMOTE_ADDR"],
                result.get("referrer"),
            )

        return Response(
            serialize(member, serializer=OrganizationMemberWithTeamsSerializer()),
            status=status.HTTP_200_OK,
        )

    def delete(
        self,
        request: _AuthenticatedRequest,
        organization: Organization,
        member: OrganizationMember,
    ) -> Response:
        """
        Delete an invite request to Organization
        ````````````````````````````````````````

        Delete an invite request to an organization.

        :pparam string organization_id_or_slug: the id or slug of the organization the member would belong to
        :param string member_id: the member ID

        :auth: required
        """

        api_key = get_api_key_for_audit_log(request)
        member.reject_member_invitation(request.user, api_key, request.META["REMOTE_ADDR"])

        return Response(status=status.HTTP_204_NO_CONTENT)
