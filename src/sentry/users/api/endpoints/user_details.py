import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, NotRequired, TypedDict

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.models import AnonymousUser
from django.db import router, transaction
from django.utils import timezone as django_timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_sdk import capture_exception

from sentry import analytics, audit_log, roles
from sentry.analytics.events.user_removed import UserRemovedEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import UserAuthTokenAuthentication
from sentry.api.base import control_silo_endpoint
from sentry.api.decorators import sudo_required
from sentry.api.exceptions import ResourceDoesNotExist, SsoRequired
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework import CamelSnakeModelSerializer
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.examples.user_examples import UserExamples
from sentry.audit_log.services.log import AuditLogEvent, log_service
from sentry.auth import access
from sentry.auth.elevated_mode import has_elevated_mode
from sentry.auth.principal import require_user
from sentry.auth.staff import is_active_staff
from sentry.auth.superuser import is_active_superuser
from sentry.conf.types.sentry_config import SentryMode
from sentry.constants import LANGUAGES
from sentry.core.endpoints.organization_details import post_org_pending_deletion
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_user
from sentry.models.apitoken import is_api_token_auth
from sentry.models.authidentity import AuthIdentity
from sentry.models.organization import OrganizationStatus
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganizationDeleteState
from sentry.security.utils import capture_security_activity
from sentry.seer import agent_token
from sentry.service_accounts.identity import (
    serialize_service_account_as_detailed_self,
    service_account_id_from_user_id,
    viewer_service_account_id,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.users.api.bases.user import UserAndStaffPermission, UserEndpoint
from sentry.users.api.parsers.display_preference import (
    DEFAULT_HOMEPAGE_CHOICES,
    DEFAULT_ISSUE_EVENT_CHOICES,
    STACKTRACE_ORDER_CHOICES,
    THEME_CHOICES,
    THEME_VARIANT_DARK_CHOICES,
    TIMEZONE_CHOICES,
    DisplayPreferencesData,
    write_display_preferences,
)
from sentry.users.api.serializers.user import (
    DetailedSelfUserSerializer,
    DetailedSelfUserSerializerResponse,
)
from sentry.users.models.user import User
from sentry.users.models.user_option import UserOption
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.serial import serialize_generic_user
from sentry.utils import auth

audit_logger = logging.getLogger("sentry.audit.user")
delete_logger = logging.getLogger("sentry.deletions.api")


@dataclass(frozen=True)
class DeletedAccountInfo:
    """Stand-in for a User row that a hard delete already removed.

    Satisfies `SecurityEmailAccount`, which is all the deletion email needs.
    """

    id: int
    email: str


def user_can_elevate(target_user: User) -> bool:
    if settings.SUPERUSER_ORG_ID is None:
        return False

    try:
        org_member_exists = OrganizationMemberMapping.objects.filter(
            organization_id=settings.SUPERUSER_ORG_ID,
            user=target_user,
        ).exists()
    except Exception:
        # If anything goes wrong, default to not allowing elevation
        return False

    return org_member_exists


def record_user_deactivation(
    *, user: User, actor: User | RpcUser | AnonymousUser, ip_address: str
) -> None:
    deactivation_datetime = django_timezone.now()
    scheduled_deletion_datetime = deactivation_datetime + timedelta(days=30)

    try:
        analytics.record(
            UserRemovedEvent(
                user_id=user.id,
                actor_id=actor.id,
                deletion_request_datetime=deactivation_datetime.isoformat(),
                deletion_datetime=scheduled_deletion_datetime.isoformat(),
            )
        )
    except Exception as e:
        capture_exception(e)

    capture_security_activity(
        account=user,
        type="user.deactivated",
        actor=actor,
        ip_address=ip_address,
        context={
            "deactivation_datetime": deactivation_datetime,
            "scheduled_deletion_datetime": scheduled_deletion_datetime,
        },
        send_email=True,
        current_datetime=deactivation_datetime,
    )


def record_hard_user_deletion(
    *, user_id: int, user_email: str, actor: User | RpcUser | AnonymousUser, ip_address: str
) -> None:
    deletion_datetime = django_timezone.now()

    try:
        analytics.record(
            UserRemovedEvent(
                user_id=user_id,
                actor_id=actor.id,
                deletion_request_datetime=deletion_datetime.isoformat(),
                deletion_datetime=deletion_datetime.isoformat(),
            )
        )
    except Exception as e:
        capture_exception(e)

    # The User was already deleted, so pass a minimal stand-in. This is only used
    # for logging and email template rendering.
    account_info = DeletedAccountInfo(id=user_id, email=user_email)

    capture_security_activity(
        account=account_info,
        type="user.removed",
        actor=actor,
        ip_address=ip_address,
        context={"deletion_datetime": deletion_datetime},
        send_email=True,
        current_datetime=deletion_datetime,
    )


class UserOptionsSerializer(serializers.Serializer[UserOption]):
    language = serializers.ChoiceField(choices=LANGUAGES, required=False)
    stacktraceOrder = serializers.ChoiceField(choices=STACKTRACE_ORDER_CHOICES, required=False)
    timezone = serializers.ChoiceField(choices=TIMEZONE_CHOICES, required=False)
    clock24Hours = serializers.BooleanField(required=False)
    theme = serializers.ChoiceField(choices=THEME_CHOICES, required=False)
    themeVariantDark = serializers.ChoiceField(choices=THEME_VARIANT_DARK_CHOICES, required=False)
    defaultIssueEvent = serializers.ChoiceField(choices=DEFAULT_ISSUE_EVENT_CHOICES, required=False)
    defaultHomepage = serializers.ChoiceField(choices=DEFAULT_HOMEPAGE_CHOICES, required=False)
    prefersIssueDetailsStreamlinedUI = serializers.BooleanField(required=False)


class BaseUserSerializer(CamelSnakeModelSerializer[User]):
    def validate_username(self, value: str) -> str:
        assert isinstance(self.instance, User), "Should be a single record not a sequence"

        if not User.is_username_available(value, exclude_user_id=self.instance.id or 0):
            raise serializers.ValidationError("That username is already in use.")

        return value

    def update(self, instance: User, validated_data: dict[str, Any]) -> User:
        if "isActive" not in validated_data:
            validated_data["isActive"] = instance.is_active
        return super().update(instance, validated_data)


class UserSerializer(BaseUserSerializer):
    class Meta:
        model = User
        fields = ("name", "username")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        field: str
        for field in settings.SENTRY_MANAGED_USER_FIELDS:
            attrs.pop(field, None)

        return super().validate(attrs)


class SuperuserUserSerializer(BaseUserSerializer):
    is_active = serializers.BooleanField()
    is_suspended = serializers.BooleanField(required=False)

    class Meta:
        model = User
        fields = ("name", "username", "is_active", "is_suspended")

    def validate_is_suspended(self, value: bool) -> bool:
        if value and self.instance:
            request = self.context.get("request")
            if request and request.user.id == self.instance.id:
                raise serializers.ValidationError("You cannot suspend your own account.")
            if self.instance.is_sentry_app:
                raise serializers.ValidationError("Cannot suspend Sentry App proxy users.")
        return value

    def update(self, instance: User, validated_data: dict[str, Any]) -> User:
        request = self.context.get("request")
        should_audit = False
        suspension_changed = (
            "is_suspended" in validated_data
            and instance.is_suspended != validated_data["is_suspended"]
        )

        if request:
            privileged_fields = {"is_active", "is_staff", "is_superuser", "is_suspended"}
            changed_fields = {
                field
                for field in privileged_fields
                if field in validated_data and getattr(instance, field) != validated_data[field]
            }
            should_audit = bool(changed_fields)

        if suspension_changed and validated_data["is_suspended"]:
            instance.refresh_session_nonce()

        user = super().update(instance, validated_data)

        if should_audit and request:
            audit_logger.info(
                "user.edit",
                extra={
                    "user_id": user.id,
                    "actor_id": getattr(request.user, "id", None),
                    "ip_address": request.META.get("REMOTE_ADDR"),
                    "form_data": getattr(request, "data", None),
                    "changed_fields": changed_fields,
                },
            )

        if suspension_changed and request:
            capture_security_activity(
                account=user,
                type="user.suspended" if user.is_suspended else "user.unsuspended",
                actor=request.user,
                ip_address=request.META.get("REMOTE_ADDR", ""),
                context={"actor_id": getattr(request.user, "id", None)},
                send_email=False,
            )

        return user


class PrivilegedUserSerializer(SuperuserUserSerializer):
    is_staff = serializers.BooleanField()
    is_superuser = serializers.BooleanField()

    class Meta:
        model = User
        fields = ("name", "username", "is_active", "is_suspended", "is_staff", "is_superuser")


class DeleteUserData(TypedDict):
    """The validated body of a DELETE to this endpoint."""

    organizations: list[str]
    hardDelete: NotRequired[bool]


class DeleteUserSerializer(serializers.Serializer[User]):
    organizations = serializers.ListField(
        child=serializers.CharField(required=False), required=True
    )
    hardDelete = serializers.BooleanField(required=False)


class UserDetailsPermission(UserAndStaffPermission):
    """Lets a user's personal or OAuth application token read that user's own details.

    `GET /api/0/auth/` already returns the same body to any such token. Here,
    `UserPermission` rejected every token, because the endpoint has no `scope_map` and no
    scope fits: every Sentry scope describes an organization resource. As with
    `UserDisplayPreferencesPermission`, a session needs no scope to read its own account,
    so a token acting for the same user doesn't either. `has_object_permission` still
    limits token callers to their own account.

    Agent tokens and Sentry app tokens are still rejected, and writes and deletes keep
    the session-only check.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.method == "GET" and self._is_user_token(request):
            # Mirrors DemoSafePermission, which this early return skips.
            return not (is_demo_user(request.user) and not is_demo_mode_enabled())
        # A service account reads only itself; `convert_args` checks which account.
        if request.method == "GET" and viewer_service_account_id() is not None:
            return True
        return super().has_permission(request, view)

    @staticmethod
    def _is_user_token(request: Request) -> bool:
        return (
            isinstance(request.successful_authenticator, UserAuthTokenAuthentication)
            and is_api_token_auth(request.auth)
            and not agent_token.is_agent_auth(request.auth)
            and not request.user.is_sentry_app
        )


@extend_schema(tags=["Users"])
@control_silo_endpoint
class UserDetailsEndpoint(UserEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.FOUNDATIONS

    permission_classes = (UserDetailsPermission,)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        # Authenticate first so the viewer context names the caller. A service account may
        # GET; `convert_args` checks which account it reads.
        self.perform_authentication(request)
        if request.method == "GET" and viewer_service_account_id() is not None:
            self.requires_user = False
        super().initial(request, *args, **kwargs)

    def convert_args(
        self, request: Request, user_id: int | str | None = None, *args: Any, **kwargs: Any
    ) -> Any:
        service_account_id = None
        if request.method == "GET" and user_id == "me":
            service_account_id = viewer_service_account_id()
        if service_account_id is None:
            try:
                return super().convert_args(request, user_id, *args, **kwargs)
            except ResourceDoesNotExist:
                # No user has an account's public id, so look for one only when no user matched.
                if request.method != "GET":
                    raise
                service_account_id = service_account_id_from_user_id(user_id)
                if service_account_id is None:
                    raise

        try:
            account = ServiceAccount.objects.get(id=service_account_id, is_active=True)
        except ServiceAccount.DoesNotExist:
            raise ResourceDoesNotExist
        # As `UserAndStaffPermission` allows a GET: the caller itself, staff or a superuser.
        if viewer_service_account_id() != account.id and not (
            is_active_staff(request) or is_active_superuser(request)
        ):
            raise PermissionDenied
        kwargs["user"] = account
        return args, kwargs

    @extend_schema(
        operation_id="retrieveUserDetails",
        summary="Retrieve a User's Details",
        parameters=[
            OpenApiParameter(
                name="user_id",
                location="path",
                required=True,
                type=str,
                description="The ID of the user, or `me` for the authenticated user.",
            )
        ],
        request=None,
        responses={
            200: DetailedSelfUserSerializer,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=UserExamples.GET_USER_DETAILS,
    )
    def get(
        self, request: Request, user: User | ServiceAccount
    ) -> Response[DetailedSelfUserSerializerResponse]:
        """
        Return the authenticated user's account details, including email addresses,
        two-factor authenticators, SSO identities and preferences. Use `me` as the
        `user_id`.

        Any personal auth token or OAuth application token can call this endpoint for its
        own user, and no scope is required. Tokens can't read other users: requesting
        another user's ID returns 403. A service account's token gets the account for `me`,
        in the same shape with `kind` set to `service_account`; so does staff for the
        account's user ID. Org auth tokens and integration tokens have no user and can't
        call it.
        """
        if isinstance(user, ServiceAccount):
            return Response(serialize_service_account_as_detailed_self(user))
        body: DetailedSelfUserSerializerResponse = serialize(
            user, request.user, DetailedSelfUserSerializer()
        )
        return Response(body)

    def put(self, request: Request, user: User) -> Response:
        """
        Update Account Appearance options
        `````````````````````````````````

        Update account appearance options. Only supplied values are updated.

        :pparam string user_id: user id
        :param string language: language preference
        :param string stacktrace_order: One of -1 (default), 1 (most recent call last), 2 (most recent call first).
        :param string timezone: timezone option
        :param clock_24_hours boolean: use 24 hour clock
        :param string theme: UI theme, either "light", "dark", or "system"
        :param string themeVariantDark: Palette used in dark mode
        :param string default_issue_event: Event displayed by default, "recommended", "latest" or "oldest"
        :param string defaultHomepage: Account-wide homepage, "default", "inbox" or "issues".
        :auth: required
        """
        # `email` is not writable here: primary email changes go through UserEmailsEndpoint
        # `username` is only editable if it does not match `email`, changing `username` does not change `email`.

        # We want to prevent superusers from setting users to superuser or staff
        # because this is only done through _admin. This will always be enforced
        # once the feature flag is removed.
        can_elevate_user = has_elevated_mode(request) and request.access.has_permission(
            "users.admin"
        )
        if not can_elevate_user:
            if not user.is_superuser and request.data.get("isSuperuser"):
                return Response(
                    {"detail": "Missing required permission to add superuser."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            elif not user.is_staff and request.data.get("isStaff"):
                return Response(
                    {"detail": "Missing required permission to add admin."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        serializer_cls: type[BaseUserSerializer]
        if can_elevate_user:
            serializer_cls = PrivilegedUserSerializer
        # With superuser read/write separation, superuser read cannot hit this endpoint
        # so we can keep this as is_active_superuser. Once the feature flag is
        # removed and we only check is_active_staff, we can remove this comment.
        elif has_elevated_mode(request):
            # TODO(schew2381): Rename to staff serializer
            serializer_cls = SuperuserUserSerializer
        else:
            serializer_cls = UserSerializer
        serializer = serializer_cls(
            instance=user, data=request.data, partial=True, context={"request": request}
        )

        serializer_options = UserOptionsSerializer(
            data=request.data.get("options", {}), partial=True
        )

        # This serializer should NOT include privileged fields e.g. password
        if not serializer.is_valid() or not serializer_options.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # We want to do extra checks in SaaS mode for superuser/staff elevation.
        # The users have to also be a member of the default organization to be able to elevate
        # to superuser/staff.
        if settings.SENTRY_MODE == SentryMode.SAAS:
            validated_data: dict[str, Any] = serializer.validated_data
            requested_superuser: bool | None = validated_data.get("is_superuser")
            requested_staff: bool | None = validated_data.get("is_staff")

            is_updating_superuser = requested_superuser is not None
            is_updating_staff = requested_staff is not None

            if is_updating_superuser or is_updating_staff:
                if not user_can_elevate(user):
                    # Revoke superuser/staff privileges if the user is not a member of the default organization.
                    # Clear validated_data so only the revocation fields are persisted,
                    # avoiding side effects from other fields in the rejected request.
                    serializer.validated_data.clear()
                    serializer.save(is_superuser=False, is_staff=False)
                    return Response(
                        {
                            "detail": "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )

        options_result: DisplayPreferencesData = serializer_options.validated_data
        write_display_preferences(user, options_result)

        with transaction.atomic(using=router.db_for_write(User)):
            user = serializer.save()

        return Response(serialize(user, request.user, DetailedSelfUserSerializer()))

    def _enforce_sso_for_org_deletions(self, request: Request, organization_ids: set[int]) -> None:
        # Mirror the session-based SSO enforcement that organization endpoints apply
        # (see sentry.api.permissions.SentryPermission.needs_sso). Token-authenticated
        # requests resolve access through their own path and are not gated here.
        if request.auth is not None:
            return
        if auth.is_user_signed_request(request) or auth.is_user_from_viewer_context(request):
            return
        if not request.user.is_authenticated:
            return

        for organization_id in organization_ids:
            org_context = access.get_organization_access_context(
                request, organization_id=organization_id
            )
            if org_context is None:
                # Fail closed: if the organization's access context cannot be resolved
                # we cannot confirm SSO was satisfied, so refuse rather than delete it.
                raise PermissionDenied(
                    "Unable to verify SSO for an organization being deleted."
                )
            org_access = access.from_request_org_and_scopes(
                request=request, rpc_user_org_context=org_context
            )
            if not org_access.requires_sso:
                continue
            if auth.has_completed_sso(request, organization_id) and org_access.sso_is_valid:
                continue
            raise SsoRequired(organization=org_context.organization, request=request)

    @sudo_required
    def delete(self, request: Request, user: User) -> Response:
        """
        Delete User Account

        Also removes organizations if they are an owner
        :pparam string user_id: user id
        :param boolean hard_delete: Completely remove the user from the database (requires super user)
        :param list organizations: List of organization ids to remove
        :auth required:
        """
        actor = require_user(request)
        serializer = DeleteUserSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(status=status.HTTP_400_BAD_REQUEST)

        delete_data: DeleteUserData = serializer.validated_data

        # from `frontend/remove_account.py`
        org_mappings = OrganizationMapping.objects.filter(
            organization_id__in=OrganizationMemberMapping.objects.filter(
                user_id=user.id, role__in=[r.id for r in roles.with_scope("org:admin")]
            ).values("organization_id"),
            status=OrganizationStatus.ACTIVE,
        )

        org_results = []
        for org in org_mappings:
            first_two_owners = OrganizationMemberMapping.objects.filter(
                organization_id=org.organization_id, role__in=[roles.get_top_dog().id]
            )[:2]
            has_single_owner = len(first_two_owners) == 1
            org_results.append(
                {
                    "organization_id": org.organization_id,
                    "single_owner": has_single_owner,
                }
            )

        avail_org_ids = {o["organization_id"] for o in org_results}
        requested_org_slugs_to_remove = set(delete_data.get("organizations"))
        requested_org_ids_to_remove = OrganizationMapping.objects.filter(
            slug__in=requested_org_slugs_to_remove
        ).values_list("organization_id", flat=True)

        orgs_to_remove = set(requested_org_ids_to_remove).intersection(avail_org_ids)

        for result in org_results:
            if result["single_owner"]:
                orgs_to_remove.add(result["organization_id"])

        # Deleting an organization that still has another owner and requires SSO must
        # pass SSO, the same as the organization delete endpoint, so closing an account
        # cannot delete an SSO-protected organization from a session that has not
        # completed its SSO. Organizations where this user is the sole owner are
        # excluded: a sole owner may override SSO (see can_override_sso_as_owner) and
        # must remain able to close their account.
        single_owner_org_ids = {
            result["organization_id"] for result in org_results if result["single_owner"]
        }
        self._enforce_sso_for_org_deletions(request, orgs_to_remove - single_owner_org_ids)

        for org_id in orgs_to_remove:
            org_delete_response = organization_service.delete_organization(
                organization_id=org_id, user=serialize_generic_user(request.user)
            )
            if org_delete_response.response_state == RpcOrganizationDeleteState.PENDING_DELETION:
                post_org_pending_deletion(
                    request=request,
                    org_delete_response=org_delete_response,
                )

        remaining_org_ids = [
            o.organization_id
            for o in org_mappings
            if o.organization_id in avail_org_ids.difference(orgs_to_remove)
        ]

        if remaining_org_ids:
            for member_mapping in OrganizationMemberMapping.objects.filter(
                organization_id__in=remaining_org_ids, user_id=user.id
            ):
                organization_service.delete_organization_member(
                    organization_id=member_mapping.organization_id,
                    organization_member_id=member_mapping.organizationmember_id,
                )
                log_service.record_audit_log(
                    event=AuditLogEvent(
                        organization_id=member_mapping.organization_id,
                        date_added=django_timezone.now(),
                        event_id=audit_log.get_event_id("MEMBER_REMOVE"),
                        actor_user_id=actor.id,
                        actor_label=actor.username,
                        ip_address=request.META["REMOTE_ADDR"],
                        target_object_id=member_mapping.organizationmember_id,
                        target_user_id=user.id,
                        data={"email": user.email},
                    )
                )

        logging_data = {
            "actor_id": actor.id,
            "ip_address": request.META["REMOTE_ADDR"],
            "user_id": user.id,
        }

        hard_delete = delete_data.get("hardDelete", False)
        can_delete = has_elevated_mode(request) and request.access.has_permission("users.admin")

        # Only active superusers can hard delete accounts
        # This will be changed to only active staff can delete accounts once the
        # staff feature flag is removed.
        if hard_delete and not can_delete:
            return Response(
                {"detail": "Missing required permission to hard delete account."},
                status=status.HTTP_403_FORBIDDEN,
            )

        is_current_user = actor.id == user.id

        if hard_delete:
            user_id = user.id
            user_email = user.email
            user.delete()
            delete_logger.info("user.removed", extra=logging_data)
            record_hard_user_deletion(
                user_id=user_id,
                user_email=user_email,
                actor=actor,
                ip_address=request.META["REMOTE_ADDR"],
            )
        else:
            user.update(is_active=False)
            for auth_identity in AuthIdentity.objects.filter(user_id=user.id):
                auth_identity.delete()
            delete_logger.info("user.deactivate", extra=logging_data)
            record_user_deactivation(
                user=user,
                actor=actor,
                ip_address=request.META["REMOTE_ADDR"],
            )

        # if the user deleted their own account log them out
        if is_current_user:
            logout(request)

        return Response(status=status.HTTP_204_NO_CONTENT)
