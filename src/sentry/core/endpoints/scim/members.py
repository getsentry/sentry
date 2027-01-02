from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Annotated, Any, cast

import sentry_sdk
from django.conf import settings
from django.db import router, transaction
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.fields import Field
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log, roles
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organizationmember import OrganizationMemberEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.organization_member import (
    OrganizationMemberSCIMSerializer,
    OrganizationMemberSCIMSerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_SUCCESS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.scim_examples import SCIMExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.auth.providers.saml2.activedirectory.apps import ACTIVE_DIRECTORY_PROVIDER_NAME
from sentry.auth.services.auth import auth_service
from sentry.conf.types.sentry_config import SentryMode
from sentry.core.endpoints.organization_member_index import OrganizationMemberRequestSerializer
from sentry.core.endpoints.organization_member_utils import ROLE_CHOICES
from sentry.models.organization import Organization
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.roles import organization_roles
from sentry.signals import member_invited
from sentry.tasks.scim.privilege_sync import SUPERUSER_WRITE_PERMISSION
from sentry.users.services.user.service import user_service
from sentry.utils import json, metrics
from sentry.utils.cursors import SCIMCursor

from .constants import (
    SCIM_400_INVALID_ORGROLE,
    SCIM_400_INVALID_PATCH,
    SCIM_409_USER_EXISTS,
    SCIM_IGNORED_USER_ATTRIBUTES,
    SCIM_SCHEMA_ENTERPRISE_USER,
    SCIM_SCHEMA_USER,
    MemberPatchOps,
)
from .utils import (
    OrganizationSCIMMemberPermission,
    SCIMApiError,
    SCIMEndpoint,
    SCIMListBaseResponse,
    SCIMQueryParamSerializer,
)

ERR_ONLY_OWNER = "You cannot remove the only remaining owner of the organization."


@extend_schema_field(OpenApiTypes.ANY)  # union field types are kind of hard, leaving Any for now.
class OperationValue(Field[object, object, object, object]):
    """
    A SCIM PATCH operation value. Its type depends on the attribute being changed,
    so it is checked together with the operation's path.
    """

    def to_representation(self, value: object) -> object:
        return value

    def to_internal_value(self, data: object) -> object:
        return data


class SCIMPatchOperationSerializer(serializers.Serializer):
    op = serializers.CharField(required=True)
    value = OperationValue()
    path = serializers.CharField(required=False)

    def validate_op(self, value: str) -> str:
        value = value.lower()
        if value in (MemberPatchOps.ADD, MemberPatchOps.REPLACE):
            return value
        raise serializers.ValidationError(f'"{value}" is not a valid choice')


class SCIMPatchRequestSerializer(serializers.Serializer):
    # we don't actually use "schemas" for anything atm but its part of the spec
    schemas = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="SCIM schema URIs identifying the request format. Must be the PatchOp schema.",
    )
    Operations = serializers.ListField(
        child=SCIMPatchOperationSerializer(),
        required=True,
        source="operations",
        max_length=100,
        help_text="""A list of operations to perform. Currently, the only operation with an effect is
setting a member's `active` attribute to false, after which the member will be permanently deleted.
Changes to other standard SCIM user attributes are accepted and ignored.
```json
{
    "Operations": [{
        "op": "replace",
        "path": "active",
        "value": False
    }]
}
```
""",
    )


def _scim_member_serializer_with_expansion(
    organization: Organization,
) -> OrganizationMemberSCIMSerializer:
    """
    For our Azure SCIM integration, we don't want to return the `active`
    flag since we don't support soft deletes. Other integrations don't
    care about this and rely on the behavior of setting "active" to false
    to delete a member.
    """
    auth_provider = auth_service.get_auth_provider(organization_id=organization.id)
    expand = ["active"]

    if auth_provider and auth_provider.provider == ACTIVE_DIRECTORY_PROVIDER_NAME:
        expand = []
    return OrganizationMemberSCIMSerializer(expand=expand)


def resolve_maybe_bool_value(value: object) -> bool | None:
    if isinstance(value, str):
        value = value.lower()
        # Some IdP vendors such as Azure send boolean values as actual strings.
        if value == "true":
            return True
        elif value == "false":
            return False
    if isinstance(value, bool):
        return value
    return None


def _get_user_attribute(path: str) -> str | None:
    """
    Returns the lowercased top-level attribute that a SCIM path refers to, such as `emails`
    for `emails[type eq "work"].value`, or None for the enterprise user extension.
    """
    path = path.strip().lower()
    if path.startswith(SCIM_SCHEMA_ENTERPRISE_USER.lower()):
        return None
    path = path.removeprefix(f"{SCIM_SCHEMA_USER.lower()}:")
    return re.split(r"[.\[]", path, maxsplit=1)[0]


def _get_requested_active(operation: dict[str, object]) -> bool | None:
    """
    Returns the value that a PATCH operation sets `active` to, or None if it only changes
    attributes that Sentry ignores. Raises if the operation isn't valid.
    """
    path = operation.get("path")
    value = operation.get("value")
    if path:
        # how most idps set active
        changes = {cast(str, path): value}
    elif isinstance(value, dict):
        # how okta sets active
        changes = value
    else:
        raise SCIMApiError(detail=SCIM_400_INVALID_PATCH)

    requested_active = None
    for attribute_path, attribute_value in changes.items():
        attribute = _get_user_attribute(attribute_path)
        if attribute == "active":
            requested_active = resolve_maybe_bool_value(attribute_value)
            if requested_active is None:
                raise SCIMApiError(detail=SCIM_400_INVALID_PATCH)
        elif attribute is not None and attribute not in SCIM_IGNORED_USER_ATTRIBUTES:
            raise SCIMApiError(detail=SCIM_400_INVALID_PATCH)
    return requested_active


@cell_silo_endpoint
class OrganizationSCIMMemberDetails(SCIMEndpoint, OrganizationMemberEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
        "PATCH": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (OrganizationSCIMMemberPermission,)

    def convert_args(
        self,
        request: Request,
        organization_id_or_slug: int | str | None = None,
        member_id: str = "me",
        *args: Any,
        **kwargs: Any,
    ) -> tuple[Any, Any]:
        try:
            args, kwargs = super().convert_args(
                request, organization_id_or_slug, member_id, *args, **kwargs
            )
            return args, kwargs
        except ResourceDoesNotExist:
            raise SCIMApiError(
                status_code=ResourceDoesNotExist.status_code,
                detail=ResourceDoesNotExist.default_detail,
            )

    def _delete_member(
        self, request: Request, organization: Organization, member: OrganizationMember
    ) -> None:
        audit_data = member.get_audit_log_data()
        user_id = member.user_id
        member_id = member.id
        if member.is_only_owner():
            raise PermissionDenied(detail=ERR_ONLY_OWNER)

        with transaction.atomic(router.db_for_write(OrganizationMember)):
            member.delete()
            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=member_id,
                target_user_id=user_id,
                event=audit_log.get_event_id("MEMBER_REMOVE"),
                data=audit_data,
            )

        # In SaaS mode with the default organization, revoke superuser/staff privileges
        # and any SCIM-managed permissions in addition to removing the membership.
        if (
            settings.SENTRY_MODE == SentryMode.SAAS
            and organization.id == settings.SUPERUSER_ORG_ID
            and user_id is not None
        ):
            user = user_service.get_user(user_id=user_id)
            if user:
                if user.is_superuser or user.is_staff:
                    user_service.update_user(
                        user_id=user.id,
                        attrs={
                            "is_superuser": False,
                            "is_staff": False,
                        },
                    )
                user_service.remove_permission(
                    user_id=user.id, permission=SUPERUSER_WRITE_PERMISSION
                )
                for permission in settings.SENTRY_SCIM_PERMISSION_TEAM_SLUGS:
                    user_service.remove_permission(user_id=user.id, permission=permission)

    @extend_schema(
        operation_id="getOrganizationScimV2User",
        summary="Query an Individual Organization Member",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to query."),
        ],
        request=None,
        responses={
            200: OrganizationMemberSCIMSerializer,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SCIMExamples.QUERY_ORG_MEMBER,
    )
    def get(
        self, request: Request, organization: Organization, member: OrganizationMember
    ) -> Response[OrganizationMemberSCIMSerializerResponse]:
        """
        Query an individual organization member with a SCIM User GET Request.
        - The `name` object will contain fields `firstName` and `lastName` with the values of `N/A`.
        Sentry's SCIM API does not currently support these fields but returns them for compatibility purposes.
        """
        body: OrganizationMemberSCIMSerializerResponse = serialize(
            member,
            serializer=_scim_member_serializer_with_expansion(organization),
        )
        return Response(body)

    @extend_schema(
        operation_id="updateOrganizationScimV2User",
        summary="Update an Organization Member's Attributes",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to update."),
        ],
        request=SCIMPatchRequestSerializer,
        responses={
            204: RESPONSE_SUCCESS,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SCIMExamples.UPDATE_ORG_MEMBER_ATTRIBUTES,
    )
    def patch(
        self, request: Request, organization: Organization, member: OrganizationMember
    ) -> (
        Response[OrganizationMemberSCIMSerializerResponse]
        | Response[None]
        | Response[DetailResponse]
    ):
        """
        Update an organization member's attributes with a SCIM PATCH Request.
        """
        serializer = SCIMPatchRequestSerializer(data=request.data)

        if not serializer.is_valid():
            raise SCIMApiError(detail=json.dumps(serializer.errors))

        result = serializer.validated_data

        if getattr(member.flags, "partnership:restricted"):
            return Response(
                {
                    "detail": "This member is managed by an active partnership and cannot be modified until the end of the partnership."
                },
                status=403,
            )

        # Check every operation before acting on any, since a PATCH applies as a whole.
        requested_active = None
        for operation in result["operations"]:
            operation_active = _get_requested_active(operation)
            if operation_active is not None:
                requested_active = operation_active

        # Members are always active, so only setting active to False has an effect, which
        # deletes the orgmember.
        if requested_active is False:
            self._delete_member(request, organization, member)
            metrics.incr(
                "sentry.scim.member.delete",
                tags={"organization": cast(str, organization)},
            )
            return Response(status=204)

        body: OrganizationMemberSCIMSerializerResponse = serialize(
            member,
            serializer=_scim_member_serializer_with_expansion(organization),
        )
        return Response(body)

    @extend_schema(
        operation_id="deleteOrganizationScimV2User",
        summary="Delete an Organization Member via SCIM",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to delete."),
        ],
        responses={
            204: RESPONSE_SUCCESS,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, organization: Organization, member: OrganizationMember
    ) -> Response[None] | Response[DetailResponse]:
        """
        Delete an organization member with a SCIM User DELETE Request.
        """
        if getattr(member.flags, "partnership:restricted"):
            return Response(
                {
                    "detail": "This member is managed by an active partnership and cannot be modified until the end of the partnership."
                },
                status=403,
            )

        self._delete_member(request, organization, member)
        metrics.incr("sentry.scim.member.delete", tags={"organization": cast(str, organization)})
        return Response(status=204)

    @extend_schema(
        operation_id="replaceOrganizationScimV2User",
        summary="Replace an Organization Member's Attributes",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.member_id("The ID of the member to update."),
        ],
        request=inline_serializer(
            "SCIMMemberReplace", fields={"sentryOrgRole": serializers.CharField()}
        ),
        responses={
            201: OrganizationMemberSCIMSerializer,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SCIMExamples.UPDATE_USER_ROLE,
    )
    def put(
        self, request: Request, organization: Organization, member: OrganizationMember
    ) -> Response[OrganizationMemberSCIMSerializerResponse] | Response[DetailResponse]:
        """
        Update an organization member

        Currently only updates organization role
        """
        # Do not allow modifications on members with the highest priority role
        if member.role == organization_roles.get_top_dog().id:
            # IdPs re-send unchanged users, so only save when something changes.
            if member.flags["idp:role-restricted"] or not member.flags["idp:provisioned"]:
                member.flags["idp:role-restricted"] = False
                member.flags["idp:provisioned"] = True
                member.save()

            context = serialize(
                member, serializer=_scim_member_serializer_with_expansion(organization)
            )
            return Response(context, status=200)

        if getattr(member.flags, "partnership:restricted"):
            return Response(
                {
                    "detail": "This member is managed by an active partnership and cannot be modified until the end of the partnership."
                },
                status=403,
            )

        if request.data.get("sentryOrgRole"):
            # Don't update if the org role is the same
            if (
                member.flags["idp:role-restricted"]
                and member.role.lower() == request.data["sentryOrgRole"].lower()
            ):
                context = serialize(
                    member, serializer=_scim_member_serializer_with_expansion(organization)
                )
                return Response(context, status=200)

            # Update if the org role is changing and lock the role
            requested_role = request.data["sentryOrgRole"].lower()
            idp_role_restricted = True

        # if sentryOrgRole is blank
        else:
            # Don't change the role if the user isn't idp:role-restricted,
            # and they don't have the default role.
            if member.role != organization.default_role and not member.flags["idp:role-restricted"]:
                context = serialize(
                    member, serializer=_scim_member_serializer_with_expansion(organization)
                )
                return Response(context, status=200)

            # Remove role-restricted flag since org role is blank
            idp_role_restricted = False
            requested_role = organization.default_role

        # Allow any role as long as it doesn't have `org:admin` permissions
        allowed_roles = {role.id for role in roles.get_all() if not role.has_scope("org:admin")}
        if requested_role not in allowed_roles:
            raise SCIMApiError(detail=SCIM_400_INVALID_ORGROLE)

        previous_role = member.role
        previous_restriction = member.flags["idp:role-restricted"]
        previous_provisioned = member.flags["idp:provisioned"]
        if member.role != organization_roles.get_top_dog().id:
            member.role = requested_role
        member.flags["idp:role-restricted"] = idp_role_restricted
        member.flags["idp:provisioned"] = True
        if (
            member.role != previous_role
            or idp_role_restricted != previous_restriction
            or not previous_provisioned
        ):
            member.save()

        if previous_role != member.role:
            self.create_audit_entry(
                request=request,
                organization=organization,
                target_object=member.id,
                target_user_id=member.user_id,
                event=audit_log.get_event_id("MEMBER_EDIT"),
                data={"role": member.role, "email": member.get_email()},
            )

        # only update metric if the role changed
        if (
            previous_role != organization.default_role
            or previous_restriction != idp_role_restricted
        ):
            metrics.incr("sentry.scim.member.update_role", tags={"organization": organization.slug})

        context = serialize(
            member,
            serializer=_scim_member_serializer_with_expansion(organization),
        )
        return Response(context, status=200)


class SCIMListMembersResponse(SCIMListBaseResponse):
    Resources: Annotated[
        list[OrganizationMemberSCIMSerializerResponse],
        ApiDescription("Organization members in this page, as SCIM users"),
    ]


@cell_silo_endpoint
class OrganizationSCIMMemberIndex(SCIMEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (OrganizationSCIMMemberPermission,)

    @extend_schema(
        operation_id="listOrganizationScimV2Users",
        summary="List an Organization's SCIM Members",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, SCIMQueryParamSerializer],
        responses={
            200: inline_sentry_response_serializer(
                "SCIMListResponseEnvelopeSCIMMemberIndexResponse", SCIMListMembersResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SCIMExamples.LIST_ORG_MEMBERS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[SCIMListMembersResponse]:
        """
        Returns a paginated list of members bound to a organization with a SCIM Users GET Request.
        """
        # note that SCIM doesn't care about changing results as they're queried

        query_params = self.get_query_parameters(request)

        queryset = OrganizationMember.objects.filter(
            Q(invite_status=InviteStatus.APPROVED.value),
            Q(user_is_active=True, user_id__isnull=False) | Q(user_id__isnull=True),
            organization=organization,
        ).order_by("email", "id")
        if query_params["filter"]:
            filtered_users = user_service.get_many_by_email(
                emails=[query_params["filter"]],
                organization_id=organization.id,
                is_verified=False,
            )
            queryset = queryset.filter(
                Q(email__iexact=query_params["filter"])
                | Q(user_id__in=[u.id for u in filtered_users])
            )  # not including secondary email vals (dups, etc.)

        def data_fn(offset: int, limit: int) -> list[OrganizationMember]:
            return list(queryset[offset : offset + limit])

        def on_results(results: Sequence[OrganizationMember]) -> dict[str, object]:
            serialized = serialize(
                results,
                None,
                _scim_member_serializer_with_expansion(organization),
            )
            return self.list_api_format(serialized, queryset.count(), query_params["start_index"])

        return self.paginate(
            request=request,
            on_results=on_results,
            paginator=GenericOffsetPaginator(data_fn=data_fn),
            default_per_page=query_params["count"],
            queryset=queryset,
            cursor_cls=SCIMCursor,
        )

    @extend_schema(
        operation_id="provisionOrganizationScimV2User",
        summary="Provision a New Organization Member",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=inline_serializer(
            name="SCIMMemberProvision",
            fields={
                "userName": serializers.EmailField(
                    help_text="The SAML field used for email.",
                    required=True,
                ),
                "sentryOrgRole": serializers.ChoiceField(
                    help_text="""The organization role of the member. If unspecified, this will be
                    set to the organization's default role. The options are:""",
                    choices=[role for role in ROLE_CHOICES if role[0] != "owner"],
                    required=False,
                ),
            },
        ),
        responses={
            201: OrganizationMemberSCIMSerializer,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SCIMExamples.PROVISION_NEW_MEMBER,
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[OrganizationMemberSCIMSerializerResponse]:
        """
        Create a new Organization Member via a SCIM Users POST Request.

        Note that this API does not support setting secondary emails.
        """
        update_role = False

        if "sentryOrgRole" in request.data and request.data["sentryOrgRole"]:
            role = request.data["sentryOrgRole"].lower()
            idp_role_restricted = True
            update_role = True
        else:
            role = organization.default_role
            idp_role_restricted = False
        sentry_sdk.set_tag("role_restricted", idp_role_restricted)
        sentry_sdk.set_attribute("role_restricted", idp_role_restricted)

        # Allow any role as long as it doesn't have `org:admin` permissions
        allowed_roles = {role for role in roles.get_all() if not role.has_scope("org:admin")}

        # Check for roles not found
        # TODO: move this to the serializer verification
        if role not in {role.id for role in allowed_roles}:
            sentry_sdk.set_tag("invalid_role_selection", True)
            sentry_sdk.set_attribute("invalid_role_selection", True)
            raise SCIMApiError(detail=SCIM_400_INVALID_ORGROLE)

        sentry_sdk.set_tag("invalid_role_selection", False)
        sentry_sdk.set_attribute("invalid_role_selection", False)
        serializer = OrganizationMemberRequestSerializer(
            data={
                "email": request.data.get("userName"),
                "role": roles.get(role).id,
                "sendInvite": False,
            },
            context={
                "organization": organization,
                "allowed_roles": allowed_roles,
                "allow_existing_invite_request": True,
            },
        )

        if not serializer.is_valid():
            if "email" in serializer.errors and any(
                ("is already a member" in error) for error in serializer.errors["email"]
            ):
                # we include conflict logic in the serializer, check to see if that was
                # our error and if so, return a 409 so the scim IDP knows how to handle.
                # "uniqueness" tells a spec-compliant IdP this is a duplicate so it can
                # fall back from POST to PATCH/PUT against the existing member.
                raise SCIMApiError(
                    detail=SCIM_409_USER_EXISTS, status_code=409, scim_type="uniqueness"
                )
            if "role" in serializer.errors:
                # TODO: Change this to an error pointing to a doc showing the workaround if they
                # tried to provision an org admin
                raise SCIMApiError(detail=SCIM_400_INVALID_ORGROLE)
            raise SCIMApiError(detail=json.dumps(serializer.errors))

        result = serializer.validated_data
        with transaction.atomic(router.db_for_write(OrganizationMember)):
            member_query = OrganizationMember.objects.filter(
                organization=organization, email=result["email"], role=result["role"]
            )

            if member_query.exists():
                member = member_query.get()
                if member.token_expired:
                    member.regenerate_token()
                    member.save()
            else:
                member = OrganizationMember(
                    organization=organization,
                    email=result["email"],
                    role=result["role"],
                    inviter_id=acting_user_id(request.user),
                )

                # TODO: are invite tokens needed for SAML orgs?
                member.flags["idp:provisioned"] = True
                member.flags["idp:role-restricted"] = idp_role_restricted
                if settings.SENTRY_ENABLE_INVITES:
                    member.token = member.generate_token()
                member.save()

        self.create_audit_entry(
            request=request,
            organization_id=organization.id,
            target_object=member.id,
            data=member.get_audit_log_data(),
            event=(
                audit_log.get_event_id("MEMBER_INVITE")
                if settings.SENTRY_ENABLE_INVITES
                else audit_log.get_event_id("MEMBER_ADD")
            ),
        )

        if settings.SENTRY_ENABLE_INVITES and result.get("sendInvite"):
            member.send_invite_email()
            member_invited.send_robust(
                member=member,
                user=request.user,
                sender=self,
                referrer=request.data.get("referrer"),
            )

        metrics.incr(
            "sentry.scim.member.provision",
            tags={"organization": cast(str, organization)},
        )
        if update_role:
            metrics.incr(
                "sentry.scim.member.update_role", tags={"organization": cast(str, organization)}
            )

        body: OrganizationMemberSCIMSerializerResponse = serialize(
            member,
            serializer=_scim_member_serializer_with_expansion(organization),
        )
        return Response(body, status=201)
