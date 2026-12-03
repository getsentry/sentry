from collections.abc import Sequence
from typing import cast
from unittest.mock import MagicMock, patch

from rest_framework.request import Request
from rest_framework.views import APIView

from sentry.api.bases.organization import OrganizationPermission
from sentry.api.bases.project import ProjectPermission
from sentry.api.exceptions import InsufficientScope
from sentry.api.permissions import (
    DemoSafePermission,
    DisallowImpersonatedTokenCreation,
    ScopedPermission,
    SentryIsAuthenticated,
    StaffPermission,
    SuperuserOrStaffFeatureFlaggedPermission,
    SuperuserPermission,
    _least_privileged_scope,
)
from sentry.auth.services.auth import AuthenticatedToken
from sentry.demo_mode.utils import READONLY_SCOPES
from sentry.models.apitoken import ApiToken
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import (
    RpcOrganizationMember,
    RpcUserOrganizationContext,
)
from sentry.testutils.asserts import assert_no_organization_resource_hydration
from sentry.testutils.cases import APITestCase, DRFPermissionTestCase
from sentry.testutils.helpers.options import override_options
from sentry.users.models.user import User


class PermissionsTest(DRFPermissionTestCase):
    superuser_permission = SuperuserPermission()
    staff_permission = StaffPermission()
    superuser_staff_flagged_permission = SuperuserOrStaffFeatureFlaggedPermission()

    def test_superuser_permission(self) -> None:
        assert self.superuser_permission.has_permission(self.superuser_request, APIView())

    def test_staff_permission(self) -> None:
        assert self.staff_permission.has_permission(self.staff_request, APIView())

    @override_options({"staff.ga-rollout": True})
    def test_superuser_or_staff_feature_flagged_permission_active_option(self) -> None:
        # With active superuser
        assert not self.superuser_staff_flagged_permission.has_permission(
            self.superuser_request, APIView()
        )

        # With active staff
        assert self.superuser_staff_flagged_permission.has_permission(self.staff_request, APIView())

    def test_superuser_or_staff_feature_flagged_permission_inactive_option(self) -> None:
        # With active staff
        assert not self.superuser_staff_flagged_permission.has_permission(
            self.staff_request, APIView()
        )

        # With active superuser
        assert self.superuser_staff_flagged_permission.has_permission(
            self.superuser_request, APIView()
        )


class DisallowImpersonatedTokenCreationTest(DRFPermissionTestCase):
    permission = DisallowImpersonatedTokenCreation()

    def setUp(self) -> None:
        super().setUp()
        self.normal_user = self.create_user()
        self.impersonator = self.create_user(is_superuser=True)

    def test_safe_methods_allowed_during_impersonation(self) -> None:
        for method in ("GET", "HEAD", "OPTIONS"):
            request = self.make_request(user=self.normal_user, method=method)
            request.actual_user = self.impersonator  # type: ignore[attr-defined]
            assert self.permission.has_permission(request, APIView())

    def test_unsafe_methods_blocked_during_impersonation(self) -> None:
        for method in ("POST", "PUT", "DELETE"):
            request = self.make_request(user=self.normal_user, method=method)
            request.actual_user = self.impersonator  # type: ignore[attr-defined]
            assert not self.permission.has_permission(request, APIView())

    def test_unsafe_methods_allowed_without_impersonation(self) -> None:
        for method in ("POST", "PUT", "DELETE"):
            request = self.make_request(user=self.normal_user, method=method)
            assert self.permission.has_permission(request, APIView())


class IsAuthenticatedPermissionsTest(DRFPermissionTestCase):
    user_permission = SentryIsAuthenticated()

    def setUp(self) -> None:
        super().setUp()
        self.normal_user = self.create_user()
        self.readonly_user = self.create_user()

    def test_has_permission(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            assert self.user_permission.has_permission(
                self.make_request(self.normal_user), APIView()
            )
            assert not self.user_permission.has_permission(
                self.make_request(self.readonly_user), APIView()
            )

    def test_has_object_permission(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            assert self.user_permission.has_object_permission(
                self.make_request(self.normal_user), APIView(), None
            )
            assert not self.user_permission.has_object_permission(
                self.make_request(self.readonly_user), APIView(), None
            )


class InsufficientScopeTest(DRFPermissionTestCase):
    """``has_permission`` stays a plain bool; a denied under-scoped token is surfaced as an
    RFC 6750 ``insufficient_scope`` challenge by ``permission_denied`` (proven end-to-end in
    ``InsufficientScopeResponseTest``)."""

    permission = OrganizationPermission()

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _token_request(self, scopes: Sequence[str], method: str) -> Request:
        token = self.create_user_auth_token(user=self.user, scope_list=list(scopes))
        return self.make_request(user=self.user, auth=token, method=method)

    def test_challenge_header_format(self) -> None:
        # Required scopes are sorted and space-delimited per RFC 6750.
        assert (
            InsufficientScope(["org:write", "org:admin"]).auth_header
            == 'Bearer error="insufficient_scope", scope="org:admin org:write"'
        )
        assert (
            InsufficientScope(["org:admin"]).auth_header
            == 'Bearer error="insufficient_scope", scope="org:admin"'
        )

    def test_agent_challenge_excludes_token_only_scopes(self) -> None:
        assert (
            _least_privileged_scope(
                {"project:write", "project:admin", "project:releases", "org:ci"}
            )
            == "project:releases"
        )
        assert _least_privileged_scope({"org:ci"}) is None

    def test_agent_challenge_excludes_scope_bundles(self) -> None:
        assert (
            _least_privileged_scope({"org:read", "org:write", "org:admin", "bundle:read_only"})
            == "org:read"
        )

    def test_under_scoped_token_is_denied(self) -> None:
        # PUT requires org:write/org:admin; a read-only token holds neither.
        request = self._token_request(["org:read"], "PUT")
        assert self.permission.has_permission(request, APIView()) is False

    def test_challenge_is_generic_across_permission_classes(self) -> None:
        # The shared ScopedPermission gate denies under-scoped tokens for any permission
        # class with its own scope_map -- here ProjectPermission's project scopes.
        request = self._token_request(["project:read"], "PUT")
        assert ProjectPermission().has_permission(request, APIView()) is False

    def test_empty_scope_map_method_is_denied(self) -> None:
        # A method with no scope_map entry (here PATCH) accepts no token scope; it is denied
        # without recording any scopes to advertise (no empty challenge).
        request = self._token_request(["org:read"], "PATCH")
        assert self.permission.has_permission(request, APIView()) is False

    def test_token_with_required_scope_is_allowed(self) -> None:
        request = self._token_request(["org:write"], "PUT")
        assert self.permission.has_permission(request, APIView())

    def test_read_token_on_safe_method_is_allowed(self) -> None:
        request = self._token_request(["org:read"], "GET")
        assert self.permission.has_permission(request, APIView())

    def test_session_request_is_allowed_at_view_level(self) -> None:
        # No token: the view-level check defers to is_authenticated; scope enforcement
        # happens at the object level.
        request = self.make_request(user=self.user, method="PUT")
        assert self.permission.has_permission(request, APIView())


class DashboardReadPermission(ScopedPermission):
    scope_map = {"GET": ["dashboard:read"]}


class DeprecatedScopeTranslationTest(DRFPermissionTestCase):
    permission = DashboardReadPermission()

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _token_request(self, scopes: Sequence[str]) -> Request:
        # Requests authenticated with a token carry an AuthenticatedToken.
        token = AuthenticatedToken(kind="api_token", scopes=list(scopes), user_id=self.user.id)
        return self.make_request(user=self.user, auth=token, method="GET")

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    @patch("sentry.auth.deprecated_scope_translation.sentry_sdk.metrics")
    def test_deprecated_scope_is_translated(self, mock_metrics: MagicMock) -> None:
        request = self._token_request(["org:read"])
        assert self.permission.has_permission(request, APIView())
        mock_metrics.count.assert_called_once_with(
            "auth.deprecated_scope_translation.applied",
            1,
            attributes={"endpoint": "APIView", "deprecated_scope": "org:read"},
        )

    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_deprecated_scope_not_translated_when_disabled(self) -> None:
        request = self._token_request(["org:read"])
        assert not self.permission.has_permission(request, APIView())

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    @patch("sentry.auth.deprecated_scope_translation.sentry_sdk.metrics")
    def test_granular_scope_does_not_record_translation(self, mock_metrics: MagicMock) -> None:
        request = self._token_request(["dashboard:read"])
        assert self.permission.has_permission(request, APIView())
        mock_metrics.count.assert_not_called()

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    @patch("sentry.auth.deprecated_scope_translation.sentry_sdk.metrics")
    def test_translation_not_recorded_when_granular_scopes_already_held(
        self, mock_metrics: MagicMock
    ) -> None:
        request = self._token_request(
            [
                "org:read",
                "dashboard:read",
                "dashboard:write",
                "saved_query:read",
                "saved_query:write",
                "user_preference:read",
                "user_preference:write",
            ]
        )
        assert self.permission.has_permission(request, APIView())
        mock_metrics.count.assert_not_called()

    def test_unrelated_scope_is_not_translated(self) -> None:
        request = self._token_request(["project:read"])
        assert self.permission.has_permission(request, APIView()) is False


class DemoSafePermissionsTest(DRFPermissionTestCase):
    user_permission = DemoSafePermission()

    def setUp(self) -> None:
        super().setUp()
        self.normal_user = self.create_user()
        self.readonly_user = self.create_user()
        self.organization = self.create_organization(owner=self.normal_user)
        self.org_member_scopes = self.create_member(
            organization_id=self.organization.id, user_id=self.readonly_user.id
        ).get_scopes()

    def _get_rpc_context(self, user: User) -> RpcUserOrganizationContext:
        rpc_context = organization_service.get_organization_by_id(
            id=self.organization.id, user_id=user.id
        )

        assert rpc_context
        return rpc_context

    def test_safe_methods(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            for method in ("GET", "HEAD", "OPTIONS"):
                assert self.user_permission.has_permission(
                    self.make_request(self.readonly_user, method=method), APIView()
                )
                assert self.user_permission.has_permission(
                    self.make_request(self.normal_user, method=method), APIView()
                )

    def test_unsafe_methods(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                assert not self.user_permission.has_permission(
                    self.make_request(self.readonly_user, method=method), APIView()
                )
                assert self.user_permission.has_permission(
                    self.make_request(self.normal_user, method=method), APIView()
                )

    def test_safe_method_demo_mode_disabled(self) -> None:
        with override_options(
            {"demo-mode.enabled": False, "demo-mode.users": [self.readonly_user.id]}
        ):
            for method in ("GET", "HEAD", "OPTIONS"):
                assert not self.user_permission.has_permission(
                    self.make_request(self.readonly_user, method=method), APIView()
                )
                assert self.user_permission.has_permission(
                    self.make_request(self.normal_user, method=method), APIView()
                )

    def test_unsafe_methods_demo_mode_disabled(self) -> None:
        with override_options(
            {"demo-mode.enabled": False, "demo-mode.users": [self.readonly_user.id]}
        ):
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                assert not self.user_permission.has_permission(
                    self.make_request(self.readonly_user, method=method), APIView()
                )
                assert self.user_permission.has_permission(
                    self.make_request(self.normal_user, method=method), APIView()
                )

    def test_determine_access_disabled(self) -> None:
        with override_options(
            {"demo-mode.enabled": False, "demo-mode.users": [self.readonly_user.id]}
        ):
            self.user_permission.determine_access(
                request=self.make_request(self.normal_user),
                organization=self._get_rpc_context(self.normal_user),
            )

            readonly_rpc_context = self._get_rpc_context(self.readonly_user)

            self.user_permission.determine_access(
                request=self.make_request(self.readonly_user),
                organization=readonly_rpc_context,
            )

            assert cast(RpcOrganizationMember, readonly_rpc_context.member).scopes == list(
                self.org_member_scopes
            )

    def test_determine_access(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            self.user_permission.determine_access(
                request=self.make_request(self.normal_user),
                organization=self._get_rpc_context(self.normal_user),
            )

            readonly_rpc_context = self._get_rpc_context(self.readonly_user)

            self.user_permission.determine_access(
                request=self.make_request(self.readonly_user),
                organization=readonly_rpc_context,
            )

            assert cast(RpcOrganizationMember, readonly_rpc_context.member).scopes == sorted(
                READONLY_SCOPES
            )

    def test_determine_access_no_demo_users(self) -> None:
        with override_options({"demo-mode.enabled": False, "demo-mode.users": []}):
            self.user_permission.determine_access(
                request=self.make_request(self.normal_user),
                organization=self._get_rpc_context(self.normal_user),
            )

            readonly_rpc_context = self._get_rpc_context(self.readonly_user)

            self.user_permission.determine_access(
                request=self.make_request(self.readonly_user),
                organization=readonly_rpc_context,
            )

            assert cast(RpcOrganizationMember, readonly_rpc_context.member).scopes == list(
                self.org_member_scopes
            )

    def test_determine_access_omits_full_organization_resources(self) -> None:
        team = self.create_team(organization=self.organization)
        self.create_project(organization=self.organization, teams=[team])
        request = self.make_request(self.readonly_user)

        with (
            override_options(
                {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
            ),
            assert_no_organization_resource_hydration(),
        ):
            self.user_permission.determine_access(request=request, organization=self.organization)

        assert request.access.scopes == frozenset(READONLY_SCOPES)


class InsufficientScopeResponseTest(APITestCase):
    """End-to-end: a token-scope denial reaches the client as a 403 carrying the RFC 6750
    insufficient_scope WWW-Authenticate header (via custom_exception_handler)."""

    endpoint = "sentry-api-0-organization-details"

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)

    def _token(self, scopes: Sequence[str]) -> ApiToken:
        return self.create_user_auth_token(user=self.user, scope_list=list(scopes))

    def test_under_scoped_token_put_returns_insufficient_scope_header(self) -> None:
        token = self._token(["org:read"])
        response = self.get_error_response(
            self.organization.slug,
            method="put",
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            status_code=403,
        )
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="org:admin org:write"'
        )
        # The body contract is unchanged: still a {"detail": ...} message, no new keys.
        assert set(response.data.keys()) == {"detail"}

    def test_sufficiently_scoped_token_get_has_no_challenge(self) -> None:
        token = self._token(["org:read"])
        response = self.get_success_response(
            self.organization.slug,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )
        assert "WWW-Authenticate" not in response

    def test_session_denial_has_no_insufficient_scope_challenge(self) -> None:
        # A session-authed member without org:write is denied at the object level, not the
        # token-scope gate, so it must not carry an insufficient_scope challenge.
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member")
        self.login_as(member)
        response = self.get_error_response(self.organization.slug, method="put", status_code=403)
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    def test_unauthenticated_request_has_no_insufficient_scope_challenge(self) -> None:
        # No credentials -> 401 authentication failure, never an insufficient_scope challenge.
        response = self.get_error_response(self.organization.slug, method="put", status_code=401)
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")
