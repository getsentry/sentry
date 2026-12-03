from collections.abc import Iterator

import django.urls
import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from rest_framework.permissions import BasePermission

from sentry.api.base import Endpoint
from sentry.auth.scope_bundles import expand_scope_bundles, member_scope_bundles
from sentry.auth.services.auth.model import AuthenticatedToken
from sentry.dashboards.endpoints.organization_dashboard_details import (
    OrganizationDashboardVisitPermission,
)
from sentry.dashboards.endpoints.organization_dashboard_generate import (
    OrganizationDashboardGeneratePermission,
)
from sentry.discover.endpoints.discover_saved_query_detail import DiscoverSavedQueryVisitPermission
from sentry.explore.endpoints.explore_saved_query_detail import ExploreSavedQueryVisitPermission
from sentry.issues.endpoints.organization_group_search_view_visit import (
    GroupSearchViewVisitPermission,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba

READ_ONLY_BUNDLE = settings.SENTRY_SCOPE_BUNDLES["bundle:read_only"]
READ_ONLY_BUNDLE_ROLE_SCOPES = settings.SENTRY_SCOPE_BUNDLE_ROLE_SCOPES["bundle:read_only"]
MEMBER_ROLE_SCOPES = frozenset(
    next(role["scopes"] for role in settings.SENTRY_ROLES if role["id"] == "member")
)
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# Non-read methods bundle:read_only may reach. Visits only update visit metadata, and generating
# a dashboard starts a Seer run that returns a draft without saving any dashboard.
READ_ONLY_BUNDLE_WRITE_EXCEPTIONS = {
    OrganizationDashboardVisitPermission,
    DiscoverSavedQueryVisitPermission,
    ExploreSavedQueryVisitPermission,
    GroupSearchViewVisitPermission,
    OrganizationDashboardGeneratePermission,
}


def test_read_only_bundle_scopes() -> None:
    assert READ_ONLY_BUNDLE == {
        "alerts:read",
        "dashboard:read",
        "saved_query:read",
        "seer:read",
        "team:read",
        "user_preference:read",
    }


def test_expand_adds_bundle_scopes() -> None:
    assert (
        expand_scope_bundles(["bundle:read_only", "event:read"])
        == {
            "bundle:read_only",
            "event:read",
        }
        | READ_ONLY_BUNDLE
    )


def test_expand_without_bundles() -> None:
    assert expand_scope_bundles(["org:read", "dashboard:write"]) == {"org:read", "dashboard:write"}


def test_expand_empty() -> None:
    assert expand_scope_bundles([]) == frozenset()


@override_settings(SENTRY_SCOPE_BUNDLES={"bundle:read_only": frozenset({"seer:read"})})
def test_expand_reads_current_bundle() -> None:
    assert expand_scope_bundles(["bundle:read_only"]) == {"bundle:read_only", "seer:read"}


@django_db_all
def test_authenticated_token_expands_bundles() -> None:
    token = AuthenticatedToken(kind="api_token", scopes=["bundle:read_only"])
    assert set(token.get_scopes()) == {"bundle:read_only"} | READ_ONLY_BUNDLE
    assert token.get_stored_scopes() == ["bundle:read_only"]


@pytest.mark.parametrize("bundle", sorted(settings.SENTRY_SCOPE_BUNDLES))
def test_bundles_are_scopes(bundle: str) -> None:
    assert bundle in settings.SENTRY_SCOPES
    bundle_scopes = settings.SENTRY_SCOPE_BUNDLES[bundle]
    assert bundle_scopes <= settings.SENTRY_SCOPES
    # Bundles don't nest, and only hold scopes whose meaning is settled.
    assert bundle_scopes.isdisjoint(settings.SENTRY_SCOPE_BUNDLES)
    assert bundle_scopes.isdisjoint(settings.DEPRECATED_SCOPES)


def test_bundles_not_granted_by_roles() -> None:
    for role in (*settings.SENTRY_ROLES, *settings.SENTRY_GRANULAR_ROLES):
        assert set(role["scopes"]).isdisjoint(settings.SENTRY_SCOPE_BUNDLES), role["id"]


def _endpoints() -> Iterator[type[Endpoint]]:
    for view_function in django.urls.get_resolver().reverse_dict.keys():
        view_class = getattr(view_function, "view_class", None)
        if view_class and issubclass(view_class, Endpoint):
            yield view_class


def _endpoint_permission_classes() -> Iterator[type[BasePermission]]:
    for view_class in _endpoints():
        yield from view_class.permission_classes


def _accepts_read_only_bundle_on_get(permission_class: type[BasePermission]) -> bool:
    scope_map = getattr(permission_class, "scope_map", None)
    return isinstance(scope_map, dict) and "bundle:read_only" in scope_map.get("GET", ())


def test_read_only_bundle_reaches_no_writes() -> None:
    writes: set[tuple[str, str, str]] = set()
    for permission_class in _endpoint_permission_classes():
        if permission_class in READ_ONLY_BUNDLE_WRITE_EXCEPTIONS:
            continue
        scope_map = getattr(permission_class, "scope_map", None)
        if not isinstance(scope_map, dict):
            continue
        writes.update(
            (permission_class.__qualname__, method, scope)
            for method, scopes in scope_map.items()
            if method not in READ_METHODS
            for scope in (READ_ONLY_BUNDLE | {"bundle:read_only"}) & set(scopes)
        )
    assert writes == set()


def test_bundle_endpoints_accept_a_scope_the_bundle_needs_from_roles() -> None:
    # A bundle stands in for an endpoint's own read scope, so the role scopes a member needs
    # before their bundle counts must include one the endpoint accepts.
    missing = {
        permission_class.__qualname__
        for permission_class in _endpoint_permission_classes()
        if _accepts_read_only_bundle_on_get(permission_class)
        and READ_ONLY_BUNDLE_ROLE_SCOPES.isdisjoint(getattr(permission_class, "scope_map")["GET"])
    }
    assert missing == set()


def test_bundle_endpoints_declare_their_permission_classes() -> None:
    # An endpoint gets the bundle only when it names it itself, not by subclassing one that does.
    inherited: set[str] = set()
    for view_class in _endpoints():
        if not any(_accepts_read_only_bundle_on_get(pc) for pc in view_class.permission_classes):
            continue
        # Compared by name: silo decorators can wrap the endpoint in a subclass.
        declaring_class = next(c for c in view_class.__mro__ if "permission_classes" in vars(c))
        if declaring_class.__qualname__ != view_class.__qualname__:
            inherited.add(view_class.__qualname__)
    assert inherited == set()


def test_every_bundle_has_role_scopes() -> None:
    assert settings.SENTRY_SCOPE_BUNDLE_ROLE_SCOPES.keys() == settings.SENTRY_SCOPE_BUNDLES.keys()


def test_member_scope_bundles() -> None:
    assert member_scope_bundles(MEMBER_ROLE_SCOPES, frozenset({"bundle:read_only"})) == {
        "bundle:read_only"
    }
    assert member_scope_bundles(MEMBER_ROLE_SCOPES, frozenset({"org:read"})) == frozenset()
    assert (
        member_scope_bundles(frozenset({"org:billing"}), frozenset({"bundle:read_only"}))
        == frozenset()
    )


@requires_snuba
class ReadOnlyBundleEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member_user = self.create_user()
        self.create_member(
            user=self.member_user, organization=self.organization, role="member", teams=[self.team]
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(self.member_user, scope_list=["bundle:read_only"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.plaintext_token}")
        self.group = self.create_group(project=self.project, short_id=self.project.next_short_id())
        self.short_id_url = reverse(
            "sentry-api-0-short-id-lookup",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "issue_id": self.group.qualified_short_id,
            },
        )

    def test_reads_endpoint_that_accepts_bundle(self) -> None:
        response = self.client.get(self.short_id_url)
        assert response.status_code == 200, response.content
        assert response.data["groupId"] == str(self.group.id)

    def test_cannot_write_to_endpoint_that_accepts_bundle(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"
        response = self.client.put(url, {"status": "resolved"})
        assert response.status_code == 403, response.content

    def test_cannot_read_endpoint_without_bundle(self) -> None:
        url = reverse("sentry-api-0-organization-projects", args=[self.organization.slug])
        response = self.client.get(url)
        assert response.status_code == 403, response.content

    @override_settings(
        SENTRY_SCOPE_BUNDLE_ROLE_SCOPES={"bundle:read_only": frozenset({"org:write"})}
    )
    def test_cannot_read_when_role_lacks_bundle_role_scopes(self) -> None:
        response = self.client.get(self.short_id_url)
        assert response.status_code == 403, response.content
