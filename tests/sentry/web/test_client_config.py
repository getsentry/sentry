from __future__ import annotations

import urllib.parse
from collections.abc import Collection
from typing import Any
from unittest import mock

import pytest
from django.conf import settings
from django.core.cache import cache
from django.db import connections, router
from django.http import HttpRequest
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import get_resolver

from sentry import options
from sentry.auth.staff import Staff
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.models.organizationmapping import OrganizationMapping
from sentry.organizations.services.organization import organization_service
from sentry.silo.base import SiloMode
from sentry.testutils.cell import get_test_env_directory
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.features import Feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.requests import (
    RequestFactory,
    make_request,
    make_user_request,
    make_user_request_from_org,
    request_factory,
)
from sentry.testutils.silo import (
    assume_test_silo_mode_of,
    control_silo_test,
    create_test_cells,
    no_silo_test,
)
from sentry.types import cell
from sentry.users.models.user import User
from sentry.users.models.user_option import UserOption
from sentry.web.client_config import _needs_upgrade, get_client_config


@request_factory
def make_user_request_from_non_existant_org(
    org: Organization | None = None,
) -> tuple[HttpRequest, User]:
    request, user = make_user_request_from_org(org)
    # This is a non existant value that will fail lookup.
    request.session["activeorg"] = 47381
    return request, user


def make_user_request_from_org_with_auth_identities(
    org: Organization | None = None,
) -> tuple[HttpRequest, User]:
    request, user = make_user_request_from_org(org)
    with assume_test_silo_mode_of(Organization):
        org = Organization.objects.get_for_user_ids({user.id})[0]
    provider = AuthProvider.objects.create(
        organization_id=org.id, provider="google", config={"domain": "olddomain.com"}
    )
    AuthIdentity.objects.create(user=user, auth_provider=provider, ident="me@google.com", data={})
    return request, user


@request_factory
def none_request() -> None:
    return None


def create_test_localities(
    cells: tuple[cell.Cell, ...], single_tenants: Collection[str] = ()
) -> tuple[cell.Locality, ...]:
    return tuple(
        cell.Locality(
            name=c.name,
            cells=frozenset([c.name]),
            new_org_cell=c.name,
            visible=c.name not in single_tenants,
        )
        for c in cells
    )


multiregion_cells = create_test_cells("us", "eu", "acme")
multiregion_client_config_test = control_silo_test(
    cells=multiregion_cells,
    localities=create_test_localities(multiregion_cells, single_tenants={"acme"}),
    include_monolith_run=True,
)


@no_silo_test
@django_db_all
def test_client_config_default() -> None:
    cfg = get_client_config()
    assert cfg["sentryMode"] == "SELF_HOSTED"


@no_silo_test
@django_db_all
def test_sentry_frontend_sessions_v2_off_by_default() -> None:
    assert get_client_config()["sentryConfig"]["sessionsV2"] is False


@no_silo_test
@django_db_all
def test_sentry_frontend_sessions_v2_follows_option() -> None:
    with override_options({"sessions-v2.sentry-frontend.enabled": True}):
        assert get_client_config()["sentryConfig"]["sessionsV2"] is True


@no_silo_test
@django_db_all
@override_settings(SENTRY_SELF_HOSTED=True)
def test_self_hosted_version_reads_beacon_result() -> None:
    options.set("sentry:latest_version", "999.0.0")
    version = get_client_config()["version"]
    assert version["latest"] == "999.0.0"
    assert version["upgradeAvailable"] is True


@no_silo_test
@django_db_all
@override_settings(SENTRY_SELF_HOSTED=False)
def test_saas_version_ignores_stored_latest_version() -> None:
    options.set("sentry:latest_version", "999.0.0")
    version = get_client_config()["version"]
    assert version["latest"] == version["current"]
    assert version["upgradeAvailable"] is False


@no_silo_test
@django_db_all
@override_settings(SENTRY_SELF_HOSTED=False)
def test_saas_never_needs_upgrade_or_records_configured_version() -> None:
    options.delete("sentry:version-configured")
    assert _needs_upgrade() is False
    assert not options.isset("sentry:version-configured")


@multiregion_client_config_test
@django_db_all(transaction=True)
def test_client_config_in_silo_modes(subtests: pytest.Subtests) -> None:
    def normalize(value: dict[str, Any]) -> None:
        # Removing the region lists as it varies based on silo mode.
        # See Locality.to_url()
        value.pop("localities")
        value.pop("signupLocalities")
        value.pop("cells")
        value["links"].pop("regionUrl")

    # The factories create independent users and orgs, so the cases can share one
    # transactional DB setup instead of flushing every table per case.
    request_factories: list[RequestFactory] = [
        none_request,
        make_request,
        make_user_request,
        make_user_request_from_org,
        make_user_request_from_non_existant_org,
        make_user_request_from_org_with_auth_identities,
    ]
    for make_request_fn in request_factories:
        with subtests.test(msg=make_request_fn.__name__):
            cache.clear()
            request_ret = make_request_fn()
            if request_ret is not None:
                request, _ = request_ret
            else:
                request = None

            base_line = dict(get_client_config(request))
            normalize(base_line)
            cache.clear()

            for silo_mode in SiloMode:
                with override_settings(SILO_MODE=silo_mode):
                    result = dict(get_client_config(request))
                    normalize(result)
                    assert result == base_line
                    cache.clear()


@no_silo_test
@django_db_all(transaction=True)
def test_client_config_deleted_user() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    user.delete()

    result = get_client_config(request)
    assert result["isAuthenticated"] is False
    assert result["user"] is None


@no_silo_test
@django_db_all
def test_client_config_features() -> None:
    request, user = make_user_request_from_org()
    request.user = user
    result = get_client_config(request)

    assert "features" in result
    assert "organizations:create" in result["features"]
    assert "system:multi-region" not in result["features"]

    with (
        override_options({"auth.allow-registration": True}),
        Feature(
            {
                "auth:register": True,
                "system:multi-region": True,
            }
        ),
    ):
        result = get_client_config(request)

        assert "features" in result
        assert "system:multi-region" in result["features"]
        assert "auth:register" in result["features"]


def make_user_request_with_theme_variant_dark(value: str) -> HttpRequest:
    request, user = make_user_request_from_org()
    request.user = user
    UserOption.objects.set_value(user=user, key="theme_variant_dark", value=value)
    return request


@no_silo_test
@django_db_all
def test_client_config_theme_dark_with_theme_variants() -> None:
    request = make_user_request_with_theme_variant_dark("ash")

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["themeDark"] == "ash"


@no_silo_test
@django_db_all
def test_client_config_theme_dark_without_theme_variants() -> None:
    request = make_user_request_with_theme_variant_dark("ash")

    result = get_client_config(request)

    assert result["themeDark"] is None


@no_silo_test
@django_db_all
def test_client_config_theme_dark_default_variant() -> None:
    request = make_user_request_with_theme_variant_dark("default")

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["themeDark"] is None


@no_silo_test
@django_db_all
def test_client_config_theme_dark_unknown_variant() -> None:
    request = make_user_request_with_theme_variant_dark("retired")

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["themeDark"] is None


@no_silo_test
@django_db_all
def test_client_config_theme_dark_without_organization() -> None:
    request = make_user_request_with_theme_variant_dark("ash")
    del request.session["activeorg"]

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["lastOrganization"] is None
    assert result["themeDark"] is None


@no_silo_test
@django_db_all
def test_client_config_theme_dark_anonymous_user() -> None:
    request, user = make_request()
    request.user = user

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["themeDark"] is None


def make_user_request_with_theme(value: str) -> HttpRequest:
    request, user = make_user_request_from_org()
    request.user = user
    UserOption.objects.set_value(user=user, key="theme", value=value)
    return request


@no_silo_test
@django_db_all
def test_client_config_color_scheme_with_theme_variants() -> None:
    request = make_user_request_with_theme("dark")

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["colorScheme"] == "dark"


@no_silo_test
@django_db_all
def test_client_config_color_scheme_defaults_to_system() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["colorScheme"] == "system"


@no_silo_test
@django_db_all
def test_client_config_color_scheme_without_theme_variants() -> None:
    request = make_user_request_with_theme("dark")

    result = get_client_config(request)

    assert result["colorScheme"] is None


@no_silo_test
@django_db_all
def test_client_config_color_scheme_without_organization() -> None:
    request = make_user_request_with_theme("dark")
    del request.session["activeorg"]

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["lastOrganization"] is None
    assert result["colorScheme"] is None


@no_silo_test
@django_db_all
def test_client_config_color_scheme_anonymous_user() -> None:
    request, user = make_request()
    request.user = user

    with Feature("organizations:theme-variants"):
        result = get_client_config(request)

    assert result["colorScheme"] is None


@no_silo_test
@django_db_all
def test_client_config_default_locality_data() -> None:
    request, user = make_user_request_from_org()
    request.user = user
    result = get_client_config(request)

    assert len(result["localities"]) == 1
    localities = result["localities"]
    assert localities[0]["name"] == settings.SENTRY_FALLBACK_CELL
    assert localities[0]["url"] == options.get("system.url-prefix")
    assert len(result["signupLocalities"]) == 1
    assert result["signupLocalities"] == [settings.SENTRY_FALLBACK_CELL]

    assert len(result["cells"]) == 0, "No staff session"


@no_silo_test
@django_db_all
def test_client_config_empty_region_data() -> None:
    region_directory = cell.load_from_config([], [])

    # Usually, we would want to use other testutils functions rather than calling
    # `swap_state` directly. We make an exception here in order to test the default
    # region data that `load_from_config` fills in.
    with get_test_env_directory().swap_state(tuple(region_directory.cells)):
        request, user = make_user_request_from_org()
        request.user = user
        result = get_client_config(request)

    assert len(result["cells"]) == 0, "no staff session"
    assert len(result["localities"]) == 1
    assert len(result["signupLocalities"]) == 1

    localities = result["localities"]
    assert localities[0]["name"] == settings.SENTRY_FALLBACK_CELL
    assert localities[0]["url"] == options.get("system.url-prefix")
    assert result["signupLocalities"][0] == localities[0]["name"]


@multiregion_client_config_test
@django_db_all
def test_client_config_with_region_data() -> None:
    request, user = make_user_request_from_org()
    request.user = user
    result = get_client_config(request)

    assert len(result["cells"]) == 0, "no staff session"
    assert len(result["localities"]) == 2
    localities = result["localities"]
    assert {r["name"] for r in localities} == {"eu", "us"}


hidden_cells = [
    cell.Cell(
        name="us",
        snowflake_id=1,
        address="https//us.testserver",
    ),
    cell.Cell(
        name="eu",
        snowflake_id=5,
        address="https//eu.testserver",
        visible=False,
    ),
]


@control_silo_test(cells=hidden_cells, include_monolith_run=True)
@django_db_all
def test_client_config_with_hidden_region_data() -> None:
    request, user = make_user_request_from_org()
    request.user = user
    result = get_client_config(request)

    assert len(result["localities"]) == 1
    localities = result["localities"]
    assert {r["name"] for r in localities} == {"us"}


@control_silo_test(cells=hidden_cells)
@django_db_all
def test_client_config_with_hidden_cell_membership() -> None:
    request, user = make_user_request_from_org()

    Factories.create_organization(slug="acme-co", owner=user, cell="eu")
    request.user = user

    result = get_client_config(request)

    # Localities (customer facing) don't include hidden cells/localities
    assert len(result["localities"]) == 1
    localities = result["localities"]
    assert [r["name"] for r in localities] == ["us"]

    # signup localities don't include hidden items;
    assert result["signupLocalities"] == ["us"]

    # Cell list is hidden for regular users.
    assert len(result["cells"]) == 0


@control_silo_test(cells=create_test_cells("us", "ja", "eu"))
@django_db_all
def test_client_config_with_staff_session_fills_cells_and_cells_are_sorted() -> None:
    request, user = make_user_request_from_org()
    user.is_staff = True
    request.user = user

    # Simulate an active staff session
    staff = Staff(request)
    staff.set_logged_in(user)
    setattr(request, "staff", staff)

    result = get_client_config(request)

    assert len(result["localities"]) == 3
    localities = result["localities"]
    # default historical cell (us) is first
    assert [r["name"] for r in localities] == ["us", "eu", "ja"]

    assert len(result["cells"]) == 3
    cells = result["cells"]
    # historical cell (us) is first, then other cells alphabetical
    assert [r["name"] for r in cells] == ["us", "eu", "ja"]
    assert [r["locality_url"] for r in cells] == [
        "http://us.testserver",
        "http://eu.testserver",
        "http://ja.testserver",
    ]


@control_silo_test(cells=hidden_cells)
@django_db_all
def test_client_config_with_staff_session_includes_hidden_cells() -> None:
    request, user = make_user_request_from_org()
    user.is_staff = True
    request.user = user

    # Simulate an active staff session
    staff = Staff(request)
    staff.set_logged_in(user)
    setattr(request, "staff", staff)

    result = get_client_config(request)

    # Localities (customer facing) don't include hidden cells/localities
    assert len(result["localities"]) == 1
    localities = result["localities"]
    assert [r["name"] for r in localities] == ["us"]

    # Cells list includes hidden items last
    assert len(result["cells"]) == 2
    cells = result["cells"]
    assert [r["name"] for r in cells] == ["us", "eu"]


@multiregion_client_config_test
@django_db_all
def test_client_config_links_regionurl() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    with override_settings(SILO_MODE=SiloMode.CELL, SENTRY_LOCAL_CELL="us"):
        result = get_client_config(request)
        assert result["links"]
        assert result["links"]["regionUrl"] == "http://us.testserver"

    with override_settings(SILO_MODE=SiloMode.CONTROL, SENTRY_LOCAL_CELL=None):
        result = get_client_config(request)
        assert result["links"]
        assert result["links"]["regionUrl"] == "http://us.testserver"

    with override_settings(SILO_MODE=SiloMode.MONOLITH, SENTRY_LOCAL_CELL="eu"):
        result = get_client_config(request)
        assert result["links"]
        assert result["links"]["regionUrl"] == "http://eu.testserver"


display_order_cells = create_test_cells("us", "eu", "acme", "de", "apac")


@control_silo_test(
    cells=display_order_cells,
    localities=create_test_localities(display_order_cells, single_tenants={"acme"}),
    include_monolith_run=True,
)
@django_db_all
def test_client_config_region_display_order() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    Factories.create_organization(slug="acme-co", owner=user)
    mapping = OrganizationMapping.objects.get(slug="acme-co")
    mapping.update(cell_name="acme")

    result = get_client_config(request)
    locality_names = [locality["name"] for locality in result["localities"]]
    # single-tenants are not in the public list.
    assert locality_names == ["us", "apac", "de", "eu"]


@multiregion_client_config_test
@django_db_all
def test_client_config_links_with_priority_org() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    org = Factories.create_organization()
    Factories.create_member(organization=org, user=user)

    org_context = organization_service.get_organization_by_slug(
        slug=org.slug, only_visible=False, user_id=user.id
    )

    # we want the org context to have priority over the active org
    assert request.session["activeorg"] != org.slug

    with override_settings(SILO_MODE=SiloMode.CELL, SENTRY_LOCAL_CELL="us"):
        result = get_client_config(request, org_context)
        assert result["links"]
        assert result["links"]["regionUrl"] == "http://us.testserver"
        assert result["links"]["organizationUrl"] == f"http://{org.slug}.testserver"

    with override_settings(SILO_MODE=SiloMode.CONTROL, SENTRY_LOCAL_CELL=None):
        result = get_client_config(request, org_context)
        assert result["links"]
        assert result["links"]["regionUrl"] == "http://us.testserver"
        assert result["links"]["organizationUrl"] == f"http://{org.slug}.testserver"


@django_db_all
def test_project_key_default() -> None:
    organization = Factories.create_organization(name="test-org")
    project = Factories.create_project(organization=organization)
    project_key = Factories.create_project_key(project)
    assert project_key.dsn_public

    with override_settings(SENTRY_PROJECT=project.id):
        assert get_client_config()["dsn"] == project_key.dsn_public


@no_silo_test
@django_db_all
def test_client_config_no_preload_data_if_accept_invitation_view() -> None:
    request, user = make_user_request_from_org()
    request.user = user

    member = Factories.create_member(
        user=None,
        email=user.email,
        organization=Factories.create_organization(name="test-org"),
        role="owner",
    )
    invite_url = member.get_invite_link()
    assert invite_url is not None
    invite_path = urllib.parse.urlparse(invite_url).path
    resolver = get_resolver()
    request.path = invite_path
    request.resolver_match = resolver.resolve(invite_path)

    client_config = get_client_config(request)

    assert client_config["shouldPreloadData"] is False


@no_silo_test
@django_db_all
@pytest.mark.parametrize("path", ["/auth/login/", "/auth/login/test-org/"])
def test_client_config_no_preload_data_on_login_views(path: str) -> None:
    request, user = make_user_request_from_org()
    request.user = user
    request.path = path
    request.resolver_match = get_resolver().resolve(path)

    client_config = get_client_config(request)

    assert client_config["shouldPreloadData"] is False


# Option lookups are excluded from query counts as they are generally cached in production
# but might not be in tests.
_OPTION_TABLES = ('"sentry_option"', '"sentry_controloption"')


def count_non_option_queries(queries: CaptureQueriesContext) -> int:
    return sum(
        not any(f"FROM {table}" in query["sql"] for table in _OPTION_TABLES)
        for query in queries.captured_queries
    )


def get_client_config_query_counts() -> tuple[int, int]:
    """
    Render the client config for a superuser with an active organization, and return
    the number of (control, cell) queries made.
    """
    request, user = make_user_request_from_org()
    user.update(is_superuser=True)
    request.user = user

    # Give the superuser org resources so that loading them shows up in the query count.
    superuser_org = Factories.create_organization()
    superuser_team = Factories.create_team(superuser_org)
    Factories.create_project(superuser_org, teams=[superuser_team])
    cache.clear()

    with (
        mock.patch("sentry.auth.superuser.SUPERUSER_ORG_ID", superuser_org.id),
        CaptureQueriesContext(connections[router.db_for_read(User)]) as control_queries,
        CaptureQueriesContext(connections[router.db_for_read(Organization)]) as cell_queries,
    ):
        result = get_client_config(request)

    # Ensure the code paths that issue queries were exercised.
    assert result["lastOrganization"] == request.session["activeorg"]
    assert result["links"]["superuserUrl"] == f"http://{superuser_org.slug}.testserver"
    assert result["user"] is not None

    return count_non_option_queries(control_queries), count_non_option_queries(cell_queries)


# Render in autocommit like a normal request. An outer test transaction bypasses
# the organization option caches and inflates the query counts in both modes.
@no_silo_test
@django_db_all(transaction=True)
def test_client_config_query_count_monolith() -> None:
    # Adding queries to client_config adds them to every HTML page that is rendered.
    # Be careful adding more queries here.
    assert get_client_config_query_counts() == (10, 6)


@control_silo_test(cells=create_test_cells("us", "eu"))
@django_db_all(transaction=True)
def test_client_config_query_count_control() -> None:
    # Control mode additionally reads OrganizationMapping to route RPC calls to the cell.
    assert get_client_config_query_counts() == (12, 6)
