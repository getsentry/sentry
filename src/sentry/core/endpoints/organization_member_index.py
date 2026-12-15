from typing import Any, TypedDict

from django.conf import settings
from django.db import router, transaction
from django.db.models import Exists, F, OuterRef, Q
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_field,
    extend_schema_serializer,
)
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log, features, ratelimits, roles
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.bases.organizationmember import MemberAndStaffPermission
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.organization_member import OrganizationMemberSerializer
from sentry.api.serializers.models.organization_member.response import OrganizationMemberResponse
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_TOO_MANY_REQUESTS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.organization_member_examples import OrganizationMemberExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, OrganizationParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.access import has_member_scope
from sentry.auth.authenticators import available_authenticators
from sentry.auth.principal import require_user
from sentry.core.endpoints.organization_member_utils import (
    ERR_RATE_LIMITED,
    ROLE_CHOICES,
    MemberConflictValidationError,
    TeamAssignment,
    get_allowed_org_roles,
    resolve_active_teams,
    save_team_assignments,
)
from sentry.integrations.models.external_actor import ExternalActor
from sentry.models.organization import Organization
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.models.organizationmemberinvite import OrganizationMemberInvite
from sentry.models.team import Team
from sentry.ratelimits.config import RateLimitConfig
from sentry.roles import organization_roles, team_roles
from sentry.search.utils import tokenize_query
from sentry.signals import member_invited
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.users.api.parsers.email import AllowedEmailField
from sentry.users.services.user.service import user_service
from sentry.utils import metrics


class TeamRoleAssignmentSerializer(serializers.Serializer[dict[str, Any]]):
    teamSlug = serializers.CharField(
        trim_whitespace=False, help_text="The slug of the team to assign the member to."
    )
    role = serializers.ChoiceField(
        choices=[role.id for role in team_roles.get_all()],
        allow_null=True,
        help_text="The team role to assign. Use null for the default team role.",
    )


@extend_schema_field(TeamRoleAssignmentSerializer(many=True))
class TeamAssignmentsField(
    serializers.Field[
        tuple[TeamAssignment, ...], object, list[dict[str, str | None]], tuple[TeamAssignment, ...]
    ]
):
    def to_internal_value(self, data: object) -> tuple[TeamAssignment, ...]:
        # Supplied entries are complete values even when the containing update is partial.
        serializer = TeamRoleAssignmentSerializer(data=data, many=True, context=self.context)
        serializer.is_valid(raise_exception=True)
        entries = serializer.validated_data
        teams = resolve_active_teams(
            self.context["organization"], [entry["teamSlug"] for entry in entries]
        )
        roles_by_slug = {
            entry["teamSlug"]: team_roles.get(entry["role"]) if entry["role"] is not None else None
            for entry in entries
        }
        return tuple(TeamAssignment(team, roles_by_slug[team.slug]) for team in teams)

    def to_representation(self, value: tuple[TeamAssignment, ...]) -> list[dict[str, str | None]]:
        return [
            {
                "teamSlug": assignment.team.slug,
                "role": assignment.role.id if assignment.role else None,
            }
            for assignment in value
        ]


class OrganizationMemberRoleInputSerializer(serializers.Serializer[dict[str, Any]]):
    role = serializers.ChoiceField(
        choices=roles.get_choices(),
        default=organization_roles.get_default().id,
        help_text="Deprecated, use `orgRole`. The organization-level role to assign.",
    )  # deprecated, use orgRole
    orgRole = serializers.ChoiceField(
        choices=ROLE_CHOICES,
        default=organization_roles.get_default().id,
        required=False,
        help_text="The organization-level role of the new member. Roles include:",  # choices will follow in the docs
    )


@extend_schema_serializer(deprecate_fields=["role", "teams"])
class OrganizationMemberRequestSerializer(OrganizationMemberRoleInputSerializer):
    email = AllowedEmailField(
        max_length=75, required=True, help_text="The email address to send the invitation to."
    )
    teams = serializers.ListField(
        child=serializers.CharField(trim_whitespace=False),
        required=False,
        allow_null=False,
        default=list,
        help_text="Deprecated, use `teamRoles`. Slugs of teams to add the member to.",
    )  # deprecated, use teamRoles
    teamRoles = TeamAssignmentsField(
        required=False,
        default=(),
        help_text="""The team and team-roles assigned to the member. Team roles can be either:
        - `contributor` - Can view and act on issues. Depending on organization settings, they can also add team members.
        - `admin` - Has full management access to their team's membership and projects.""",
    )
    sendInvite = serializers.BooleanField(
        required=False,
        default=True,
        write_only=True,
        help_text="Whether or not to send an invite notification through email. Defaults to True.",
    )
    referrer = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        trim_whitespace=False,
        write_only=True,
        help_text="Where the invitation was initiated.",
    )
    reinvite = serializers.BooleanField(
        required=False,
        help_text="Whether or not to re-invite a user who has already been invited to the organization. Defaults to True.",
    )
    regenerate = serializers.BooleanField(
        required=False,
        help_text="Reissue the invite token, invalidating any previously sent invite link.",
    )

    def validate_email(self, email: str) -> str:
        users = user_service.get_many_by_email(
            emails=[email],
            is_active=True,
            organization_id=self.context["organization"].id,
            is_verified=False,
        )
        queryset = OrganizationMember.objects.filter(
            Q(email=email) | Q(user_id__in=[u.id for u in users]),
            organization=self.context["organization"],
        )
        approved_queryset = queryset.filter(invite_status=InviteStatus.APPROVED.value)

        if approved_queryset.exists():
            if approved_queryset.filter(user_id__isnull=True).exists():
                raise MemberConflictValidationError("The user %s has already been invited" % email)
            raise MemberConflictValidationError("The user %s is already a member" % email)

        if not self.context.get("allow_existing_invite_request"):
            if queryset.filter(
                Q(invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value)
                | Q(invite_status=InviteStatus.REQUESTED_TO_JOIN.value)
            ).exists():
                raise MemberConflictValidationError(
                    "There is an existing invite request for %s" % email
                )

        return email

    def validate_role(self, role: str) -> str:
        return self.validate_orgRole(role)

    def validate_orgRole(self, role: str) -> str:
        if role == "billing" and features.has(
            "organizations:invite-billing", self.context["organization"]
        ):
            return role
        role_obj = next((r for r in self.context["allowed_roles"] if r.id == role), None)
        if role_obj is None:
            raise serializers.ValidationError(
                "You do not have permission to set that org-level role"
            )
        if not self.context.get("allow_retired_roles", True) and role_obj.is_retired:
            raise serializers.ValidationError(
                f"The role '{role}' is deprecated and may no longer be assigned."
            )
        return role

    def validate_teams(self, teams: list[str]) -> list[Team]:
        return resolve_active_teams(self.context["organization"], teams)


class _OrganizationErrorResponse(TypedDict):
    organization: str


class _EmailErrorResponse(TypedDict):
    email: str


@cell_silo_endpoint
@extend_schema(tags=["Organizations"])
class OrganizationMemberIndexEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    project_scope = {"GET": "org-metadata"}
    idempotent_methods = frozenset()

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=40, window=1),
                RateLimitCategory.USER: RateLimit(limit=40, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=40, window=1),
            },
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=40, window=1),
                RateLimitCategory.USER: RateLimit(limit=40, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=40, window=1),
            },
        },
    )

    permission_classes = (MemberAndStaffPermission,)
    owner = ApiOwner.FOUNDATIONS

    @extend_schema(
        operation_id="listOrganizationMembers",
        summary="List an Organization's Members",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.MEMBER_QUERY,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListOrganizationMemberResponse", list[OrganizationMemberResponse]
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationMemberExamples.LIST_ORG_MEMBERS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[OrganizationMemberResponse]]:
        """
        List all organization members.

        Response includes pending invites that are approved by organization owners or managers but waiting to be accepted by the invitee.
        """
        queryset = (
            OrganizationMember.objects.filter(
                Q(user_is_active=True, user_id__isnull=False) | Q(user_id__isnull=True),
                organization=organization,
                invite_status=InviteStatus.APPROVED.value,
            )
            .filter(
                ~Exists(
                    OrganizationMemberInvite.objects.filter(organization_member_id=OuterRef("id"))
                )
            )
            .order_by("id")
        )

        query = request.GET.get("query")
        if query:
            tokens = tokenize_query(query)
            for key, value in tokens.items():
                if key == "email":
                    email_user_ids = user_service.get_many_by_email(
                        emails=value, organization_id=organization.id, is_verified=False
                    )
                    queryset = queryset.filter(
                        Q(email__in=value) | Q(user_id__in=[u.id for u in email_user_ids])
                    )

                elif key == "id":
                    ids = [v for v in value if v.isdigit()]
                    queryset = queryset.filter(id__in=ids) if ids else queryset.none()

                elif key == "user.id":
                    user_ids = [v for v in value if v.isdigit()]
                    queryset = (
                        queryset.filter(user_id__in=user_ids) if user_ids else queryset.none()
                    )

                elif key == "scope":
                    queryset = queryset.filter(
                        role__in=[r.id for r in organization.get_roles().with_any_scope(value)]
                    )

                elif key == "role":
                    queryset = queryset.filter(role__in=value)

                elif key == "isInvited":
                    isInvited = "true" in value
                    queryset = queryset.filter(user_id__isnull=isInvited)

                elif key == "ssoLinked":
                    ssoFlag = OrganizationMember.flags["sso:linked"]
                    ssoLinked = "true" in value
                    if ssoLinked:
                        queryset = queryset.filter(flags=F("flags").bitor(ssoFlag))
                    else:
                        queryset = queryset.filter(flags=F("flags").bitand(~ssoFlag))

                elif key == "has2fa":
                    has2fa = "true" in value
                    if has2fa:
                        types = [a.type for a in available_authenticators(ignore_backup=True)]
                        has2fa_user_ids = user_service.get_many_ids(
                            filter=dict(organization_id=organization.id, authenticator_types=types)
                        )
                        queryset = queryset.filter(user_id__in=has2fa_user_ids).distinct()
                    else:
                        has2fa_user_ids = user_service.get_many_ids(
                            filter=dict(organization_id=organization.id, authenticator_types=None)
                        )
                        queryset = queryset.filter(user_id__in=has2fa_user_ids).distinct()
                elif key == "hasExternalUsers":
                    externalactor_user_ids = ExternalActor.objects.filter(
                        organization=organization,
                    ).values_list("user_id", flat=True)

                    hasExternalUsers = "true" in value
                    if hasExternalUsers:
                        queryset = queryset.filter(user_id__in=externalactor_user_ids)
                    else:
                        queryset = queryset.exclude(user_id__in=externalactor_user_ids)
                elif key == "query":
                    value_s = " ".join(value)
                    query_user_ids = user_service.get_many_ids(
                        filter=dict(query=value_s, organization_id=organization.id)
                    )
                    queryset = queryset.filter(
                        Q(user_id__in=query_user_ids) | Q(email__icontains=value_s)
                    )
                else:
                    queryset = queryset.none()

        expand = request.GET.getlist("expand", [])

        return self.paginate(
            request=request,
            queryset=queryset,
            on_results=lambda x: serialize(
                x,
                request.user,
                serializer=OrganizationMemberSerializer(expand=expand),
            ),
            paginator_cls=OffsetPaginator,
        )

    @extend_schema(
        operation_id="addOrganizationMember",
        summary="Add a Member to an Organization",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="referrer",
                type=str,
                description="Source identifier included in the invitation link.",
            ),
        ],
        request=OrganizationMemberRequestSerializer,
        responses={
            201: OrganizationMemberSerializer,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            429: RESPONSE_TOO_MANY_REQUESTS,
        },
        examples=OrganizationMemberExamples.CREATE_ORG_MEMBER,
    )
    def post(
        self, request: Request, organization: Organization
    ) -> (
        Response[OrganizationMemberResponse]
        | Response[DetailResponse]
        | Response[_OrganizationErrorResponse]
        | Response[_EmailErrorResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Add or invite a member to an organization.
        """
        inviter = require_user(request)
        # Skip defaults so an omitted orgRole cannot override a supplied legacy role.
        role_input = OrganizationMemberRoleInputSerializer(data=request.data, partial=True)
        role_input.is_valid(raise_exception=True)
        parsed_roles = role_input.validated_data
        requested_org_role = (
            parsed_roles.get("orgRole")
            or parsed_roles.get("role")
            or organization_roles.get_default().id
        )
        billing_bypass = requested_org_role == "billing" and features.has(
            "organizations:invite-billing", organization
        )
        if not billing_bypass and not features.has(
            "organizations:invite-members", organization, actor=request.user
        ):
            return Response(
                {"organization": "Your organization is not allowed to invite members"}, status=403
            )

        allowed_roles = get_allowed_org_roles(request, organization, creating_org_invite=True)

        # We allow requests from integration tokens to invite new members as the member role only
        if not allowed_roles and request.access.is_integration_token:
            # Error if the assigned role is not a member
            if requested_org_role != "member":
                raise serializers.ValidationError(
                    "Integration tokens are restricted to inviting new members with the member role only."
                )
            allowed_roles = [organization_roles.get("member")]

        serializer = OrganizationMemberRequestSerializer(
            data=request.data,
            context={
                "organization": organization,
                "allowed_roles": allowed_roles,
                "allow_existing_invite_request": True,
                "allow_retired_roles": not features.has("organizations:team-roles", organization),
            },
        )

        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        result = serializer.validated_data
        assigned_org_role = result["orgRole"] if "orgRole" in parsed_roles else result["role"]
        team_assignments: tuple[TeamAssignment, ...] | None = result.get("teamRoles")

        if ratelimits.for_organization_member_invite(
            organization=organization,
            email=result["email"],
            user=inviter,
            auth=request.auth,
        ):
            metrics.incr(
                "member-invite.attempt",
                instance="rate_limited",
                skip_internal=True,
                sample_rate=1.0,
            )
            return Response({"detail": ERR_RATE_LIMITED}, status=429)

        is_member = not has_member_scope(request.access, "member:admin") and (
            has_member_scope(request.access, "member:invite")
        )
        # if Open Team Membership is disabled and Member Invites are enabled, members can only invite members to teams they are in
        members_can_only_invite_to_members_teams = (
            not organization.flags.allow_joinleave and not organization.flags.disable_member_invite
        )
        has_teams = bool(team_assignments or result.get("teams"))

        if is_member and members_can_only_invite_to_members_teams and has_teams:
            requester_teams = set(
                OrganizationMember.objects.filter(
                    organization=organization,
                    user_id=inviter.id,
                    user_is_active=True,
                ).values_list("teams__slug", flat=True)
            )
            team_slugs = {assignment.team.slug for assignment in (team_assignments or [])}
            team_slugs.update(team.slug for team in result.get("teams", []))
            # ensure that the requester is a member of all teams they are trying to assign
            if not requester_teams.issuperset(team_slugs):
                return Response(
                    {"detail": "You cannot assign members to teams you are not a member of."},
                    status=400,
                )

        if has_teams and not organization_roles.get(assigned_org_role).is_team_roles_allowed:
            return Response(
                {
                    "email": f"The user with a '{assigned_org_role}' role cannot have team-level permissions."
                },
                status=400,
            )

        with transaction.atomic(router.db_for_write(OrganizationMember)):
            # remove any invitation requests for this email before inviting
            existing_invite = OrganizationMember.objects.filter(
                Q(invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value)
                | Q(invite_status=InviteStatus.REQUESTED_TO_JOIN.value),
                email=result["email"],
                organization=organization,
            )
            for om in existing_invite:
                om.delete()

            om = OrganizationMember(
                organization=organization,
                email=result["email"],
                role=assigned_org_role,
                inviter_id=inviter.id,
            )

            if settings.SENTRY_ENABLE_INVITES:
                om.token = om.generate_token()
            om.save()

        # Do not set team-roles when inviting members
        if team_assignments is not None or "teams" in result:
            teams = (
                [assignment.team for assignment in team_assignments]
                if team_assignments
                else result.get("teams")
            )
            save_team_assignments(om, teams)

        if settings.SENTRY_ENABLE_INVITES and result.get("sendInvite"):
            referrer = request.query_params.get("referrer")
            om.send_invite_email(referrer)
            member_invited.send_robust(
                member=om, user=inviter, sender=self, referrer=result.get("referrer")
            )

        self.create_audit_entry(
            request=request,
            organization_id=organization.id,
            target_object=om.id,
            data=om.get_audit_log_data(),
            event=(
                audit_log.get_event_id("MEMBER_INVITE")
                if settings.SENTRY_ENABLE_INVITES
                else audit_log.get_event_id("MEMBER_ADD")
            ),
        )

        body: OrganizationMemberResponse = serialize(om)
        return Response(body, status=201)
