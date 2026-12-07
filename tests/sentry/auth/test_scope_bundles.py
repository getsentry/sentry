import django.urls
import pytest
from django.conf import settings
from django.test import override_settings

from sentry.api.base import Endpoint
from sentry.auth.scope_bundles import expand_scope_bundles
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
from sentry.replays.endpoints.project_replay_viewed_by import ReplayViewedByPermission
from sentry.seer.endpoints.issue_view_title_generate import IssueViewTitleGeneratePermission
from sentry.testutils.pytest.fixtures import django_db_all

READ_ONLY_BUNDLE = settings.SENTRY_SCOPE_BUNDLES["bundle:read_only"]
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# Non-read methods bundle:read_only may reach. Visits only update visit metadata, marking a replay
# viewed only records the viewer, and generating a dashboard or an issue view title starts a Seer
# run that returns a draft without saving anything.
READ_ONLY_BUNDLE_WRITE_EXCEPTIONS = {
    OrganizationDashboardVisitPermission,
    DiscoverSavedQueryVisitPermission,
    ExploreSavedQueryVisitPermission,
    GroupSearchViewVisitPermission,
    OrganizationDashboardGeneratePermission,
    IssueViewTitleGeneratePermission,
    ReplayViewedByPermission,
}


def test_read_only_bundle_scopes() -> None:
    assert READ_ONLY_BUNDLE == {
        "alerts:read",
        "dashboard:read",
        "replay:read",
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


def test_read_only_bundle_reaches_no_writes() -> None:
    writes: set[tuple[str, str, str]] = set()
    for view_function in django.urls.get_resolver().reverse_dict.keys():
        view_class = getattr(view_function, "view_class", None)
        if not (view_class and issubclass(view_class, Endpoint)):
            continue
        for permission_class in view_class.permission_classes:
            if permission_class in READ_ONLY_BUNDLE_WRITE_EXCEPTIONS:
                continue
            scope_map = getattr(permission_class, "scope_map", None)
            if not isinstance(scope_map, dict):
                continue
            writes.update(
                (permission_class.__qualname__, method, scope)
                for method, scopes in scope_map.items()
                if method not in READ_METHODS
                for scope in READ_ONLY_BUNDLE & set(scopes)
            )
    assert writes == set()
