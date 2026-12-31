from collections.abc import Generator, Sequence
from datetime import datetime, timedelta
from functools import cached_property
from typing import cast
from unittest import mock

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.base import SessionBase
from django.db.models import F
from django.http import HttpRequest
from django.test import RequestFactory, override_settings
from django.urls import get_resolver
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.views import APIView

from sentry.api.authentication import ViewerContextAuthentication
from sentry.api.bases.organization import (
    TRACE_ITEM_TYPE_READ_SCOPES,
    ControlSiloOrganizationEndpoint,
    FilterParams,
    FilterParamsDateNotNull,
    NoProjects,
    OrganizationAndStaffPermission,
    OrganizationArtifactPermission,
    OrganizationEndpoint,
    OrganizationPermission,
    OrganizationReleasePermission,
    OrganizationReleasesBaseEndpoint,
    OrganizationTelemetryAndStaffPermission,
    OrganizationTelemetryPermission,
    OrganizationTraceItemPermission,
)
from sentry.api.bases.project import ProjectTraceItemPermission
from sentry.api.endpoints.organization_recent_searches import OrganizationRecentSearchPermission
from sentry.api.endpoints.prompts_activity import PromptsActivityPermission
from sentry.api.exceptions import (
    MemberDisabledOverLimit,
    ResourceDoesNotExist,
    SsoRequired,
    SuperuserRequired,
    TwoFactorRequired,
)
from sentry.api.permissions import SentryPermission
from sentry.api.utils import MAX_STATS_PERIOD
from sentry.auth.access import NoAccess, ServiceAccountAccess, from_request
from sentry.auth.authenticators.totp import TotpInterface
from sentry.auth.principal import set_request_principal
from sentry.auth.services.auth import AuthenticatedToken
from sentry.auth.superuser import Superuser
from sentry.constants import ALL_ACCESS_PROJECT_ID, ALL_ACCESS_PROJECTS_SLUG
from sentry.dashboards.endpoints import (
    organization_dashboard_details,
    organization_dashboards_starred,
)
from sentry.dashboards.endpoints.organization_dashboard_generate import (
    OrganizationDashboardGeneratePermission,
)
from sentry.dashboards.endpoints.organization_dashboards import OrganizationDashboardsPermission
from sentry.discover.endpoints import discover_saved_query_detail, discover_saved_query_starred
from sentry.discover.endpoints.bases import DiscoverSavedQueryPermission
from sentry.explore.endpoints import (
    explore_saved_query_detail,
    explore_saved_query_starred,
    saved_query_starred_order,
)
from sentry.explore.endpoints.bases import (
    ExploreSavedFormulaPermission,
    ExploreSavedQueryPermission,
)
from sentry.insights.endpoints import starred_segments
from sentry.issues.endpoints import (
    organization_group_search_view_details_starred,
    organization_group_search_view_starred_order,
    organization_group_search_views_starred,
)
from sentry.issues.endpoints.bases.group_search_view import GroupSearchViewPermission
from sentry.models.apikey import ApiKey
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.impl import DatabaseBackedOrganizationService
from sentry.organizations.services.organization.model import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.search.eap.types import SupportedTraceItemType
from sentry.service_accounts.auth import SERVICE_ACCOUNT_TOKEN_KIND
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_no_organization_resource_hydration
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.serial import serialize_rpc_user
from sentry.users.services.user.service import user_service
from sentry.utils.security.orgauthtoken_token import hash_token
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    encode_viewer_context,
    get_viewer_context,
    viewer_context_scope,
)


class MockSuperUser:
    @property
    def is_active(self) -> bool:
        return True


class PermissionBaseTestCase(TestCase):
    def setUp(self) -> None:
        self.org = self.create_organization()
        # default to the organization permission class
        self.permission_cls = OrganizationPermission
        super().setUp()

    def has_object_perm(
        self,
        method: str,
        obj: Organization | RpcOrganization | RpcUserOrganizationContext,
        auth: object = None,
        user: User | RpcUser | None = None,
        is_superuser: bool | None = None,
        is_staff: bool | None = None,
    ) -> bool:
        result_with_org_rpc = None
        result_with_org_context_rpc = None
        if isinstance(obj, Organization):
            organization_context = organization_service.get_organization_by_id(
                id=obj.id, user_id=user.id if user else None
            )
            assert organization_context is not None
            result_with_org_context_rpc = self.has_object_perm(
                method, organization_context, auth, user, is_superuser, is_staff
            )
            result_with_org_rpc = self.has_object_perm(
                method, organization_context.organization, auth, user, is_superuser, is_staff
            )
        perm = self.permission_cls()
        if user is not None:
            user = user_service.get_user(user.id)  # Replace with region silo APIUser

        request = self.make_request(
            user=user, auth=auth, method=method, is_superuser=is_superuser, is_staff=is_staff
        )
        drf_request = drf_request_from_request(request)
        result_with_obj = perm.has_permission(
            drf_request, APIView()
        ) and perm.has_object_permission(drf_request, APIView(), obj)
        if result_with_org_rpc is not None:
            return bool(result_with_obj and result_with_org_rpc and result_with_org_context_rpc)
        return result_with_obj


class OrganizationPermissionTest(PermissionBaseTestCase):
    VIEWER_CONTEXT_SHARED_SECRET = "test-seer-api-shared-secret"

    def org_require_2fa(self) -> None:
        self.org.update(flags=F("flags").bitor(Organization.flags.require_2fa))
        assert self.org.flags.require_2fa

    def test_regular_user(self) -> None:
        user = self.create_user()
        assert not self.has_object_perm("GET", self.org, user=user)

    def test_superuser(self) -> None:
        user = self.create_user(is_superuser=True)
        assert self.has_object_perm("GET", self.org, user=user, is_superuser=True)

    def test_org_member(self) -> None:
        user = self.create_user()
        self.create_member(user=user, organization=self.org, role="member")
        assert self.has_object_perm("GET", self.org, user=user)
        assert not self.has_object_perm("POST", self.org, user=user)

    def test_api_key_with_org_access(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(organization_id=self.org.id, scope_list=["org:read"])
        assert self.has_object_perm("GET", self.org, auth=key)

    def test_api_key_without_org_access(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.create_organization().id, scope_list=["org:read"]
            )
        assert not self.has_object_perm("GET", self.org, auth=key)

    def test_api_key_without_access(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(organization_id=self.org.id)
        assert not self.has_object_perm("GET", self.org, auth=key)

    def test_api_key_with_wrong_access(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(organization_id=self.org.id, scope_list=["team:read"])
        assert not self.has_object_perm("GET", self.org, auth=key)

    def test_api_key_with_wrong_access_for_method(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(organization_id=self.org.id, scope_list=["org:read"])
        assert not self.has_object_perm("PUT", self.org, auth=key)

    def test_org_requires_2fa_with_superuser(self) -> None:
        self.org_require_2fa()
        user = self.create_user(is_superuser=True)
        assert self.has_object_perm("GET", self.org, user=user, is_superuser=True)

    def test_org_requires_2fa_with_enrolled_user(self) -> None:
        self.org_require_2fa()
        user = self.create_user()
        self.create_member(user=user, organization=self.org, role="member")

        with assume_test_silo_mode(SiloMode.CONTROL):
            TotpInterface().enroll(user)
        assert self.has_object_perm("GET", self.org, user=user)

    def test_org_requires_2fa_with_unenrolled_user(self) -> None:
        self.org_require_2fa()
        user = self.create_user()
        self.create_member(user=user, organization=self.org, role="member")

        with pytest.raises(TwoFactorRequired):
            self.has_object_perm("GET", self.org, user=user)

    def test_org_requires_2fa_with_superuser_not_active(self) -> None:
        self.org_require_2fa()
        user = self.create_user(is_superuser=True)
        self.create_member(user=user, organization=self.org, role="member")
        with pytest.raises(SuperuserRequired):
            assert self.has_object_perm("GET", self.org, user=user)

    def test_org_requires_2fa_for_user_auth_token_request(self) -> None:
        self.org_require_2fa()
        user = self.create_user()
        self.create_member(user=user, organization=self.org, role="owner")
        token = self.create_user_auth_token(user)

        request = drf_request_from_request(self.make_request(user=user, auth=token, method="GET"))
        permission = self.permission_cls()

        with pytest.raises(TwoFactorRequired), assume_test_silo_mode(SiloMode.CONTROL):
            permission.determine_access(request=request, organization=self.org)

    def test_member_limit_error_for_user_auth_token_request(self) -> None:
        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.org,
            role="member",
            flags=OrganizationMember.flags["member-limit:restricted"],
        )
        token = self.create_user_auth_token(user)

        request = drf_request_from_request(self.make_request(user=user, auth=token, method="GET"))
        permission = self.permission_cls()

        with pytest.raises(MemberDisabledOverLimit) as excinfo:
            permission.determine_access(request=request, organization=self.org)

        assert excinfo.value.detail == {
            "detail": {
                "code": "member-disabled-over-limit",
                "message": "Organization over member limit",
                "extra": {"next": f"/organizations/{self.org.slug}/disabled-member/"},
            }
        }

    def test_org_does_not_require_2fa_for_user_auth_token_request_if_no_membership(self) -> None:
        # make sure that 2FA requirement is not visible to the outsiders
        self.org_require_2fa()

        other_org = self.create_organization()
        user = self.create_user()
        self.create_member(user=user, organization=other_org, role="owner")
        token = self.create_user_auth_token(user)

        request = drf_request_from_request(self.make_request(user=user, auth=token, method="GET"))
        permission = self.permission_cls()

        with assume_test_silo_mode(SiloMode.CONTROL):
            permission.determine_access(request=request, organization=self.org)

    def test_sentryapp_passes_2fa(self) -> None:
        self.org_require_2fa()
        internal_sentry_app = self.create_internal_integration(
            name="My Internal App",
            organization=self.org,
            scopes=["org:admin"],
        )
        token = self.create_internal_integration_token(
            user=self.user, internal_integration=internal_sentry_app
        )

        request = drf_request_from_request(
            self.make_request(user=internal_sentry_app.proxy_user, auth=token, method="GET")
        )
        permission = self.permission_cls()

        with assume_test_silo_mode(SiloMode.CONTROL):
            permission.determine_access(request=request, organization=self.org)

    def _service_account_request(self, organization: Organization) -> Request:
        service_account = self.create_service_account(
            organization=organization, scope_list=["org:read"]
        )
        request = drf_request_from_request(self.make_request(method="GET"))
        set_request_principal(
            request,
            ServiceAccountPrincipal(
                service_account_id=service_account.id,
                organization_id=organization.id,
                name=service_account.name,
            ),
            AuthenticatedToken(
                kind=SERVICE_ACCOUNT_TOKEN_KIND,
                entity_id=service_account.id,
                organization_id=organization.id,
                scopes=["org:read"],
            ),
        )
        return request

    def test_service_account_gets_its_credential_access(self) -> None:
        request = self._service_account_request(self.org)
        self.permission_cls().determine_access(request=request, organization=self.org)
        assert isinstance(request.access, ServiceAccountAccess)
        assert request.access.has_scope("org:read")

    def test_service_account_has_no_access_to_another_org(self) -> None:
        request = self._service_account_request(self.create_organization())
        self.permission_cls().determine_access(request=request, organization=self.org)
        assert isinstance(request.access, NoAccess)

    def test_org_auth_token_passes_2fa(self) -> None:
        self.org_require_2fa()

        self.token = "sntrys_abc123_xyz"
        self.org_auth_token = self.create_org_auth_token(
            name="Test Token 1",
            token_hashed=hash_token(self.token),
            organization_id=self.org.id,
            token_last_characters="xyz",
            scope_list=[],
            date_last_used=None,
        )

        request = drf_request_from_request(
            self.make_request(auth=self.org_auth_token, method="GET")
        )
        permission = self.permission_cls()

        with assume_test_silo_mode(SiloMode.CONTROL):
            permission.determine_access(request=request, organization=self.org)

    def test_member_limit_error(self) -> None:
        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.org,
            role="member",
            flags=OrganizationMember.flags["member-limit:restricted"],
        )

        with pytest.raises(MemberDisabledOverLimit) as excinfo:
            self.has_object_perm("GET", self.org, user=user)

        assert excinfo.value.detail == {
            "detail": {
                "code": "member-disabled-over-limit",
                "message": "Organization over member limit",
                "extra": {"next": f"/organizations/{self.org.slug}/disabled-member/"},
            }
        }

    def test_member_limit_with_superuser(self) -> None:
        user = self.create_user(is_superuser=True)
        self.create_member(
            user=user,
            organization=self.org,
            role="member",
            flags=OrganizationMember.flags["member-limit:restricted"],
        )
        assert self.has_object_perm("GET", self.org, user=user, is_superuser=True)

    def test_member_limit_sentry_app(self) -> None:
        app = self.create_internal_integration(
            name="integration", organization=self.org, scopes=("org:admin",)
        )
        assert self.has_object_perm("GET", self.org, user=app.proxy_user)

    def test_sso_required(self) -> None:
        user = self.create_user()
        with assume_test_silo_mode(SiloMode.CONTROL):
            auth_provider = AuthProvider.objects.create(
                organization_id=self.org.id, provider="dummy"
            )
            AuthIdentity.objects.create(auth_provider=auth_provider, user=user)
        self.create_member(user=user, organization=self.org, role="member")

        with pytest.raises(SsoRequired):
            assert self.has_object_perm("GET", self.org, user=user)
        with pytest.raises(SsoRequired):
            assert not self.has_object_perm("POST", self.org, user=user)

    @override_settings(SEER_API_SHARED_SECRET=VIEWER_CONTEXT_SHARED_SECRET)
    def test_viewer_context_auth_bypasses_sso_gate(self) -> None:
        user = self.create_user()
        self.create_member(user=user, organization=self.org, role="member")

        with assume_test_silo_mode(SiloMode.CONTROL):
            auth_provider = AuthProvider.objects.create(
                organization_id=self.org.id, provider="dummy"
            )
            AuthIdentity.objects.create(auth_provider=auth_provider, user=user)

        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=user.id)),
            key=self.VIEWER_CONTEXT_SHARED_SECRET,
        )

        request = RequestFactory().get("/api/0/organizations/")
        request.session = SessionBase()
        request.META["HTTP_X_VIEWER_CONTEXT"] = context

        drf_request = drf_request_from_request(request)
        result = ViewerContextAuthentication().authenticate(drf_request)

        assert result is not None
        drf_request.user, drf_request.auth = result
        assert getattr(drf_request, "user_from_viewer_context", False) is True

        permission = self.permission_cls()
        permission.determine_access(request=drf_request, organization=self.org)

    def _make_superuser_request(self, user: User) -> HttpRequest:
        """Set up a superuser request, bypassing access form validation."""
        with mock.patch.object(Superuser, "_needs_validation", return_value=False):
            request = self.make_request(user=user, is_superuser=True)
        return request

    @override_settings(SENTRY_SELF_HOSTED=False, VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=True)
    def test_superuser_non_member_requires_org_auth(self) -> None:
        user = self.create_user(is_superuser=True)
        request = self._make_superuser_request(user)
        drf_request = drf_request_from_request(request)
        perm = self.permission_cls()
        with (
            viewer_context_scope(ViewerContext(actor=Actor(type=ActorType.USER, actor_id=user.id))),
            mock.patch(
                "sentry.auth.access.get_superuser_access_expiry", return_value=123
            ) as expiry,
        ):
            with pytest.raises(SuperuserRequired):
                perm.has_object_permission(drf_request, APIView(), self.org)
            ctx = get_viewer_context()
            assert ctx is not None
            assert ctx.actor.superuser is None
            expiry.assert_not_called()

    @override_settings(SENTRY_SELF_HOSTED=False, VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=True)
    def test_superuser_member_does_not_require_org_auth(self) -> None:
        user = self.create_user(is_superuser=True)
        self.create_member(user=user, organization=self.org, role="member")
        request = self._make_superuser_request(user)
        drf_request = drf_request_from_request(request)
        perm = self.permission_cls()
        with (
            viewer_context_scope(ViewerContext(actor=Actor(type=ActorType.USER, actor_id=user.id))),
            mock.patch(
                "sentry.auth.access.get_superuser_access_expiry", return_value=123
            ) as expiry,
        ):
            assert perm.has_object_permission(drf_request, APIView(), self.org)
            ctx = get_viewer_context()
            assert ctx is not None
            assert ctx.actor.superuser is None
            expiry.assert_not_called()

    @override_settings(SENTRY_SELF_HOSTED=False, VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=True)
    def test_superuser_authorized_org_allowed(self) -> None:
        user = self.create_user(is_superuser=True)
        request = self._make_superuser_request(user)
        request.superuser.authorize_org(self.org.slug, "for_unit_test", "testing")
        drf_request = drf_request_from_request(request)
        perm = self.permission_cls()
        with (
            viewer_context_scope(ViewerContext(actor=Actor(type=ActorType.USER, actor_id=user.id))),
            mock.patch("sentry.auth.access.get_superuser_access_expiry", return_value=123),
        ):
            perm.determine_access(drf_request, self.org)
            ctx = get_viewer_context()
            assert ctx is not None
            assert ctx.organization_id == self.org.id
            assert ctx.actor.superuser is not None
            assert ctx.actor.superuser.expires_at == 123
            assert perm.has_object_permission(drf_request, APIView(), self.org)

    @override_settings(SENTRY_SELF_HOSTED=False, VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=True)
    def test_staff_endpoint_skips_per_org_auth(self) -> None:
        user = self.create_user(is_superuser=True)
        request = self._make_superuser_request(user)
        drf_request = drf_request_from_request(request)

        class StaffView(APIView):
            permission_classes = (OrganizationAndStaffPermission,)

        view = StaffView()
        perm = OrganizationAndStaffPermission()
        assert perm.has_object_permission(drf_request, view, self.org)


class OrganizationAndStaffPermissionTest(PermissionBaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.permission_cls = OrganizationAndStaffPermission

    def test_regular_user(self) -> None:
        user = self.create_user()
        assert not self.has_object_perm("GET", self.org, user=user)

    def test_superuser(self) -> None:
        superuser = self.create_user(is_superuser=True)
        assert self.has_object_perm("GET", self.org, user=superuser, is_superuser=True)

    def test_staff(self) -> None:
        staff_user = self.create_user(is_staff=True)
        assert self.has_object_perm("GET", self.org, user=staff_user, is_staff=True)

    def test_staff_passes_2FA(self) -> None:
        staff_user = self.create_user(is_staff=True)
        request = self.make_request(user=serialize_rpc_user(staff_user), is_staff=True)
        drf_request = drf_request_from_request(request)
        permission = self.permission_cls()
        self.org.flags.require_2fa = True
        self.org.save()

        assert not permission.is_not_2fa_compliant(request=drf_request, organization=self.org)


class DeprecatedScopesPermission(OrganizationPermission):
    scope_map = {"GET": ["org:read", "project:read", "member:read", "org:write", "dashboard:read"]}
    rejects_deprecated_scopes = True


class RejectsDeprecatedScopesTest(TestCase):
    def allowed_scopes(
        self,
        permission_cls: type[OrganizationPermission],
        organization: Organization | RpcUserOrganizationContext | None = None,
    ) -> set[str]:
        request = drf_request_from_request(self.make_request(method="GET"))
        return permission_cls().get_allowed_scopes(request, organization or self.organization)

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_drops_deprecated_scopes(self) -> None:
        assert self.allowed_scopes(DeprecatedScopesPermission) == {"org:write", "dashboard:read"}

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_drops_deprecated_scopes_with_organization_context(self) -> None:
        organization_context = organization_service.get_organization_by_id(
            id=self.organization.id, user_id=self.user.id
        )
        assert organization_context is not None
        assert self.allowed_scopes(DeprecatedScopesPermission, organization_context) == {
            "org:write",
            "dashboard:read",
        }

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_keeps_deprecated_scopes_without_granular_scopes(self) -> None:
        assert self.allowed_scopes(DeprecatedScopesPermission) == set(
            DeprecatedScopesPermission.scope_map["GET"]
        )

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_keeps_deprecated_scopes_without_translation(self) -> None:
        assert self.allowed_scopes(DeprecatedScopesPermission) == set(
            DeprecatedScopesPermission.scope_map["GET"]
        )

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_keeps_deprecated_scopes_unless_opted_in(self) -> None:
        assert self.allowed_scopes(OrganizationPermission) == {"org:read", "org:write", "org:admin"}


class OrganizationTelemetryPermissionTest(TestCase):
    def has_perm(self, scope_list: list[str]) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(user=self.user, auth=token, method="GET")
        )
        permission = OrganizationTelemetryPermission()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.organization
        )

    def test_accepts_telemetry_read_or_org_read(self) -> None:
        assert self.has_perm(["telemetry:read"])
        assert self.has_perm(["org:read"])
        assert not self.has_perm(["event:read"])

    def test_staff_variant_accepts_telemetry_read(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=["telemetry:read"])
        request = drf_request_from_request(
            self.make_request(user=self.user, auth=token, method="GET")
        )
        permission = OrganizationTelemetryAndStaffPermission()
        assert permission.has_permission(request, APIView())
        assert permission.has_object_permission(request, APIView(), self.organization)


class OrganizationReleasePermissionTest(TestCase):
    def has_perm(
        self,
        scope_list: list[str],
        method: str = "GET",
        permission_cls: type[OrganizationPermission] = OrganizationReleasePermission,
    ) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(user=self.user, auth=token, method=method)
        )
        permission = permission_cls()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.organization
        )

    def test_release_scopes_by_method(self) -> None:
        for scope, allowed in (
            ("release:read", {"GET"}),
            ("release:write", {"POST", "PUT", "DELETE"}),
        ):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert self.has_perm([scope], method) == (method in allowed), (scope, method)

    def test_release_scopes_do_not_reach_artifacts(self) -> None:
        for scope in ("release:read", "release:write"):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert not self.has_perm(
                    [scope], method, permission_cls=OrganizationArtifactPermission
                ), (scope, method)


class OrganizationArtifactPermissionTest(TestCase):
    def has_perm(
        self,
        scope_list: list[str],
        method: str = "GET",
        permission_cls: type[OrganizationPermission] = OrganizationArtifactPermission,
    ) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(user=self.user, auth=token, method=method)
        )
        permission = permission_cls()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.organization
        )

    def test_artifact_scopes_by_method(self) -> None:
        for scope, allowed in (
            ("artifact:read", {"GET"}),
            ("artifact:write", {"POST", "PUT"}),
            ("artifact:admin", {"DELETE"}),
        ):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert self.has_perm([scope], method) == (method in allowed), (scope, method)

    def test_artifact_scopes_do_not_reach_releases(self) -> None:
        for scope in ("artifact:read", "artifact:write", "artifact:admin"):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert not self.has_perm(
                    [scope], method, permission_cls=OrganizationReleasePermission
                ), (scope, method)

    def test_existing_scopes_still_work(self) -> None:
        assert self.has_perm(["project:read"])
        assert self.has_perm(["project:write"], "POST")
        assert self.has_perm(["project:releases"], "DELETE")
        assert not self.has_perm(["org:read"])


TRACE_ITEM_SCOPES = set(TRACE_ITEM_TYPE_READ_SCOPES.values())


class OrganizationTraceItemPermissionTest(TestCase):
    @pytest.fixture(autouse=True)
    def granular_scopes(self) -> Generator[None]:
        with (
            with_feature("organizations:granular-permission-scopes"),
            override_options({"auth.deprecated-scope-translation.enabled": True}),
        ):
            yield

    def has_perm(self, scope_list: list[str], params: dict[str, str] | str) -> bool:
        """`params` is a dict of query parameters, or a query string for repeated ones."""
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        if isinstance(params, str):
            raw_request = self.make_request(
                user=self.user, auth=token, method="GET", path=f"/?{params}"
            )
        else:
            raw_request = self.make_request(user=self.user, auth=token, method="GET", GET=params)
        request = drf_request_from_request(raw_request)
        permission = OrganizationTraceItemPermission()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.organization
        )

    def test_reads_item_type_with_its_scope_or_org_read(self) -> None:
        for item_type, scope in TRACE_ITEM_TYPE_READ_SCOPES.items():
            for param in ("dataset", "itemType"):
                params = {param: item_type.value}
                assert self.has_perm([scope], params), params
                assert self.has_perm(["org:read"], params), params
                for other_scope in TRACE_ITEM_SCOPES - {scope}:
                    assert not self.has_perm([other_scope], params), (params, other_scope)

    def test_every_requested_item_type_must_be_readable(self) -> None:
        params: dict[str, str] | str
        for params in (
            {"dataset": "replays", "itemType": "spans"},
            "dataset=replays&dataset=spans",
        ):
            assert not self.has_perm(["replay:read"], params), params
            assert not self.has_perm(["telemetry:read"], params), params
            assert self.has_perm(["replay:read", "telemetry:read"], params), params
            assert self.has_perm(["org:read"], params), params

    def test_member_needs_every_requested_item_type_scope(self) -> None:
        request = drf_request_from_request(
            self.make_request(user=self.user, method="GET", path="/?dataset=replays&dataset=spans")
        )
        permission = OrganizationTraceItemPermission()
        with mock.patch.object(
            OrganizationMember, "get_scopes", return_value=frozenset({"replay:read"})
        ):
            assert not permission.has_object_permission(request, APIView(), self.organization)
        with mock.patch.object(
            OrganizationMember,
            "get_scopes",
            return_value=frozenset({"replay:read", "telemetry:read"}),
        ):
            assert permission.has_object_permission(request, APIView(), self.organization)

    def test_missing_or_unknown_item_type_fails(self) -> None:
        # The same errors as the endpoints' serializers give.
        for params, expected in (
            ({}, {"dataset": [ErrorDetail("This field is required.", code="required")]}),
            (
                {"dataset": "unknown"},
                {
                    "dataset": [
                        ErrorDetail('"unknown" is not a valid choice.', code="invalid_choice")
                    ]
                },
            ),
            (
                {"itemType": "unknown"},
                {
                    "itemType": [
                        ErrorDetail('"unknown" is not a valid choice.', code="invalid_choice")
                    ]
                },
            ),
        ):
            with pytest.raises(ValidationError) as excinfo:
                self.has_perm(["org:read"], params)
            assert excinfo.value.detail == expected, params

    def test_member_scopes_must_read_item_type(self) -> None:
        request = drf_request_from_request(
            self.make_request(user=self.user, method="GET", GET={"dataset": "replays"})
        )
        permission = OrganizationTraceItemPermission()
        for scopes, expected in (
            ({"replay:read"}, True),
            ({"org:read"}, True),
            ({"telemetry:read"}, False),
        ):
            with mock.patch.object(
                OrganizationMember, "get_scopes", return_value=frozenset(scopes)
            ):
                assert (
                    permission.has_object_permission(request, APIView(), self.organization)
                    is expected
                ), scopes


class OrganizationTraceItemPermissionWithoutGranularScopesTest(TestCase):
    """Without both the granular scopes flag and the deprecated scope translation, only the
    org scopes read trace items, the same as before the item type scopes existed."""

    def has_perm(self, scope_list: list[str], params: dict[str, str]) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(user=self.user, auth=token, method="GET", GET=params)
        )
        permission = OrganizationTraceItemPermission()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.organization
        )

    def assert_only_org_scopes_read_trace_items(self) -> None:
        for scope in TRACE_ITEM_SCOPES:
            assert not self.has_perm([scope], {"dataset": "spans"}), scope
        assert self.has_perm(["org:read"], {"dataset": "spans"})
        # The endpoint's serializer, not the permission, rejects a missing item type.
        assert self.has_perm(["org:read"], {})

        request = drf_request_from_request(
            self.make_request(user=self.user, method="GET", GET={"dataset": "spans"})
        )
        with mock.patch.object(
            OrganizationMember, "get_scopes", return_value=frozenset({"telemetry:read"})
        ):
            assert not OrganizationTraceItemPermission().has_object_permission(
                request, APIView(), self.organization
            )

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_without_granular_scopes_flag(self) -> None:
        self.assert_only_org_scopes_read_trace_items()

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_without_translation(self) -> None:
        self.assert_only_org_scopes_read_trace_items()


def test_every_trace_item_type_has_a_read_scope() -> None:
    assert set(TRACE_ITEM_TYPE_READ_SCOPES) == set(SupportedTraceItemType)
    for permission_cls in (OrganizationTraceItemPermission, ProjectTraceItemPermission):
        assert (
            set(permission_cls.scope_map["GET"]) == permission_cls.broad_scopes | TRACE_ITEM_SCOPES
        ), permission_cls
    assert TRACE_ITEM_SCOPES <= settings.SENTRY_SCOPES


# Every permission class that stops accepting deprecated scopes in orgs with granular scopes.
OPTED_IN_PERMISSIONS: list[type[OrganizationPermission]] = [
    OrganizationDashboardsPermission,
    OrganizationDashboardGeneratePermission,
    DiscoverSavedQueryPermission,
    ExploreSavedQueryPermission,
    ExploreSavedFormulaPermission,
    GroupSearchViewPermission,
    OrganizationRecentSearchPermission,
    PromptsActivityPermission,
    organization_dashboards_starred.StarredDashboardPermission,
    discover_saved_query_starred.StarredDiscoverSavedQueryPermission,
    explore_saved_query_starred.StarredExploreSavedQueryPermission,
    saved_query_starred_order.StarredExploreSavedQueryOrderPermission,
    starred_segments.StarredServiceSpanPermission,
    organization_group_search_view_details_starred.StarredGroupSearchViewPermission,
    organization_group_search_view_starred_order.StarredGroupSearchViewOrderPermission,
    organization_dashboard_details.OrganizationDashboardFavoritePermission,
    organization_dashboard_details.OrganizationDashboardVisitPermission,
    discover_saved_query_detail.DiscoverSavedQueryVisitPermission,
    explore_saved_query_detail.ExploreSavedQueryVisitPermission,
    organization_group_search_views_starred.StarredGroupSearchViewsPermission,
]


@pytest.mark.parametrize("permission_cls", OPTED_IN_PERMISSIONS)
def test_opted_in_permission_is_opted_in(permission_cls: type[OrganizationPermission]) -> None:
    assert permission_cls.rejects_deprecated_scopes


@pytest.mark.parametrize("permission_cls", OPTED_IN_PERMISSIONS)
def test_deprecated_scopes_translate_to_accepted_scopes(
    permission_cls: type[OrganizationPermission],
) -> None:
    """A token holding only a deprecated scope keeps access through its translation."""
    untranslated = {
        (method, scope)
        for method, scopes in permission_cls.scope_map.items()
        for scope in set(scopes) & settings.DEPRECATED_SCOPES
        if not settings.DEPRECATED_SCOPE_TRANSLATIONS[scope]
        & (set(scopes) - settings.DEPRECATED_SCOPES)
    }
    assert untranslated == set()


@pytest.mark.parametrize("permission_cls", OPTED_IN_PERMISSIONS)
def test_granular_roles_keep_access(permission_cls: type[OrganizationPermission]) -> None:
    """Every granular role still holds a scope the permission accepts for each method."""
    without_access = {
        (method, role["id"])
        for method, scopes in permission_cls.scope_map.items()
        for role in settings.SENTRY_GRANULAR_ROLES
        if not set(role["scopes"]) & (set(scopes) - settings.DEPRECATED_SCOPES)
    }
    assert without_access == set()


@pytest.mark.parametrize("permission_cls", OPTED_IN_PERMISSIONS)
def test_roles_keep_access_without_deprecated_scopes(
    permission_cls: type[OrganizationPermission],
) -> None:
    """A method that accepts no deprecated scopes is reached through granular scopes alone,
    even in orgs without granular scopes, so every role must grant one of them."""
    without_access = {
        (method, role["id"])
        for method, scopes in permission_cls.scope_map.items()
        if not set(scopes) & settings.DEPRECATED_SCOPES
        for role in settings.SENTRY_ROLES
        if not set(role["scopes"]) & set(scopes)
    }
    assert without_access == set()


def _permission_classes(cls: type[SentryPermission]) -> list[type[SentryPermission]]:
    return [cls, *(sub for direct in cls.__subclasses__() for sub in _permission_classes(direct))]


MEMBER_SCOPES = ("member:read", "member:invite", "member:write", "member:admin")
MEMBERSHIP_SCOPES = ("membership:read", "membership:invite", "membership:write", "membership:admin")


def _all_permission_classes() -> list[type[SentryPermission]]:
    get_resolver().url_patterns  # Import every endpoint module so its permissions are defined.
    return _permission_classes(SentryPermission)


@pytest.mark.parametrize("member_scope", MEMBER_SCOPES)
def test_membership_scopes_only_replace_member_scope(member_scope: str) -> None:
    """Each member scope translates to membership scopes, so those must not open anything that
    the member scope doesn't already open."""
    translated = settings.DEPRECATED_SCOPE_TRANSLATIONS[member_scope] & set(MEMBERSHIP_SCOPES)
    broadened = {
        (permission_cls.__qualname__, method, membership_scope)
        for permission_cls in _all_permission_classes()
        for method, scopes in permission_cls.scope_map.items()
        for membership_scope in translated & set(scopes)
        if member_scope not in scopes
    }
    assert broadened == set()


def test_membership_permissions_accept_one_membership_scope() -> None:
    """A method that accepts member scopes accepts exactly one membership scope, the one it
    needs, and every member scope it accepts translates to it. So tokens holding only
    membership scopes keep the same access without listing the whole hierarchy."""
    wrong = {
        (permission_cls.__qualname__, method)
        for permission_cls in _all_permission_classes()
        if any(set(scopes) & set(MEMBERSHIP_SCOPES) for scopes in permission_cls.scope_map.values())
        for method, scopes in permission_cls.scope_map.items()
        if set(scopes) & set(MEMBER_SCOPES)
        for membership_scopes in [set(scopes) & set(MEMBERSHIP_SCOPES)]
        if len(membership_scopes) != 1
        or any(
            not membership_scopes <= settings.DEPRECATED_SCOPE_TRANSLATIONS[member_scope]
            for member_scope in set(scopes) & set(MEMBER_SCOPES)
        )
    }
    assert wrong == set()


def test_telemetry_read_only_replaces_org_read() -> None:
    """org:read translates to telemetry:read, so telemetry:read must not open anything that
    org:read doesn't already open. The exceptions are project endpoints, which let org:read
    tokens read project profiles, error events, and trace items that they can already read
    through the org endpoints."""
    broadened = {
        (permission_cls.__qualname__, method)
        for permission_cls in _all_permission_classes()
        for method, scopes in permission_cls.scope_map.items()
        if "telemetry:read" in scopes and "org:read" not in scopes
    }
    assert broadened == {
        ("ProjectTelemetryPermission", "GET"),
        ("ProjectTraceItemPermission", "GET"),
    }


INTEGRATION_SCOPES = frozenset({"integration:read", "integration:write", "integration:admin"})


def test_integration_scopes_only_replace_org_integrations() -> None:
    """org:integrations translates to every integration scope and org:read to integration:read,
    so an integration scope must not open anything that those don't already open."""
    broadened = {
        (permission_cls.__qualname__, method, scope)
        for permission_cls in _all_permission_classes()
        for method, scopes in permission_cls.scope_map.items()
        for scope in INTEGRATION_SCOPES & set(scopes)
        if "org:integrations" not in scopes
        or (scope == "integration:read" and "org:read" not in scopes)
    }
    assert broadened == set()


def test_sentry_app_read_only_replaces_org_read() -> None:
    """org:read translates to sentry_app:read, so sentry_app:read must not open anything that
    org:read doesn't already open."""
    broadened = {
        (permission_cls.__qualname__, method)
        for permission_cls in _all_permission_classes()
        for scope_map in (
            permission_cls.scope_map,
            getattr(permission_cls, "unpublished_scope_map", {}),
        )
        for method, scopes in scope_map.items()
        if "sentry_app:read" in scopes and "org:read" not in scopes
    }
    assert broadened == set()


class BaseOrganizationEndpointTest(TestCase):
    @cached_property
    def endpoint(self) -> OrganizationEndpoint:
        return OrganizationEndpoint()

    @cached_property
    def user(self) -> User:
        return self.create_user("tester@test.com")

    @cached_property
    def member(self) -> User:
        return self.create_user("member@test.com")

    @cached_property
    def owner(self) -> User:
        return self.create_user("owner@test.com")

    @cached_property
    def org(self) -> Organization:
        org = self.create_organization("test", self.owner)
        org.flags.allow_joinleave = False
        org.save()
        return org

    def build_request(self, **params: object) -> Request:
        user = cast("User | None", params.pop("user", None))
        active_superuser = cast(bool, params.pop("active_superuser", False))
        request = RequestFactory().get("/", cast("dict[str, str]", params))
        request.session = SessionBase()
        if active_superuser:
            setattr(request, "superuser", MockSuperUser())
        if user is None:
            user = self.user
        request.user = user
        request.auth = None
        setattr(request, "access", from_request(drf_request_from_request(request), self.org))
        return cast(Request, request)


@all_silo_test
class DetermineAccessHydrationTest(TestCase):
    def test_member_access_omits_full_organization_resources(self) -> None:
        user = self.create_user()
        org = self.create_organization(flags=0)
        team = self.create_team(organization=org)
        project = self.create_project(organization=org, teams=[team])
        self.create_member(user=user, organization=org, role="member", teams=[team])
        other_team = self.create_team(organization=org)
        other_project = self.create_project(organization=org, teams=[other_team])
        request = drf_request_from_request(self.make_request(user=user))

        with (
            mock.patch.object(
                DatabaseBackedOrganizationService,
                "get_access_context",
                autospec=True,
                side_effect=DatabaseBackedOrganizationService.get_access_context,
            ) as get_org,
            assert_no_organization_resource_hydration(),
        ):
            OrganizationPermission().determine_access(request, org)

        get_org.assert_called_once()
        assert get_org.call_args.kwargs["organization_id"] == org.id
        assert get_org.call_args.kwargs["user_id"] == user.id
        assert get_org.call_args.kwargs["include_resource_ids"] is False
        assert request.access.accessible_team_ids == frozenset({team.id})
        assert request.access.accessible_project_ids == frozenset({project.id})
        assert not request.access.has_team_access(other_team)
        assert not request.access.has_project_access(other_project)

    def test_existing_context_is_reused(self) -> None:
        user = self.create_user()
        org = self.create_organization(owner=user)
        context = organization_service.get_access_context(organization_id=org.id, user_id=user.id)
        assert context is not None
        request = drf_request_from_request(self.make_request(user=user))

        with mock.patch.object(organization_service, "get_access_context") as get_org:
            OrganizationPermission().determine_access(request, context)

        get_org.assert_not_called()
        assert request.access.has_scope("org:read")


@all_silo_test
class ControlSiloOrganizationEndpointTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(organization=self.organization, teams=[self.team])

    def build_request(self) -> Request:
        request = RequestFactory().get("/")
        request.session = SessionBase()
        request.user = self.user
        request.auth = None
        return drf_request_from_request(request)

    def assert_organization_access(self, organization_id_or_slug: int | str) -> None:
        request = self.build_request()
        _, kwargs = ControlSiloOrganizationEndpoint().convert_args(request, organization_id_or_slug)

        assert kwargs["organization"].id == self.organization.id
        assert request.access.has_scope("org:read")
        assert request.access.has_project_access(self.project)
        assert request.access.has_team_access(self.team)

    def test_convert_args_resolves_organization_and_access_by_slug(self) -> None:
        self.assert_organization_access(self.organization.slug)

    def test_convert_args_resolves_organization_and_access_by_id(self) -> None:
        self.assert_organization_access(self.organization.id)

    def test_org_token_enumerates_resources_without_additional_rpcs(self) -> None:
        request = self.build_request()
        request.user = AnonymousUser()
        request.auth = AuthenticatedToken(
            kind="org_auth_token", organization_id=self.organization.id, scopes=["org:read"]
        )
        unassigned = self.create_project(organization=self.organization, teams=[])
        with assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False):
            ControlSiloOrganizationEndpoint().convert_args(request, self.organization.slug)
            with mock.patch("sentry.hybridcloud.rpc.service.dispatch_remote_call") as rpc:
                assert request.access.accessible_project_ids == frozenset(
                    {self.project.id, unassigned.id}
                )
                assert request.access.accessible_team_ids == frozenset({self.team.id})

        rpc.assert_not_called()


class OrganizationEndpointViewerContextTest(BaseOrganizationEndpointTest):
    def test_convert_args_enriches_viewer_context_with_organization(self) -> None:
        request = drf_request_from_request(self.build_request(user=self.owner))
        request._request.organization = None

        with viewer_context_scope(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.owner.id))
        ):
            self.endpoint.convert_args(request, self.org.slug)
            ctx = get_viewer_context()

        assert ctx is not None
        assert ctx.actor.actor_id == self.owner.id
        assert ctx.organization_id == self.org.id


class GetProjectIdsTest(BaseOrganizationEndpointTest):
    def setUp(self) -> None:
        self.team_1 = self.create_team(organization=self.org)
        self.team_2 = self.create_team(organization=self.org)
        self.team_3 = self.create_team(organization=self.org)
        self.create_team_membership(user=self.member, team=self.team_2)
        self.project_1 = self.create_project(
            organization=self.org, teams=[self.team_1, self.team_3], slug="foo"
        )
        self.project_2 = self.create_project(
            organization=self.org, teams=[self.team_2, self.team_3], slug="bar"
        )

    def run_test(
        self,
        expected_projects: Sequence[Project],
        user: User | None = None,
        project_ids: Sequence[int] | None = None,
        include_all_accessible: bool = False,
        active_superuser: bool = False,
    ) -> None:
        request_args: dict[str, object] = {}
        if project_ids:
            request_args["project"] = project_ids

        result = self.endpoint.get_projects(
            self.build_request(user=user, active_superuser=active_superuser, **request_args),
            self.org,
            include_all_accessible=include_all_accessible,
        )
        assert {p.id for p in expected_projects} == {p.id for p in result}

    def test_no_ids_no_teams(self) -> None:
        # Should get nothing if not part of the org
        self.run_test([])
        # Should get everything if super user
        self.run_test([self.project_1, self.project_2], user=self.user, active_superuser=True)

        # owner does not see projects they aren't members of if not included in query params
        self.run_test([], user=self.owner)

        # owner sees projects they have access to if they're included as query params
        self.run_test(
            [self.project_1, self.project_2],
            user=self.owner,
            project_ids=[self.project_1.id, self.project_2.id],
        )
        # Should get everything if org is public and ids are specified
        self.org.flags.allow_joinleave = True
        self.org.save()
        self.run_test(
            [self.project_1, self.project_2],
            user=self.member,
            project_ids=[self.project_1.id, self.project_2.id],
        )
        self.run_test([], include_all_accessible=False)

    def test_no_ids_teams(self) -> None:
        membership = self.create_team_membership(user=self.user, team=self.team_1)
        self.run_test([self.project_1])
        membership.delete()
        self.create_team_membership(user=self.user, team=self.team_3)
        self.run_test([self.project_1, self.project_2])

    def test_ids_no_teams(self) -> None:
        with pytest.raises(PermissionDenied):
            self.run_test([], project_ids=[self.project_1.id])

        self.run_test(
            [self.project_1], user=self.user, project_ids=[self.project_1.id], active_superuser=True
        )

        # owner should see project if they explicitly request it, even if the don't
        # have membership
        self.run_test([self.project_1], user=self.owner, project_ids=[self.project_1.id])

        self.org.flags.allow_joinleave = True
        self.org.save()
        self.run_test([self.project_1], user=self.member, project_ids=[self.project_1.id])

        self.org.flags.allow_joinleave = False
        self.org.save()
        with pytest.raises(PermissionDenied):
            self.run_test([self.project_1], user=self.member, project_ids=[self.project_1.id])

    def test_ids_teams(self) -> None:
        membership = self.create_team_membership(user=self.user, team=self.team_1)
        self.run_test([self.project_1], project_ids=[self.project_1.id])
        with pytest.raises(PermissionDenied):
            self.run_test([], project_ids=[self.project_2.id])
        membership.delete()
        self.create_team_membership(user=self.user, team=self.team_3)
        self.run_test(
            [self.project_1, self.project_2], project_ids=[self.project_1.id, self.project_2.id]
        )

    def test_none_user(self) -> None:
        request = cast(Request, RequestFactory().get("/"))
        request.session = SessionBase()
        setattr(request, "access", NoAccess())
        request.auth = None
        result = self.endpoint.get_projects(request, self.org)
        assert [] == result

        request.user = AnonymousUser()
        result = self.endpoint.get_projects(request, self.org)
        assert [] == result

    def test_all_accessible_sigil_value_no_open_join(self) -> None:
        assert getattr(self.org.flags.allow_joinleave, "number") == 0, "precondition not met"

        self.create_team_membership(user=self.user, team=self.team_1)
        self.run_test([self.project_1], project_ids=[-1])

    def test_all_accessible_sigil_value_allow_joinleave(self) -> None:
        self.org.flags.allow_joinleave = True
        self.org.save()

        # With membership on only one team you get all projects
        self.create_team_membership(user=self.user, team=self.team_1)
        self.run_test([self.project_1, self.project_2], project_ids=[-1])

    @mock.patch(
        "sentry.api.bases.organization.OrganizationEndpoint._filter_projects_by_permissions"
    )
    def test_get_projects_no_slug_fallsback_to_ids(
        self, mock__filter_projects_by_permissions: mock.MagicMock
    ) -> None:
        request = self.build_request(projectSlug=[""], project=[str(self.project_1.id)])

        def side_effect(
            projects: Sequence[Project],
            **kwargs: object,
        ) -> Sequence[Project]:
            return projects

        mock__filter_projects_by_permissions.side_effect = side_effect

        self.endpoint.get_projects(
            request,
            self.org,
        )

        mock__filter_projects_by_permissions.assert_called_with(
            projects=[self.project_1],
            request=request,
            filter_by_membership=False,
            force_global_perms=False,
            include_all_accessible=False,
        )

    @mock.patch(
        "sentry.api.bases.organization.OrganizationEndpoint._filter_projects_by_permissions"
    )
    def test_get_projects_by_slugs(
        self, mock__filter_projects_by_permissions: mock.MagicMock
    ) -> None:
        project_slugs = [self.project_1.slug]
        request = self.build_request(projectSlug=project_slugs)

        def side_effect(
            projects: Sequence[Project],
            **kwargs: object,
        ) -> Sequence[Project]:
            return projects

        mock__filter_projects_by_permissions.side_effect = side_effect
        self.endpoint.get_projects(
            request,
            self.org,
        )

        mock__filter_projects_by_permissions.assert_called_with(
            projects=[self.project_1],
            request=request,
            filter_by_membership=False,
            force_global_perms=False,
            include_all_accessible=False,
        )

    @mock.patch(
        "sentry.api.bases.organization.OrganizationEndpoint._filter_projects_by_permissions"
    )
    def test_get_projects_by_slugs_all(
        self, mock__filter_projects_by_permissions: mock.MagicMock
    ) -> None:
        project_slugs = ALL_ACCESS_PROJECTS_SLUG
        request = self.build_request(projectSlug=project_slugs)

        def side_effect(
            projects: Sequence[Project],
            **kwargs: object,
        ) -> Sequence[Project]:
            return projects

        mock__filter_projects_by_permissions.side_effect = side_effect

        response = self.endpoint.get_projects(
            request,
            self.org,
        )

        mock__filter_projects_by_permissions.assert_called_once()
        call_kwargs = mock__filter_projects_by_permissions.call_args.kwargs
        assert set(call_kwargs["projects"]) == {self.project_1, self.project_2}
        assert call_kwargs["request"] == request
        assert call_kwargs["filter_by_membership"] is False
        assert call_kwargs["force_global_perms"] is False
        assert call_kwargs["include_all_accessible"] is True
        assert len(response) == 2
        assert self.project_1 in response
        assert self.project_2 in response

    def test_get_projects_by_slugs_no_projects_with_slug(self) -> None:
        project_slugs = ["hello"]
        request = self.build_request(projectSlug=project_slugs)

        with pytest.raises(PermissionDenied):
            self.endpoint.get_projects(request, self.org)

    def test_project_param_with_slug(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_1)
        request = self.build_request(project=[self.project_1.slug])

        result = self.endpoint.get_projects(request, self.org)

        assert {p.id for p in result} == {self.project_1.id}

    def test_project_param_with_mixed_ids_and_slugs(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        request = self.build_request(project=[str(self.project_1.id), self.project_2.slug])

        result = self.endpoint.get_projects(request, self.org)

        assert {p.id for p in result} == {self.project_1.id, self.project_2.id}

    def test_explicit_project_ids_and_slugs(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        request = self.build_request()

        result = self.endpoint.get_projects(
            request,
            self.org,
            project_ids={self.project_1.id},
            project_slugs={self.project_2.slug},
        )

        assert {p.id for p in result} == {self.project_1.id, self.project_2.id}

    def test_project_param_with_nonexistent_slug(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_1)
        request = self.build_request(project=["nonexistent-slug"])

        with pytest.raises(PermissionDenied):
            self.endpoint.get_projects(request, self.org)

    def test_project_slug_param_takes_precedence_over_project_param(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        request = self.build_request(
            project=[str(self.project_1.id)], projectSlug=[self.project_2.slug]
        )

        result = self.endpoint.get_projects(request, self.org)

        assert {p.id for p in result} == {self.project_2.id}

    def test_empty_explicit_project_slugs_falls_back_to_project_param(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_1)
        request = self.build_request(project=[str(self.project_1.id)])

        result = self.endpoint.get_projects(request, self.org, project_slugs=set())

        assert {p.id for p in result} == {self.project_1.id}

    def test_empty_explicit_project_ids_falls_back_to_project_param_slugs(self) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        request = self.build_request(project=[self.project_1.slug])

        result = self.endpoint.get_projects(request, self.org, project_ids=set())

        assert {p.id for p in result} == {self.project_1.id}

    @mock.patch("sentry.api.bases.organization.cache")
    def test_release_permission_cache_key_uses_project_slug_precedence(
        self, mock_cache: mock.MagicMock
    ) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        mock_cache.get.return_value = None
        endpoint = OrganizationReleasesBaseEndpoint()

        endpoint.has_release_permission(
            self.build_request(project=[self.project_1.slug], projectSlug=[self.project_2.slug]),
            self.org,
        )
        first_cache_key = mock_cache.get.call_args.args[0]

        endpoint.has_release_permission(
            self.build_request(project=[self.project_2.slug], projectSlug=[self.project_1.slug]),
            self.org,
        )
        second_cache_key = mock_cache.get.call_args.args[0]

        assert first_cache_key != second_cache_key

    @mock.patch("sentry.api.bases.organization.cache")
    def test_release_permission_cache_key_uses_project_param_slugs_when_project_ids_empty(
        self, mock_cache: mock.MagicMock
    ) -> None:
        self.create_team_membership(user=self.user, team=self.team_3)
        mock_cache.get.return_value = None
        endpoint = OrganizationReleasesBaseEndpoint()

        endpoint.has_release_permission(
            self.build_request(project=[self.project_1.slug]), self.org, project_ids=set()
        )
        first_cache_key = mock_cache.get.call_args.args[0]

        endpoint.has_release_permission(
            self.build_request(project=[self.project_2.slug]), self.org, project_ids=set()
        )
        second_cache_key = mock_cache.get.call_args.args[0]

        assert first_cache_key != second_cache_key

    def build_service_account_request(
        self,
        organization: Organization | None = None,
        params: dict[str, str] | None = None,
        all_projects: bool = False,
    ) -> Request:
        service_account = self.create_service_account(
            organization=organization or self.org,
            scope_list=["project:releases"],
            project_ids=[self.project_1.id] if organization is None and not all_projects else [],
            all_projects=all_projects,
        )
        request = RequestFactory().get("/", params or {})
        request.session = SessionBase()
        request.user = AnonymousUser()
        request.auth = AuthenticatedToken(
            kind=SERVICE_ACCOUNT_TOKEN_KIND,
            entity_id=service_account.id,
            organization_id=service_account.organization_id,
            scopes=["project:releases"],
        )
        request.access = from_request(drf_request_from_request(request), self.org)
        return cast(Request, request)

    def test_service_account_gets_linked_projects(self) -> None:
        request = self.build_service_account_request()

        assert {p.id for p in self.endpoint.get_projects(request, self.org)} == {self.project_1.id}
        with pytest.raises(PermissionDenied):
            self.endpoint.get_projects(request, self.org, project_ids={self.project_2.id})

    def test_service_account_from_other_org_gets_no_projects(self) -> None:
        request = self.build_service_account_request(organization=self.create_organization())

        assert self.endpoint.get_projects(request, self.org) == []

    def test_service_account_release_projects_are_limited_to_linked_projects(self) -> None:
        endpoint = OrganizationReleasesBaseEndpoint()
        request = self.build_service_account_request()

        assert {p.id for p in endpoint.get_projects(request, self.org)} == {self.project_1.id}

    def test_service_account_release_all_projects_are_limited_to_linked_projects(self) -> None:
        endpoint = OrganizationReleasesBaseEndpoint()
        request = self.build_service_account_request(params={"project": str(ALL_ACCESS_PROJECT_ID)})

        assert {p.id for p in endpoint.get_projects(request, self.org)} == {self.project_1.id}

    def test_service_account_release_projects_ignore_open_membership(self) -> None:
        self.org.flags.allow_joinleave = True
        self.org.save()
        endpoint = OrganizationReleasesBaseEndpoint()
        request = self.build_service_account_request()

        assert {p.id for p in endpoint.get_projects(request, self.org)} == {self.project_1.id}

    def test_service_account_release_projects_with_all_projects(self) -> None:
        endpoint = OrganizationReleasesBaseEndpoint()
        request = self.build_service_account_request(all_projects=True)

        assert {p.id for p in endpoint.get_projects(request, self.org)} == {
            self.project_1.id,
            self.project_2.id,
        }

    def test_service_account_release_permission_follows_linked_projects(self) -> None:
        linked_release = self.create_release(project=self.project_1)
        unlinked_release = self.create_release(project=self.project_2)
        endpoint = OrganizationReleasesBaseEndpoint()
        request = self.build_service_account_request()

        assert endpoint.has_release_permission(request, self.org, linked_release)
        assert not endpoint.has_release_permission(request, self.org, unlinked_release)

    def test_get_requested_project_ids_unchecked_ignores_slugs(self) -> None:
        request = self.build_request(project=["1", "my-slug", "42"])

        result = self.endpoint.get_requested_project_ids_unchecked(request)

        assert result == {1, 42}

    def test_get_requested_project_ids_and_slugs_unchecked(self) -> None:
        request = self.build_request(project=["1", "my-slug", "42"])

        result = self.endpoint.get_requested_project_ids_and_slugs_unchecked(request)

        assert result.ids == {1, 42}
        assert result.slugs == {"my-slug"}

    def test_query_params_with_project_slug_precedence(self) -> None:
        request = self.build_request(project=["1", ""], projectSlug=["", "my-slug"])

        result = self.endpoint.get_query_params_with_project_slug_precedence(request)

        assert result.getlist("projectSlug") == ["my-slug"]
        assert "project" not in result
        assert request.GET.getlist("project") == ["1", ""]

    def test_query_params_without_empty_project_params(self) -> None:
        request = self.build_request(project=["", "1"])

        result = self.endpoint.get_query_params_without_empty_project_params(request)

        assert result.getlist("project") == ["1"]
        assert request.GET.getlist("project") == ["", "1"]

    def test_query_params_with_empty_project_slug_keeps_project(self) -> None:
        request = self.build_request(project=["", "1"], projectSlug=[""])

        result = self.endpoint.get_query_params_with_project_slug_precedence(request)

        assert result.getlist("projectSlug") == []
        assert result.getlist("project") == ["1"]


class GetEnvironmentsTest(BaseOrganizationEndpointTest):
    def setUp(self) -> None:
        self.project = self.create_project(organization=self.org)
        self.env_1 = self.create_environment(project=self.project)
        self.env_2 = self.create_environment(project=self.project)

    def run_test(
        self, expected_envs: Sequence[Environment], env_names: list[str] | None = None
    ) -> None:
        request_args: dict[str, object] = {}
        if env_names:
            request_args["environment"] = env_names
        result = self.endpoint.get_environments(self.build_request(**request_args), self.org)
        assert {e.name for e in expected_envs} == {e.name for e in result}

    def test_no_params(self) -> None:
        self.run_test([])

    def test_valid_params(self) -> None:
        self.run_test([self.env_1], [self.env_1.name])
        self.run_test([self.env_1, self.env_2], [self.env_1.name, self.env_2.name])

    def test_invalid_params(self) -> None:
        with pytest.raises(ResourceDoesNotExist):
            self.run_test([], ["fake"])
        with pytest.raises(ResourceDoesNotExist):
            self.run_test([self.env_1, self.env_2], ["fake", self.env_2.name])


class GetFilterParamsTest(BaseOrganizationEndpointTest):
    def setUp(self) -> None:
        self.team_1 = self.create_team(organization=self.org)
        self.project_1 = self.create_project(organization=self.org, teams=[self.team_1])
        self.project_2 = self.create_project(organization=self.org, teams=[self.team_1])
        self.env_1 = self.create_environment(project=self.project_1)
        self.env_2 = self.create_environment(project=self.project_1)

    def run_test(
        self,
        expected_projects: Sequence[Project],
        expected_envs: Sequence[Environment] | None = None,
        expected_teams: object | None = None,
        expected_start: datetime | None = None,
        expected_end: datetime | None = None,
        env_names: list[str] | None = None,
        user: User | None = None,
        date_filter_optional: bool = False,
        project_ids: Sequence[int] | None = None,
        start: str | None = None,
        end: str | None = None,
        stats_period: str | None = None,
        active_superuser: bool = False,
    ) -> None:
        request_args: dict[str, object] = {}
        if env_names:
            request_args["environment"] = env_names
        if project_ids:
            request_args["project"] = project_ids
        if start and end:
            request_args["start"] = start
            request_args["end"] = end
        if stats_period:
            request_args["statsPeriod"] = stats_period

        request = self.build_request(user=user, active_superuser=active_superuser, **request_args)
        result: FilterParams | FilterParamsDateNotNull
        if date_filter_optional:
            result = self.endpoint.get_filter_params(request, self.org, date_filter_optional=True)
        else:
            result = self.endpoint.get_filter_params(request, self.org)

        assert {p.id for p in expected_projects} == set(result["project_id"])
        assert expected_start == result["start"]
        assert expected_end == result["end"]
        if expected_envs:
            assert {e.name for e in expected_envs} == set(result["environment"])
        else:
            assert "environment" not in result

    @freeze_time("2018-12-11 03:21:34")
    def test_no_params(self) -> None:
        with pytest.raises(NoProjects):
            self.run_test([])
        self.run_test(
            expected_projects=[self.project_1, self.project_2],
            expected_start=timezone.now() - MAX_STATS_PERIOD,
            expected_end=timezone.now(),
            user=self.user,
            active_superuser=True,
        )
        self.run_test(
            expected_projects=[self.project_1, self.project_2],
            expected_start=None,
            expected_end=None,
            user=self.user,
            date_filter_optional=True,
            active_superuser=True,
        )

    def test_params(self) -> None:
        start = timezone.now() - timedelta(days=3)
        end = timezone.now()
        self.create_team_membership(user=self.user, team=self.team_1)
        self.run_test(
            expected_projects=[self.project_1, self.project_2],
            project_ids=[self.project_1.id, self.project_2.id],
            expected_envs=[self.env_1, self.env_2],
            env_names=[self.env_1.name, self.env_2.name],
            expected_start=start,
            expected_end=end,
            start=start.replace(tzinfo=None).isoformat(),
            end=end.replace(tzinfo=None).isoformat(),
        )

        with freeze_time("2018-12-11 03:21:34"):
            self.run_test(
                expected_projects=[self.project_1, self.project_2],
                project_ids=[self.project_1.id, self.project_2.id],
                expected_envs=[self.env_1, self.env_2],
                env_names=[self.env_1.name, self.env_2.name],
                expected_start=timezone.now() - timedelta(days=2),
                expected_end=timezone.now(),
                stats_period="2d",
            )
