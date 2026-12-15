from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import override_settings
from django.urls import reverse

from sentry import audit_log
from sentry.dashboards.endpoints.organization_dashboards import (
    PREBUILT_DASHBOARDS,
    PrebuiltDashboardId,
)
from sentry.models.dashboard import (
    Dashboard,
    DashboardFavoriteUser,
    DashboardLastVisited,
    DashboardRevision,
)
from sentry.models.dashboard_widget import (
    DashboardWidget,
    DashboardWidgetDisplayTypes,
    DashboardWidgetQuery,
    DashboardWidgetTypes,
)
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_org_audit_log_exists
from sentry.testutils.cases import APITestCase, OrganizationDashboardWidgetTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


class OrganizationDashboardsTest(OrganizationDashboardWidgetTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.dashboard_2 = Dashboard.objects.create(
            title="Dashboard 2", created_by_id=self.user.id, organization=self.organization
        )
        DashboardWidget.objects.create(
            dashboard=self.dashboard_2,
            title="Widget 1",
            display_type=DashboardWidgetDisplayTypes.LINE_CHART,
            widget_type=DashboardWidgetTypes.DISCOVER,
            interval="1d",
        )

    def assert_equal_dashboards(self, dashboard: Dashboard, data: Mapping[str, Any]) -> None:
        assert data["id"] == str(dashboard.id)
        assert data["title"] == dashboard.title
        assert data["createdBy"]["id"] == str(dashboard.created_by_id)

        widgets = self.get_widgets(dashboard.id)
        widget_displays = []
        for widget in widgets:
            widget_displays.append(DashboardWidgetDisplayTypes.get_type_name(widget.display_type))

        assert data["widgetDisplay"] == widget_displays

        filters = dashboard.get_filters()
        if filters and filters.get("projects"):
            assert data.get("projects") == filters["projects"]

        assert "widgets" not in data

    def test_get(self) -> None:
        response = self.do_request("get", self.url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 2

        self.assert_equal_dashboards(self.dashboard, response.data[0])
        self.assert_equal_dashboards(self.dashboard_2, response.data[1])

    def test_get_query(self) -> None:
        dashboard = Dashboard.objects.create(
            title="Dashboard 11", created_by_id=self.user.id, organization=self.organization
        )
        response = self.do_request("get", self.url, data={"query": "1"})
        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        self.assert_equal_dashboards(self.dashboard, response.data[0])
        self.assert_equal_dashboards(dashboard, response.data[1])

    def test_get_query_no_results(self) -> None:
        response = self.do_request("get", self.url, data={"query": "not-in-there"})
        assert response.status_code == 200, response.content
        assert len(response.data) == 0

    def _dashboard_with_query(self, title: str, **query_kwargs: object) -> Dashboard:
        dashboard = Dashboard.objects.create(
            title=title, created_by_id=self.user.id, organization=self.organization
        )
        widget = self.create_dashboard_widget(dashboard=dashboard, title=title)
        self.create_dashboard_widget_query(widget=widget, order=0, **query_kwargs)
        return dashboard

    def _formula_titles(self, formula: str = "formula.apdex") -> set[str]:
        with self.feature("organizations:explore-saved-formulas"):
            response = self.do_request("get", self.url, data={"formula": formula})
        assert response.status_code == 200, response.content
        return {dashboard["title"] for dashboard in response.data}

    def test_get_filters_by_formula_aggregate(self) -> None:
        dashboard = self._dashboard_with_query(
            "Formula dashboard",
            aggregates=["formula.apdex(span.duration,300)"],
            fields=["span.duration"],
            columns=[],
            conditions="",
        )

        assert self._formula_titles() == {dashboard.title}

    def test_get_filters_by_formula_condition(self) -> None:
        dashboard = self._dashboard_with_query(
            "Formula condition dashboard",
            aggregates=["count()"],
            fields=["count()"],
            columns=[],
            conditions="formula.apdex(span.duration,300):>0.7",
        )

        assert self._formula_titles() == {dashboard.title}

    def test_get_formula_filter_ignores_fields(self) -> None:
        self._dashboard_with_query(
            "Formula in fields",
            aggregates=["count()"],
            fields=["formula.apdex(span.duration,300)"],
            columns=[],
            conditions="",
        )

        assert self._formula_titles() == set()

    def test_get_formula_filter_ignores_columns(self) -> None:
        self._dashboard_with_query(
            "Formula in columns",
            aggregates=["count()"],
            fields=["count()"],
            columns=["formula.apdex(span.duration,300)"],
            conditions="",
        )

        assert self._formula_titles() == set()

    def test_get_formula_filter_ignores_similar_name(self) -> None:
        self._dashboard_with_query(
            "Similar formula name",
            aggregates=["formula.apdex_score(span.duration,300)"],
            fields=["span.duration"],
            columns=[],
            conditions="",
        )

        assert self._formula_titles() == set()

    def test_get_formula_filter_ignores_similar_condition(self) -> None:
        self._dashboard_with_query(
            "Similar dashboard",
            aggregates=["count()"],
            fields=["count()"],
            columns=[],
            conditions="field:formula.apdex(span.duration,300)",
        )

        assert self._formula_titles() == set()

    def test_get_formula_filter_rejects_invalid_prefix(self) -> None:
        with self.feature("organizations:explore-saved-formulas"):
            response = self.do_request("get", self.url, data={"formula": "not-a-formula"})
        assert response.status_code == 400, response.content

    def test_get_sortby(self) -> None:
        Dashboard.objects.create(
            title="A", created_by_id=self.user.id, organization=self.organization
        )

        sort_options = {
            "dateCreated": True,
            "-dateCreated": False,
            "title": True,
            "-title": False,
        }
        for sorting, forward_sort in sort_options.items():
            response = self.client.get(self.url, data={"sort": sorting})
            assert response.status_code == 200

            # Ignoring the prebuilt query (date created is empty)
            values = [row[sorting.strip("-")] for row in response.data if row["dateCreated"]]
            if not forward_sort:
                values = list(reversed(values))
            assert list(sorted(values)) == values

    def test_get_sortby_most_popular(self) -> None:
        Dashboard.objects.create(
            title="A",
            created_by_id=self.user.id,
            organization=self.organization,
            visits=3,
            last_visited=before_now(minutes=5),
        )

        for forward_sort in [True, False]:
            sorting = "mostPopular" if forward_sort else "-mostPopular"
            response = self.client.get(self.url, data={"sort": sorting})

            assert response.status_code == 200
            values = [row["title"] for row in response.data]
            expected = ["A", "Dashboard 2", "Dashboard 1"]

            if not forward_sort:
                expected = ["Dashboard 2", "Dashboard 1", "A"]

            assert values == expected

    def test_get_sortby_recently_viewed(self) -> None:
        dashboard_a = Dashboard.objects.create(
            title="A",
            created_by_id=self.user.id,
            organization=self.organization,
            visits=3,
        )
        for dashboard, minutes_ago in (
            (self.dashboard, 5),
            (self.dashboard_2, 1),
            (dashboard_a, 10),
        ):
            DashboardLastVisited.objects.create(
                user_id=self.user.id,
                dashboard=dashboard,
                last_visited=before_now(minutes=minutes_ago),
            )

        for forward_sort in [True, False]:
            sorting = "recentlyViewed" if forward_sort else "-recentlyViewed"
            response = self.client.get(self.url, data={"sort": sorting})

            assert response.status_code == 200
            values = [row["title"] for row in response.data]
            expected = ["Dashboard 2", "Dashboard 1", "A"]

            if not forward_sort:
                expected = list(reversed(expected))

            assert values == expected

    def test_get_sortby_mydashboards(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)

        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        Dashboard.objects.create(title="A", created_by_id=user_1.id, organization=self.organization)
        Dashboard.objects.create(title="B", created_by_id=user_2.id, organization=self.organization)

        response = self.client.get(self.url, data={"sort": "mydashboards"})
        assert response.status_code == 200, response.content

        values = [int(row["createdBy"]["id"]) for row in response.data if row["dateCreated"]]
        assert values == [self.user.id, self.user.id, user_2.id, user_1.id]

    def test_get_sortby_mydashboards_and_recently_viewed(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        dashboard_3 = Dashboard.objects.create(
            title="Dashboard 3",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Dashboard 4",
            created_by_id=user_2.id,
            organization=self.organization,
        )
        dashboard_5 = Dashboard.objects.create(
            title="Dashboard 5",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        dashboard_6 = Dashboard.objects.create(
            title="Dashboard 6",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        # Only this user's own visits order the results, so the dashboards they
        # never visited (3 and 4) sort last within their group.
        for dashboard, minutes_ago in (
            (dashboard_6, 0),
            (self.dashboard_2, 1),
            (self.dashboard, 2),
            (dashboard_5, 5),
            (dashboard_3, 0),
        ):
            DashboardLastVisited.objects.create(
                user_id=self.user.id,
                dashboard=dashboard,
                last_visited=before_now(minutes=minutes_ago),
            )

        response = self.client.get(self.url, data={"sort": "myDashboardsAndRecentlyViewed"})
        assert response.status_code == 200, response.content

        values = [row["title"] for row in response.data]
        assert values == [
            "Dashboard 6",
            "Dashboard 2",
            "Dashboard 1",
            "Dashboard 5",
            "Dashboard 3",
            "Dashboard 4",
        ]

    def test_get_sortby_mydashboards_with_owner_name(self) -> None:
        user_1 = self.create_user(username="user_1", name="Cat")
        self.create_member(organization=self.organization, user=user_1)

        user_2 = self.create_user(username="user_2", name="Pineapple")
        self.create_member(organization=self.organization, user=user_2)

        user_3 = self.create_user(username="user_3", name="Banana")
        self.create_member(organization=self.organization, user=user_3)

        user_4 = self.create_user(username="user_4", name="Aapple")
        self.create_member(organization=self.organization, user=user_4)

        Dashboard.objects.create(title="A", created_by_id=user_1.id, organization=self.organization)
        Dashboard.objects.create(title="B", created_by_id=user_2.id, organization=self.organization)
        Dashboard.objects.create(title="C", created_by_id=user_3.id, organization=self.organization)
        Dashboard.objects.create(title="D", created_by_id=user_4.id, organization=self.organization)
        Dashboard.objects.create(title="E", created_by_id=user_2.id, organization=self.organization)
        Dashboard.objects.create(title="F", created_by_id=user_1.id, organization=self.organization)

        self.login_as(user_1)
        response = self.client.get(self.url, data={"sort": "mydashboards"})
        assert response.status_code == 200, response.content

        values = [row["createdBy"]["name"] for row in response.data if row["dateCreated"]]
        assert values == [
            "Cat",
            "Cat",
            "admin@localhost",  # name is empty
            "admin@localhost",
            "Aapple",
            "Banana",
            "Pineapple",
            "Pineapple",
        ]

        # descending
        response = self.client.get(self.url, data={"sort": "-mydashboards"})
        assert response.status_code == 200, response.content

        values = [row["createdBy"]["name"] for row in response.data if row["dateCreated"]]
        assert values == [
            "Cat",
            "Cat",
            "Pineapple",
            "Pineapple",
            "Banana",
            "Aapple",
            "admin@localhost",  # name is empty
            "admin@localhost",
        ]

    def test_get_only_favorites_no_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        dashboard_4 = Dashboard.objects.create(
            title="Dashboard 4",
            created_by_id=user_2.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_4.favorited_by = [user_1.id, user_2.id]
        dashboard_3 = Dashboard.objects.create(
            title="Dashboard 3",
            created_by_id=user_1.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_3.favorited_by = [user_1.id]
        dashboard_5 = Dashboard.objects.create(
            title="Dashboard 5",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_5.favorited_by = [user_1.id]
        dashboard_6 = Dashboard.objects.create(
            title="Dashboard 6",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_6.favorited_by = [user_2.id]

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "onlyFavorites"})
        assert response.status_code == 200, response.content

        values = [row["title"] for row in response.data]
        # sorted by title by default
        assert values == ["Dashboard 3", "Dashboard 4", "Dashboard 5"]

    def test_get_only_favorites_ordered_by_position(self) -> None:
        d_a = Dashboard.objects.create(
            title="Alpha", created_by_id=self.user.id, organization=self.organization
        )
        d_b = Dashboard.objects.create(
            title="Bravo", created_by_id=self.user.id, organization=self.organization
        )
        d_c = Dashboard.objects.create(
            title="Charlie", created_by_id=self.user.id, organization=self.organization
        )
        d_a.favorited_by = [self.user.id]
        d_b.favorited_by = [self.user.id]
        d_c.favorited_by = [self.user.id]
        # Reorder so position order is Charlie, Alpha, Bravo (not title order)
        DashboardFavoriteUser.objects.reorder_favorite_dashboards(
            organization=self.organization,
            user_id=self.user.id,
            new_dashboard_positions=[d_c.id, d_a.id, d_b.id],
        )
        self.login_as(self.user)
        response = self.client.get(self.url, data={"filter": "onlyFavorites"})
        assert response.status_code == 200, response.content
        assert [row["title"] for row in response.data] == ["Charlie", "Alpha", "Bravo"]

    def test_get_only_favorites_with_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        dashboard_4 = Dashboard.objects.create(
            title="Dashboard 4",
            created_by_id=user_2.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_4.favorited_by = [user_1.id, user_2.id]
        dashboard_3 = Dashboard.objects.create(
            title="Dashboard 3",
            created_by_id=user_1.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_3.favorited_by = [user_1.id]
        dashboard_5 = Dashboard.objects.create(
            title="Dashboard 5",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_5.favorited_by = [user_1.id]
        dashboard_6 = Dashboard.objects.create(
            title="Dashboard 7",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_6.favorited_by = [user_2.id]
        dashboard_7 = Dashboard.objects.create(
            title="Dashboard 6",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_7.favorited_by = [user_2.id]

        self.login_as(user_1)
        response = self.client.get(
            self.url, data={"filter": "onlyFavorites", "sort": "dateCreated"}
        )
        assert response.status_code == 200, response.content

        values = [row["title"] for row in response.data]
        assert values == ["Dashboard 4", "Dashboard 3", "Dashboard 5"]

    def test_get_only_favorites_explicit_sort_overrides_position(self) -> None:
        d_a = Dashboard.objects.create(
            title="Alpha", created_by_id=self.user.id, organization=self.organization
        )
        d_b = Dashboard.objects.create(
            title="Bravo", created_by_id=self.user.id, organization=self.organization
        )
        d_c = Dashboard.objects.create(
            title="Charlie", created_by_id=self.user.id, organization=self.organization
        )
        d_a.favorited_by = [self.user.id]
        d_b.favorited_by = [self.user.id]
        d_c.favorited_by = [self.user.id]
        # Reorder positions to the reverse of dateCreated order
        DashboardFavoriteUser.objects.reorder_favorite_dashboards(
            organization=self.organization,
            user_id=self.user.id,
            new_dashboard_positions=[d_c.id, d_b.id, d_a.id],
        )
        self.login_as(self.user)
        response = self.client.get(
            self.url, data={"filter": "onlyFavorites", "sort": "dateCreated"}
        )
        assert response.status_code == 200, response.content
        # Explicit sort wins over per-user position order
        assert [row["title"] for row in response.data] == ["Alpha", "Bravo", "Charlie"]

    def test_get_exclude_favorites_with_no_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        dashboard_4 = Dashboard.objects.create(
            title="Dashboard 4",
            created_by_id=user_2.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_4.favorited_by = [user_1.id, user_2.id]
        dashboard_3 = Dashboard.objects.create(
            title="Dashboard 3",
            created_by_id=user_1.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_3.favorited_by = [user_1.id]
        dashboard_7 = Dashboard.objects.create(
            title="Dashboard 7",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_7.favorited_by = [user_2.id]
        dashboard_5 = Dashboard.objects.create(
            title="Dashboard 5",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_5.favorited_by = [user_1.id]
        dashboard_6 = Dashboard.objects.create(
            title="Dashboard 6",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_6.favorited_by = [user_2.id]

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "excludeFavorites"})
        assert response.status_code == 200, response.content

        values = [row["title"] for row in response.data]
        # sorted by title by default
        assert values == ["Dashboard 1", "Dashboard 2", "Dashboard 6", "Dashboard 7"]

    def test_get_exclude_favorites_with_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        dashboard_4 = Dashboard.objects.create(
            title="Dashboard 4",
            created_by_id=user_2.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_4.favorited_by = [user_1.id, user_2.id]
        dashboard_3 = Dashboard.objects.create(
            title="Dashboard 3",
            created_by_id=user_1.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_3.favorited_by = [user_1.id]
        dashboard_7 = Dashboard.objects.create(
            title="Dashboard 7",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_7.favorited_by = [user_2.id]
        dashboard_5 = Dashboard.objects.create(
            title="Dashboard 5",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=5),
        )
        dashboard_5.favorited_by = [user_1.id]
        dashboard_6 = Dashboard.objects.create(
            title="Dashboard 6",
            created_by_id=self.user.id,
            organization=self.organization,
            last_visited=before_now(minutes=0),
        )
        dashboard_6.favorited_by = [user_2.id]

        self.login_as(user_1)
        response = self.client.get(
            self.url, data={"filter": "excludeFavorites", "sort": "dateCreated"}
        )
        assert response.status_code == 200, response.content

        values = [row["title"] for row in response.data]
        assert values == ["Dashboard 1", "Dashboard 2", "Dashboard 7", "Dashboard 6"]

    def test_pin_favorites_with_my_dashboards_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)

        Dashboard.objects.create(
            title="Dashboard A",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        dashboard_B = Dashboard.objects.create(
            title="Dashboard B",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        dashboard_C = Dashboard.objects.create(
            title="Dashboard C",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        dashboard_D = Dashboard.objects.create(
            title="Dashboard D",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        dashboard_E = Dashboard.objects.create(
            title="Dashboard E",
            created_by_id=user_1.id,
            organization=self.organization,
        )

        dashboard_B.favorited_by = [self.user.id]
        dashboard_D.favorited_by = [self.user.id, user_1.id]
        dashboard_E.favorited_by = [self.user.id]
        dashboard_C.favorited_by = [user_1.id]

        response = self.client.get(self.url, data={"sort": "mydashboards", "pin": "favorites"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == [
            # favorites
            "Dashboard D",  # self.user's favorite
            "Dashboard E",  # user_1's dashboard
            "Dashboard B",  # user_1's dashboard
            # other dashboards
            "Dashboard A",  # self.user's dashboard
            "Dashboard 2",  # self.user's dashboard
            "Dashboard 1",  # self.user's dashboard
            "Dashboard C",  # user_1's dashbaord
        ]

    def test_pin_favorites_with_my_date_created_sort(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)

        Dashboard.objects.create(
            title="Dashboard A",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        dashboard_B = Dashboard.objects.create(
            title="Dashboard B",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        dashboard_C = Dashboard.objects.create(
            title="Dashboard C",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        dashboard_D = Dashboard.objects.create(
            title="Dashboard D",
            created_by_id=self.user.id,
            organization=self.organization,
        )
        dashboard_E = Dashboard.objects.create(
            title="Dashboard E",
            created_by_id=user_1.id,
            organization=self.organization,
        )

        dashboard_B.favorited_by = [self.user.id, user_1.id]
        dashboard_D.favorited_by = [self.user.id]
        dashboard_E.favorited_by = [self.user.id]
        dashboard_C.favorited_by = [user_1.id]

        response = self.client.get(self.url, data={"sort": "dateCreated", "pin": "favorites"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == [
            # favorites
            "Dashboard B",
            "Dashboard D",
            "Dashboard E",
            # other dashboards
            "Dashboard 1",
            "Dashboard 2",
            "Dashboard A",
            "Dashboard C",
        ]

    def test_get_owned_dashboards(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        Dashboard.objects.create(
            title="Dashboard User 1",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Dashboard User 2",
            created_by_id=user_2.id,
            organization=self.organization,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "owned"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Dashboard User 1"]

        self.login_as(user_2)
        response = self.client.get(self.url, data={"filter": "owned"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Dashboard User 2"]

    def test_get_owned_dashboards_across_organizations(self) -> None:
        user_1 = self.create_user(username="user_1")

        # The test user is a member of both orgs.
        other_org = self.create_organization(name="Other Org")
        self.create_member(organization=other_org, user=user_1)
        self.create_member(organization=self.organization, user=user_1)

        Dashboard.objects.create(
            title="Initial dashboard",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Other org dashboard",
            created_by_id=user_1.id,
            organization=other_org,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "owned"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Initial dashboard"]

    def test_get_multiple_filters_owned_and_exclude_prebuilt(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        Dashboard.objects.create(
            title="User 1 Custom",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="User 2 Custom",
            created_by_id=user_2.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="User 1 Prebuilt",
            created_by_id=None,
            organization=self.organization,
            prebuilt_id=1,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": ["owned", "excludePrebuilt"]})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["User 1 Custom"]

    def test_get_multiple_filters_single_filter(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        Dashboard.objects.create(
            title="User 1 Dashboard",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="User 2 Dashboard",
            created_by_id=user_2.id,
            organization=self.organization,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": ["owned"]})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["User 1 Dashboard"]

    def test_get_multiple_filters_favorites_and_owned(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)

        owned_fav = Dashboard.objects.create(
            title="Owned and Favorited",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Owned Not Favorited",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        other_fav = Dashboard.objects.create(
            title="Other Favorited",
            created_by_id=self.user.id,
            organization=self.organization,
        )

        DashboardFavoriteUser.objects.insert_favorite_dashboard(
            organization=self.organization, user_id=user_1.id, dashboard=owned_fav
        )
        DashboardFavoriteUser.objects.insert_favorite_dashboard(
            organization=self.organization, user_id=user_1.id, dashboard=other_fav
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": ["onlyFavorites", "owned"]})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Owned and Favorited"]

    def test_get_owned_dashboards_can_pin_starred_at_top(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        Dashboard.objects.create(
            title="Dashboard User 1",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        starred_dashboard = Dashboard.objects.create(
            title="Starred dashboard",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Dashboard User 2",
            created_by_id=user_2.id,
            organization=self.organization,
        )

        # Add the starred dashboard to the user's favorites.
        DashboardFavoriteUser.objects.insert_favorite_dashboard(
            organization=self.organization,
            user_id=user_1.id,
            dashboard=starred_dashboard,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "owned", "pin": "favorites"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Starred dashboard", "Dashboard User 1"]

    def test_get_shared_dashboards(self) -> None:
        user_1 = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=user_1)
        user_2 = self.create_user(username="user_2")
        self.create_member(organization=self.organization, user=user_2)

        # Clean up existing dashboards setup.
        Dashboard.objects.all().delete()

        Dashboard.objects.create(
            title="Dashboard User 1",
            created_by_id=user_1.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Dashboard User 2",
            created_by_id=user_2.id,
            organization=self.organization,
        )

        self.login_as(user_1)
        response = self.client.get(self.url, data={"filter": "shared"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Dashboard User 2"]

        self.login_as(user_2)
        response = self.client.get(self.url, data={"filter": "shared"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Dashboard User 1"]

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature(
        [
            "organizations:dashboards-prebuilt-insights-dashboards",
        ]
    )
    def test_service_account_owns_no_dashboards(self) -> None:
        service_account = self.create_service_account(organization=self.organization)
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        with patch(
            "sentry.dashboards.endpoints.organization_dashboards.sentry_sdk.capture_exception"
        ) as capture_exception:
            response = self.client.get(
                self.url,
                {"filter": "owned", "sort": "mydashboards", "pin": "favorites"},
                HTTP_X_VIEWER_CONTEXT=viewer_context,
            )
        assert response.status_code == 200, response.content
        assert response.data == []
        capture_exception.assert_not_called()

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_lists_dashboards(self) -> None:
        service_account = self.create_service_account(organization=self.organization)
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            self.url, {"sort": "title"}, HTTP_X_VIEWER_CONTEXT=viewer_context
        )
        assert response.status_code == 200, response.content
        titles = [row["title"] for row in response.data]
        assert titles[:2] == ["Dashboard 1", "Dashboard 2"]
        assert not any(row["isFavorited"] for row in response.data)

    def test_get_shared_dashboards_across_organizations(self) -> None:
        # The test user is a member of just the single org.
        test_user = self.create_user(username="user_1")
        self.create_member(organization=self.organization, user=test_user)

        # The other test user is a member of both orgs.
        other_user = self.create_user(username="other_user")
        other_org = self.create_organization(name="Other Org")
        self.create_member(organization=other_org, user=other_user)
        self.create_member(organization=self.organization, user=other_user)

        # Clean up existing dashboards setup.
        Dashboard.objects.all().delete()

        Dashboard.objects.create(
            title="Initial dashboard",
            created_by_id=other_user.id,
            organization=self.organization,
        )
        Dashboard.objects.create(
            title="Other org dashboard",
            created_by_id=other_user.id,
            organization=other_org,
        )

        self.login_as(test_user)
        response = self.client.get(self.url, data={"filter": "shared"})
        assert response.status_code == 200, response.content
        values = [row["title"] for row in response.data]
        assert values == ["Initial dashboard"]

    def test_get_with_filters(self) -> None:
        Dashboard.objects.create(
            title="Dashboard with all projects filter",
            organization=self.organization,
            created_by_id=self.user.id,
            filters={"all_projects": True, "environment": ["alpha"], "release": ["v1"]},
        )
        response = self.client.get(self.url, data={"query": "Dashboard with all projects filter"})
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["title"] == "Dashboard with all projects filter"
        assert response.data[0].get("projects") == [-1]
        assert response.data[0].get("environment") == ["alpha"]
        assert response.data[0].get("filters") == {"release": ["v1"]}

    def test_get_with_null_environment_filter(self) -> None:
        Dashboard.objects.create(
            title="Dashboard with null environment",
            organization=self.organization,
            created_by_id=self.user.id,
            filters={"environment": None},
        )
        response = self.client.get(self.url, data={"query": "Dashboard with null environment"})
        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["environment"] == []

    def test_recently_viewed_sort_is_per_user(self) -> None:
        Dashboard.objects.all().delete()

        now = before_now(minutes=0)
        one_hour_ago = before_now(hours=1)

        dashboard_a = Dashboard.objects.create(
            title="Dashboard A",
            organization=self.organization,
            created_by_id=self.user.id,
            last_visited=now,
        )
        dashboard_b = Dashboard.objects.create(
            title="Dashboard B",
            organization=self.organization,
            created_by_id=self.user.id,
            last_visited=one_hour_ago,
        )

        # Should respect this last_visited, not the independent dashboard's
        DashboardLastVisited.objects.create(
            user_id=self.user.id,
            dashboard=dashboard_a,
            last_visited=one_hour_ago,
        )
        DashboardLastVisited.objects.create(
            user_id=self.user.id,
            dashboard=dashboard_b,
            last_visited=now,
        )

        response = self.client.get(self.url, data={"sort": "recentlyViewed"})

        assert response.status_code == 200, response.content
        titles = [row["title"] for row in response.data]
        assert titles == ["Dashboard B", "Dashboard A"]

        visited_at = [row.get("lastVisited") for row in response.data]
        assert visited_at == [now, one_hour_ago]

    def test_recently_viewed_sort_unvisited_last(self) -> None:
        Dashboard.objects.all().delete()

        now = before_now(minutes=0)

        visited = Dashboard.objects.create(
            title="Visited by me",
            organization=self.organization,
            created_by_id=self.user.id,
            last_visited=before_now(hours=1),
        )
        never_visited = Dashboard.objects.create(
            title="Never visited by me",
            organization=self.organization,
            created_by_id=self.user.id,
            last_visited=now,
        )

        DashboardLastVisited.objects.create(
            user_id=self.user.id,
            dashboard=visited,
            last_visited=now,
        )

        response = self.client.get(self.url, data={"sort": "recentlyViewed"})

        assert response.status_code == 200, response.content
        titles = [row["title"] for row in response.data]
        assert titles == ["Visited by me", "Never visited by me"]

        assert response.data[0]["title"] == visited.title
        assert response.data[0].get("lastVisited") == now
        assert response.data[1]["title"] == never_visited.title
        assert response.data[1].get("lastVisited") is None

    def test_recently_viewed_sort_unvisited_stable_order(self) -> None:
        Dashboard.objects.all().delete()

        first = Dashboard.objects.create(
            title="First",
            organization=self.organization,
            created_by_id=self.user.id,
        )
        second = Dashboard.objects.create(
            title="Second",
            organization=self.organization,
            created_by_id=self.user.id,
        )
        third = Dashboard.objects.create(
            title="Third",
            organization=self.organization,
            created_by_id=self.user.id,
        )

        response = self.client.get(self.url, data={"sort": "recentlyViewed"})

        assert response.status_code == 200, response.content
        ids = [row["id"] for row in response.data]
        assert ids == [str(third.id), str(second.id), str(first.id)]

    def test_post(self) -> None:
        with outbox_runner():
            response = self.do_request("post", self.url, data={"title": "Dashboard from Post"})
        assert response.status_code == 201
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        assert dashboard.created_by_id == self.user.id
        assert_org_audit_log_exists(
            organization=self.organization,
            event=audit_log.get_event_id("DASHBOARD_ADD"),
            target_object=dashboard.id,
            data=dashboard.get_audit_log_data(),
        )

    def test_post_with_integer_title(self) -> None:
        response = self.do_request("post", self.url, data={"title": 12345})
        assert response.status_code == 201
        assert Dashboard.objects.filter(organization=self.organization, title="12345").exists()

    def test_post_with_numeric_string_title_keeps_incrementing(self) -> None:
        response = self.do_request("post", self.url, data={"title": "12345"})
        assert response.status_code == 201
        assert Dashboard.objects.filter(organization=self.organization, title="12345").exists()

        response = self.do_request("post", self.url, data={"title": "12345"})
        assert response.status_code == 201
        assert Dashboard.objects.filter(organization=self.organization, title="12345 copy").exists()

        response = self.do_request("post", self.url, data={"title": "12345"})
        assert response.status_code == 201
        assert Dashboard.objects.filter(
            organization=self.organization,
            title="12345 copy 1",
        ).exists()

        response = self.do_request("post", self.url, data={"title": "12345"})
        assert response.status_code == 201
        assert Dashboard.objects.filter(
            organization=self.organization,
            title="12345 copy 2",
        ).exists()

    def test_post_member_can_create(self) -> None:
        self.create_user_member_role()
        response = self.do_request("post", self.url, data={"title": "Dashboard from Post"})
        assert response.status_code == 201

    def test_post_with_widgets(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 2, "minH": 2},
                },
                {
                    "displayType": "bar",
                    "interval": "5m",
                    "title": "Error count()",
                    "queries": [
                        {
                            "name": "Errors",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:error",
                        }
                    ],
                    "layout": {"x": 1, "y": 0, "w": 1, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 2

        assert "layout" in data["widgets"][0]
        assert "layout" in data["widgets"][1]
        for expected_widget, actual_widget in zip(data["widgets"], widgets):
            self.assert_serialized_widget(expected_widget, actual_widget)

            queries = actual_widget.dashboardwidgetquery_set.all()
            for expected_query, actual_query in zip(expected_widget["queries"], queries):
                self.assert_serialized_widget_query(expected_query, actual_query)

    def test_post_derives_widget_min_height(self) -> None:
        data = {
            "title": "Dashboard with derived minimum heights",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Minimum height omitted",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 3, "h": 2},
                },
                {
                    "displayType": "bar",
                    "interval": "5m",
                    "title": "Caller minimum height ignored",
                    "queries": [
                        {
                            "name": "Errors",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:error",
                        }
                    ],
                    "layout": {"x": 3, "y": 0, "w": 3, "h": 2, "minH": 5},
                },
            ],
        }

        response = self.do_request("post", self.url, data=data)

        assert response.status_code == 201, response.data
        assert response.data["widgets"][0]["layout"] == {
            "x": 0,
            "y": 0,
            "w": 3,
            "h": 2,
            "minH": 2,
        }
        assert response.data["widgets"][1]["layout"] == {
            "x": 3,
            "y": 0,
            "w": 3,
            "h": 2,
            "minH": 2,
        }

    def test_post_rejects_widget_height_below_minimum(self) -> None:
        data = {
            "title": "Dashboard with short widget",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Short line chart",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 3, "h": 1, "minH": 1},
                }
            ],
        }

        response = self.do_request("post", self.url, data=data)

        assert response.status_code == 400, response.data
        assert str(response.data["widgets"][0]["layout"]["h"]) == (
            "Height must be at least 2 for line widgets."
        )

    def test_post_allows_short_widget_display_type_at_height_one(self) -> None:
        data = {
            "title": "Dashboard with big number",
            "widgets": [
                {
                    "displayType": "big_number",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 2, "h": 1, "minH": 2},
                }
            ],
        }

        response = self.do_request("post", self.url, data=data)

        assert response.status_code == 201, response.data
        assert response.data["widgets"][0]["layout"] == {
            "x": 0,
            "y": 0,
            "w": 2,
            "h": 1,
            "minH": 1,
        }

    def test_post_widget_with_camel_case_layout_keys_returns_camel_case(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 2, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        assert "layout" in data["widgets"][0]
        self.assert_serialized_widget(data["widgets"][0], widgets[0])

    def test_post_widgets_with_null_layout_succeeds(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": None,
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        assert "layout" in data["widgets"][0]
        for expected_widget, actual_widget in zip(data["widgets"], widgets):
            self.assert_serialized_widget(expected_widget, actual_widget)

            queries = actual_widget.dashboardwidgetquery_set.all()
            for expected_query, actual_query in zip(expected_widget["queries"], queries):
                self.assert_serialized_widget_query(expected_query, actual_query)

    def test_post_widgets_with_invalid_layout(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": False, "y": "this is incorrect", "w": 1, "h": 1, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_extra_keys_in_widget_layout_are_ignored(self) -> None:
        expected_widget: dict[str, Any] = {
            "displayType": "line",
            "interval": "5m",
            "title": "Transaction count()",
            "queries": [
                {
                    "name": "Transactions",
                    "fields": ["count()"],
                    "columns": [],
                    "aggregates": ["count()"],
                    "conditions": "event.type:transaction",
                }
            ],
            "layout": {"x": 0, "y": 0, "w": 1, "h": 2, "minH": 2},
        }
        data: dict[str, Any] = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    **expected_widget,
                    "layout": {
                        **expected_widget["layout"],
                        "totally unexpected": "but ignored",
                        "no matter the type": True,
                    },
                }
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        widgets = self.get_widgets(dashboard.id)

        assert len(widgets) == 1
        assert "layout" in data["widgets"][0]
        self.assert_serialized_widget(expected_widget, widgets[0])

    def test_post_widgets_with_valid_layout_keys_but_non_int_values(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": "this", "y": "should", "w": "fail", "h": 1, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_errors_if_layout_submitted_without_required_keys(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_widget_layout_rejects_width_exceeding_grid_columns(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 12, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_widget_layout_rejects_x_plus_w_exceeding_grid_columns(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 4, "y": 0, "w": 4, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_widget_layout_rejects_negative_x(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": -1, "y": 0, "w": 2, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_widget_layout_rejects_zero_height(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 2, "h": 0, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data

    def test_post_dashboard_with_filters(self) -> None:
        project1 = self.create_project(name="foo", organization=self.organization)
        project2 = self.create_project(name="bar", organization=self.organization)

        response = self.do_request(
            "post",
            self.url,
            data={
                "title": "Dashboard from Post",
                "projects": [project1.id, project2.id],
                "environment": ["alpha"],
                "period": "7d",
                "filters": {"release": ["v1"], "releaseId": ["1"]},
            },
        )
        assert response.status_code == 201
        assert response.data["projects"].sort() == [project1.id, project2.id].sort()
        assert response.data["environment"] == ["alpha"]
        assert response.data["period"] == "7d"
        assert response.data["filters"]["release"] == ["v1"]
        assert response.data["filters"]["releaseId"] == ["1"]

    def test_post_with_start_and_end_filter(self) -> None:
        start = (datetime.now() - timedelta(seconds=10)).isoformat()
        end = datetime.now().isoformat()
        response = self.do_request(
            "post",
            self.url,
            data={"title": "Dashboard from Post", "start": start, "end": end, "utc": True},
        )
        assert response.status_code == 201
        assert response.data["start"].replace(tzinfo=None).isoformat() == start
        assert response.data["end"].replace(tzinfo=None).isoformat() == end
        assert response.data["utc"]

    def test_post_with_start_and_end_filter_and_utc_false(self) -> None:
        start = (datetime.now() - timedelta(seconds=10)).isoformat()
        end = datetime.now().isoformat()
        response = self.do_request(
            "post",
            self.url,
            data={"title": "Dashboard from Post", "start": start, "end": end, "utc": False},
        )
        assert response.status_code == 201
        assert response.data["start"].replace(tzinfo=None).isoformat() == start
        assert response.data["end"].replace(tzinfo=None).isoformat() == end
        assert not response.data["utc"]

    def test_post_dashboard_with_invalid_project_filter(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(name="other", organization=other_org)
        response = self.do_request(
            "post",
            self.url,
            data={
                "title": "Dashboard from Post",
                "projects": [other_project.id],
            },
        )
        assert response.status_code == 403

    def test_post_dashboard_with_invalid_start_end_filter(self) -> None:
        start = datetime.now()
        end = datetime.now() - timedelta(seconds=10)
        response = self.do_request(
            "post",
            self.url,
            data={"title": "Dashboard from Post", "start": start, "end": end},
        )
        assert response.status_code == 400

    def test_add_widget_with_limit(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "limit": 6,
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
                {
                    "displayType": "bar",
                    "interval": "5m",
                    "limit": 5,
                    "title": "Error count()",
                    "queries": [
                        {
                            "name": "Errors",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:error",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        widgets = self.get_widgets(dashboard.id)

        self.assert_serialized_widget(data["widgets"][0], widgets[0])
        self.assert_serialized_widget(data["widgets"][1], widgets[1])

    def test_add_widget_with_invalid_limit_above_maximum(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "limit": 11,
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400
        assert b"The maximum limit for this display type is 10" in response.content

    def test_add_categorical_bar_widget_with_valid_limit(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "categorical_bar",
                    "interval": "5m",
                    "limit": 20,
                    "title": "Categorical Bar Widget",
                    "queries": [
                        {
                            "name": "",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data

    def test_add_categorical_bar_widget_with_invalid_limit_above_maximum(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "categorical_bar",
                    "interval": "5m",
                    "limit": 26,
                    "title": "Categorical Bar Widget",
                    "queries": [
                        {
                            "name": "",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400
        assert b"The maximum limit for this display type is 25" in response.content

    def test_add_widget_with_invalid_limit_below_minimum(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "limit": 0,
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400
        assert b"Ensure this value is greater than or equal to 1" in response.content

    def test_add_widget_with_field_aliases_succeeds(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard with fieldAliases in the query",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "limit": 5,
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": ["transaction"],
                            "aggregates": ["count()"],
                            "fieldAliases": ["Count Alias"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data

        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard with fieldAliases in the query"
        )

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        for expected_widget, actual_widget in zip(data["widgets"], widgets):
            self.assert_serialized_widget(expected_widget, actual_widget)
            queries = actual_widget.dashboardwidgetquery_set.all()
            for expected_query, actual_query in zip(expected_widget["queries"], queries):
                self.assert_serialized_widget_query(expected_query, actual_query)

    def test_post_widgets_with_columns_and_aggregates_succeeds(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard with null agg and cols",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "limit": 5,
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": ["transaction"],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 2, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard with null agg and cols"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        for expected_widget, actual_widget in zip(data["widgets"], widgets):
            self.assert_serialized_widget(expected_widget, actual_widget)
            queries = actual_widget.dashboardwidgetquery_set.all()
            for expected_query, actual_query in zip(expected_widget["queries"], queries):
                self.assert_serialized_widget_query(expected_query, actual_query)

    def test_post_dashboard_with_greater_than_max_widgets_not_allowed(self) -> None:
        data = {
            "title": "Dashboard with way too many widgets",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": f"Widget {i}",
                    "limit": 5,
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": ["transaction"],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 2, "minH": 2},
                }
                for i in range(Dashboard.MAX_WIDGETS + 1)
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data
        assert (
            f"Number of widgets must be less than {Dashboard.MAX_WIDGETS}"
            in response.content.decode()
        )

    def test_invalid_data(self) -> None:
        response = self.do_request("post", self.url, data={"malformed-data": "Dashboard from Post"})
        assert response.status_code == 400

    def test_duplicate_title_auto_increments(self) -> None:
        response = self.do_request("post", self.url, data={"title": self.dashboard.title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == f"{self.dashboard.title} copy"

        response = self.do_request("post", self.url, data={"title": self.dashboard.title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == f"{self.dashboard.title} copy 1"

    def test_many_duplicate_dashboards(self) -> None:
        title = "My Awesome Dashboard"

        response = self.do_request("post", self.url, data={"title": title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == "My Awesome Dashboard"

        response = self.do_request("post", self.url, data={"title": title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == "My Awesome Dashboard copy"

        for i in range(1, 10):
            response = self.do_request("post", self.url, data={"title": title})
            assert response.status_code == 201, response.data
            assert response.data["title"] == f"My Awesome Dashboard copy {i}"

    def test_duplicate_a_duplicate(self) -> None:
        title = "An Amazing Dashboard copy 3"

        response = self.do_request("post", self.url, data={"title": title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == "An Amazing Dashboard copy 3"

        response = self.do_request("post", self.url, data={"title": title})
        assert response.status_code == 201, response.data
        assert response.data["title"] == "An Amazing Dashboard copy 4"

    def test_widget_preview_field_returns_empty_list_if_no_widgets(self) -> None:
        response = self.do_request("get", self.url, data={"query": "1"})

        assert response.status_code == 200, response.content
        assert len(response.data) == 1

        dashboard_data = response.data[0]
        assert "widgetPreview" in dashboard_data
        assert dashboard_data["widgetPreview"] == []

    def test_widget_preview_field_contains_display_type_and_layout(self) -> None:
        expected_layout = {"x": 1, "y": 0, "w": 1, "h": 1, "minH": 2}
        DashboardWidget.objects.create(
            dashboard=self.dashboard,
            title="Widget 1",
            display_type=DashboardWidgetDisplayTypes.LINE_CHART,
            widget_type=DashboardWidgetTypes.DISCOVER,
            interval="1d",
            detail={"layout": expected_layout},
        )
        response = self.do_request("get", self.url, data={"query": "1"})

        assert response.status_code == 200, response.content
        assert len(response.data) == 1

        dashboard_data = response.data[0]
        assert "widgetPreview" in dashboard_data
        assert len(dashboard_data["widgetPreview"]) == 1

        widget_data = dashboard_data["widgetPreview"][0]
        assert widget_data["displayType"] == DashboardWidgetDisplayTypes.get_type_name(
            DashboardWidgetDisplayTypes.LINE_CHART
        )
        assert widget_data["layout"] == expected_layout

    def test_widget_preview_still_provides_display_type_if_no_layout(self) -> None:
        DashboardWidget.objects.create(
            dashboard=self.dashboard,
            title="Widget 1",
            display_type=DashboardWidgetDisplayTypes.LINE_CHART,
            widget_type=DashboardWidgetTypes.DISCOVER,
            interval="1d",
        )
        response = self.do_request("get", self.url, data={"query": "1"})

        assert response.status_code == 200, response.content
        assert len(response.data) == 1

        dashboard_data = response.data[0]
        assert "widgetPreview" in dashboard_data
        assert len(dashboard_data["widgetPreview"]) == 1

        widget_data = dashboard_data["widgetPreview"][0]
        assert widget_data["displayType"] == DashboardWidgetDisplayTypes.get_type_name(
            DashboardWidgetDisplayTypes.LINE_CHART
        )
        assert widget_data["layout"] is None

    def test_get_with_widget_with_removed_display_type(self) -> None:
        # 5 was the world_map display type. It was removed from
        # DashboardWidgetDisplayTypes, but older widgets can still store it.
        DashboardWidget.objects.create(
            dashboard=self.dashboard,
            title="Widget 1",
            display_type=5,
            widget_type=DashboardWidgetTypes.DISCOVER,
            interval="1d",
        )
        response = self.do_request("get", self.url, data={"query": "1"})

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["widgetDisplay"] == [None]
        assert response.data[0]["widgetPreview"] == [{"displayType": None, "layout": None}]

    def test_post_dashboard_with_widget_filter_requiring_environment(self) -> None:
        mock_project = self.create_project()
        self.create_environment(project=mock_project, name="mock_env")
        data = {
            "title": "Dashboard",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Widget",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "release.stage:adopted",
                        }
                    ],
                }
            ],
        }
        response = self.do_request("post", f"{self.url}?environment=mock_env", data=data)
        assert response.status_code == 201, response.data

    def test_post_dashboard_with_widget_split_datasets(self) -> None:
        mock_project = self.create_project()
        self.create_environment(project=mock_project, name="mock_env")
        data = {
            "title": "Dashboard",
            "widgets": [
                {
                    "title": "Errors per project",
                    "displayType": "table",
                    "interval": "5m",
                    "queries": [
                        {
                            "name": "Errors",
                            "fields": ["count()", "project"],
                            "columns": ["project"],
                            "aggregates": ["count()"],
                            "conditions": "event.type:error",
                        }
                    ],
                    "widgetType": "error-events",
                },
                {
                    "title": "Irrelevant widget type",
                    "displayType": "table",
                    "interval": "5m",
                    "queries": [
                        {
                            "name": "Issues",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "",
                        }
                    ],
                    "widgetType": "issue",
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data

        dashboard = Dashboard.objects.get(id=response.data["id"])
        widgets = dashboard.dashboardwidget_set.all()
        assert widgets[0].widget_type == DashboardWidgetTypes.get_id_for_type_name("error-events")
        assert widgets[0].discover_widget_split == DashboardWidgetTypes.get_id_for_type_name(
            "error-events"
        )

        assert widgets[1].widget_type == DashboardWidgetTypes.get_id_for_type_name("issue")
        assert widgets[1].discover_widget_split is None

    def test_add_widget_with_selected_aggregate(self) -> None:
        data: dict[str, Any] = {
            "title": "First dashboard",
            "widgets": [
                {
                    "title": "EPM Big Number",
                    "displayType": "big_number",
                    "queries": [
                        {
                            "name": "",
                            "fields": ["epm()"],
                            "columns": [],
                            "aggregates": ["epm()", "count()"],
                            "conditions": "",
                            "orderby": "",
                            "selectedAggregate": 1,
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data

        dashboard = Dashboard.objects.get(organization=self.organization, title="First dashboard")

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        self.assert_serialized_widget(data["widgets"][0], widgets[0])

        queries = widgets[0].dashboardwidgetquery_set.all()
        assert len(queries) == 1
        self.assert_serialized_widget_query(data["widgets"][0]["queries"][0], queries[0])

    def test_create_new_edit_perms_with_teams(self) -> None:
        team1 = self.create_team(organization=self.organization)
        team2 = self.create_team(organization=self.organization)

        data = {
            "title": "New Dashboard 7",
            "permissions": {
                "isEditableByEveryone": "false",
                "teamsWithEditAccess": [str(team1.id), str(team2.id)],
            },
            "createdBy": {"id": "23516"},
            "id": "7136",
        }

        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.content
        assert response.data["permissions"]["isEditableByEveryone"] is False
        assert response.data["permissions"]["teamsWithEditAccess"] == [team1.id, team2.id]

    def test_gets_dashboard_permissions_with_dashboard_list(self) -> None:
        response = self.do_request("get", self.url)
        assert response.status_code == 200, response.content
        assert len(response.data) > 1
        # Ensure the "permissions" field exists in each dashboard
        for dashboard in response.data:
            assert "permissions" in dashboard, (
                f"Permissions field not found in dashboard: {dashboard}"
            )
        self.assert_equal_dashboards(self.dashboard, response.data[0])
        assert response.data[0]["permissions"] is None

    def test_dasboard_list_permissions_is_valid(self) -> None:
        team1 = self.create_team(organization=self.organization)
        team2 = self.create_team(organization=self.organization)

        data = {
            "title": "New Dashboard 7",
            "permissions": {
                "isEditableByEveryone": "false",
                "teamsWithEditAccess": [str(team1.id), str(team2.id)],
            },
            "createdBy": {"id": "23516"},
            "id": "7136",
        }

        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201

        response = self.do_request("get", self.url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 3
        assert response.data[2]["permissions"]["isEditableByEveryone"] is False
        assert response.data[2]["permissions"]["teamsWithEditAccess"] == [team1.id, team2.id]

    def test_gets_dashboard_favorited_with_dashboard_list(self) -> None:
        self.dashboard.favorited_by = [self.user.id]

        response = self.do_request("get", self.url)
        assert response.status_code == 200, response.content

        for dashboard in response.data:
            assert "isFavorited" in dashboard

        favorited = next(d for d in response.data if d["isFavorited"] is True)
        self.assert_equal_dashboards(self.dashboard, favorited)
        assert all(not d["isFavorited"] for d in response.data if d["id"] != str(self.dashboard.id))

    def test_post_errors_widget_with_is_filter(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard with errors widget",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Errors",
                    "limit": 5,
                    "queries": [
                        {
                            "name": "Errors",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "is:unresolved",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 2, "minH": 2},
                    "widgetType": "error-events",
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard with errors widget"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 1

        self.assert_serialized_widget(data["widgets"][0], widgets[0])
        queries = widgets[0].dashboardwidgetquery_set.all()
        assert len(queries) == 1
        self.assert_serialized_widget_query(data["widgets"][0]["queries"][0], queries[0])

    def test_response_includes_project_ids(self) -> None:
        project = self.create_project()
        self.dashboard.projects.add(project)
        self.dashboard.save()

        response = self.do_request("get", self.url)
        assert response.status_code == 200, response.content

        current_dashboard = response.data[0]
        assert current_dashboard["projects"] == [project.id]

        starred_dashboard = response.data[1]
        assert starred_dashboard["projects"] == []

    @patch("sentry.quotas.backend.get_dashboard_limit")
    def test_dashboard_limit_prevents_creation(self, mock_get_dashboard_limit: MagicMock) -> None:
        mock_get_dashboard_limit.return_value = 1
        response = self.do_request("post", self.url, data={"title": "New Dashboard w/ Limit"})
        assert response.status_code == 400
        assert response.data == "You may not exceed 1 dashboards on your current plan."

        mock_get_dashboard_limit.return_value = 5
        response = self.do_request("post", self.url, data={"title": "New Dashboard w/ Limit"})
        assert response.status_code == 201

    @patch("sentry.quotas.backend.get_dashboard_limit")
    def test_dashboard_limit_not_bypassed_by_burst_creates(
        self, mock_get_dashboard_limit: MagicMock
    ) -> None:
        Dashboard.objects.all().delete()
        mock_get_dashboard_limit.return_value = 2

        responses = []
        for i in range(5):
            response = self.do_request("post", self.url, data={"title": f"Burst Request {i}"})
            responses.append(response)

        # Only up to the configured limit of dashboards should exist.
        dashboards = Dashboard.objects.filter(
            organization=self.organization,
            prebuilt_id=None,
        )
        assert dashboards.count() == 2

        # Only two requests should have successfully created a dashboard.
        created_response_count = sum(1 for response in responses if response.status_code == 201)
        assert created_response_count == 2

    @patch("sentry.quotas.backend.get_dashboard_limit")
    def test_dashboard_limit_does_not_count_prebuilt_dashboards(
        self, mock_get_dashboard_limit: MagicMock
    ) -> None:
        mock_get_dashboard_limit.return_value = 2

        Dashboard.objects.create(
            organization=self.organization,
            title="Prebuilt Dashboard 1",
            created_by_id=None,
            prebuilt_id=1,
        )
        Dashboard.objects.create(
            organization=self.organization,
            title="Prebuilt Dashboard 2",
            created_by_id=None,
            prebuilt_id=2,
        )

        # 2 prebuilt + 2 user dashboards
        response = self.do_request("post", self.url, data={"title": "Dashboard at Limit"})
        assert response.status_code == 400
        assert response.data == "You may not exceed 2 dashboards on your current plan."

        self.dashboard.delete()

        # 2 prebuilt + 1 user dashboard
        response = self.do_request("post", self.url, data={"title": "New Dashboard w/ Prebuilt"})
        assert response.status_code == 201

    def test_endpoint_creates_prebuilt_dashboards_when_none_exist(self) -> None:
        prebuilt_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert prebuilt_count == 0

        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        prebuilt_dashboards = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        )
        assert prebuilt_dashboards.count() == 3

        for prebuilt_dashboard in PREBUILT_DASHBOARDS[:3]:
            dashboard = prebuilt_dashboards.get(prebuilt_id=prebuilt_dashboard["prebuilt_id"])
            assert dashboard.title == prebuilt_dashboard["title"]
            assert dashboard.organization == self.organization
            assert dashboard.created_by_id is None
            assert dashboard.prebuilt_id == prebuilt_dashboard["prebuilt_id"]

            matching_response_data = [
                d
                for d in response.data
                if "prebuiltId" in d and d["prebuiltId"] == prebuilt_dashboard["prebuilt_id"]
            ]
            is_hidden = prebuilt_dashboard.get("hidden", False)
            assert len(matching_response_data) == (0 if is_hidden else 1)

    def test_endpoint_does_not_create_duplicate_prebuilt_dashboards_when_exist(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url)
            assert response.status_code == 200

        initial_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert initial_count == 3

        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        final_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert final_count == initial_count
        assert final_count == 3

    def test_endpoint_deletes_old_prebuilt_dashboards_not_in_list(self) -> None:
        old_prebuilt_id = 9999  # 9999 is not a valid prebuilt dashboard id
        old_dashboard = Dashboard.objects.create(
            organization=self.organization,
            title="Old Prebuilt Dashboard",
            created_by_id=None,
            prebuilt_id=old_prebuilt_id,
        )
        assert Dashboard.objects.filter(id=old_dashboard.id).exists()

        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        assert not Dashboard.objects.filter(id=old_dashboard.id).exists()

        prebuilt_dashboards = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        )
        assert prebuilt_dashboards.count() == 3

    def test_endpoint_does_not_sync_without_feature_flag(self) -> None:
        prebuilt_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert prebuilt_count == 0

        response = self.do_request("get", self.url)
        assert response.status_code == 200

        prebuilt_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert prebuilt_count == 0

    def test_get_with_prebuilt_ids(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request(
                    "get", self.url, {"prebuiltId": [PrebuiltDashboardId.FRONTEND_SESSION_HEALTH]}
                )
                assert response.status_code == 200
                assert len(response.data) == 1
                assert response.data[0]["prebuiltId"] == PrebuiltDashboardId.FRONTEND_SESSION_HEALTH

    def test_get_with_exclude_prebuilt(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url, {"filter": "excludePrebuilt"})

                prebuilt_dashboards_count = Dashboard.objects.filter(
                    organization=self.organization, prebuilt_id__isnull=False
                ).count()
                total_count = Dashboard.objects.filter(organization=self.organization).count()
                assert prebuilt_dashboards_count == 3
                assert total_count == 5

                assert response.status_code == 200
                assert len(response.data) == total_count - prebuilt_dashboards_count

    def test_get_with_only_prebuilt(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url, {"filter": "onlyPrebuilt"})

                prebuilt_dashboards_count = Dashboard.objects.filter(
                    organization=self.organization, prebuilt_id__isnull=False
                ).count()
                assert prebuilt_dashboards_count == 3

                # Response excludes hidden prebuilt dashboards (ID 3 is hidden)
                visible_count = len(
                    [d for d in PREBUILT_DASHBOARDS[:3] if not d.get("hidden", False)]
                )
                assert response.status_code == 200
                assert len(response.data) == visible_count
                assert all(d.get("prebuiltId") is not None for d in response.data)

    def test_hidden_prebuilt_dashboards_excluded_by_default(self) -> None:
        """Hidden prebuilt dashboards are synced to the DB but excluded from the API response."""
        # IDs 1, 2, 3 correspond to Frontend Session Health, Queries, Query Details
        # Query Details (id=3) is marked as isHidden=True
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url)

        assert response.status_code == 200

        # All 3 should be synced to the DB
        prebuilt_count = Dashboard.objects.filter(
            organization=self.organization, prebuilt_id__isnull=False
        ).count()
        assert prebuilt_count == 3

        # But only 2 non-hidden ones should appear in the response
        prebuilt_in_response = [d for d in response.data if d.get("prebuiltId") is not None]
        assert len(prebuilt_in_response) == 2
        prebuilt_ids_in_response = {d["prebuiltId"] for d in prebuilt_in_response}
        assert PrebuiltDashboardId.BACKEND_QUERIES_SUMMARY not in prebuilt_ids_in_response

    def test_hidden_prebuilt_dashboards_included_with_show_hidden_filter(self) -> None:
        """Hidden prebuilt dashboards are included in the response when showHidden filter is set."""
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options({"dashboards.prebuilt-dashboard-ids": [1, 2, 3]}):
                response = self.do_request("get", self.url, {"filter": "showHidden"})

        assert response.status_code == 200

        prebuilt_in_response = [d for d in response.data if d.get("prebuiltId") is not None]
        assert len(prebuilt_in_response) == 3
        prebuilt_ids_in_response = {d["prebuiltId"] for d in prebuilt_in_response}
        assert PrebuiltDashboardId.BACKEND_QUERIES_SUMMARY in prebuilt_ids_in_response

    def test_node_runtime_metrics_prebuilt_dashboard_sync(self) -> None:
        """The Node.js Runtime Metrics dashboard syncs when metrics and its option are enabled."""
        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:tracemetrics-enabled",
            ]
        ):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.NODE_RUNTIME_METRICS]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        dashboard = Dashboard.objects.get(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.NODE_RUNTIME_METRICS,
        )
        assert dashboard.title == "Node.js Runtime Metrics"

        prebuilt_in_response = [
            d
            for d in response.data
            if d.get("prebuiltId") == PrebuiltDashboardId.NODE_RUNTIME_METRICS
        ]
        assert len(prebuilt_in_response) == 1

    def test_node_runtime_metrics_prebuilt_dashboard_not_synced_without_metrics(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.NODE_RUNTIME_METRICS]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        assert not Dashboard.objects.filter(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.NODE_RUNTIME_METRICS,
        ).exists()
        assert all(
            dashboard.get("prebuiltId") != PrebuiltDashboardId.NODE_RUNTIME_METRICS
            for dashboard in response.data
        )

    def test_elixir_runtime_metrics_prebuilt_dashboard_sync(self) -> None:
        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:tracemetrics-enabled",
            ]
        ):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        dashboard = Dashboard.objects.get(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS,
        )
        assert dashboard.title == "Elixir Runtime Metrics"

        prebuilt_in_response = [
            d
            for d in response.data
            if d.get("prebuiltId") == PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS
        ]
        assert len(prebuilt_in_response) == 1

    def test_elixir_runtime_metrics_prebuilt_dashboard_not_synced_without_metrics(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        assert not Dashboard.objects.filter(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS,
        ).exists()
        assert all(
            dashboard.get("prebuiltId") != PrebuiltDashboardId.ELIXIR_RUNTIME_METRICS
            for dashboard in response.data
        )

    def test_project_health_prebuilt_dashboard_sync(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.PROJECT_HEALTH]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        dashboard = Dashboard.objects.get(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.PROJECT_HEALTH,
        )
        assert dashboard.title == "Project Health"

        assert not any(
            d.get("prebuiltId") == PrebuiltDashboardId.PROJECT_HEALTH for d in response.data
        )

    def test_projects_overview_prebuilt_dashboard_sync(self) -> None:
        with self.feature("organizations:dashboards-prebuilt-insights-dashboards"):
            with override_options(
                {"dashboards.prebuilt-dashboard-ids": [PrebuiltDashboardId.PROJECTS_OVERVIEW]}
            ):
                response = self.do_request("get", self.url)
        assert response.status_code == 200

        dashboard = Dashboard.objects.get(
            organization=self.organization,
            prebuilt_id=PrebuiltDashboardId.PROJECTS_OVERVIEW,
        )
        assert dashboard.title == "Projects Overview"

        prebuilt_in_response = [
            d for d in response.data if d.get("prebuiltId") == PrebuiltDashboardId.PROJECTS_OVERVIEW
        ]
        assert len(prebuilt_in_response) == 1

    def test_endpoint_creates_pre_favorited_prebuilt_dashboards(self) -> None:
        assert (
            DashboardFavoriteUser.objects.filter(
                organization=self.organization, user_id=self.user.id
            ).count()
            == 0
        )

        pre_favorited_prebuilt_ids = {
            d["prebuilt_id"] for d in PREBUILT_DASHBOARDS if d.get("pre_favorited")
        }

        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:dashboards-sync-all-registered-prebuilt-dashboards",
            ]
        ):
            response = self.do_request("get", self.url)
        assert response.status_code == 200

        favorites = DashboardFavoriteUser.objects.filter(
            organization=self.organization, user_id=self.user.id
        )
        favorited_prebuilt_ids = set(
            Dashboard.objects.filter(
                id__in=favorites.values_list("dashboard_id", flat=True)
            ).values_list("prebuilt_id", flat=True)
        )
        assert favorited_prebuilt_ids == pre_favorited_prebuilt_ids

    def test_prebuilt_autostar_skips_unfavorited_position(self) -> None:
        stale_favorite = DashboardFavoriteUser.objects.create(
            organization=self.organization,
            user_id=self.user.id,
            dashboard=self.dashboard,
            position=1,
            favorited=False,
        )

        # The position unique constraint is DEFERRABLE INITIALLY DEFERRED, so inside
        # the test transaction a conflict would not be checked until teardown.
        # Making constraints immediate matches a committed request in production.
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:dashboards-sync-all-registered-prebuilt-dashboards",
            ]
        ):
            response = self.do_request("get", self.url)

        assert response.status_code == 200, response.content
        stale_favorite.refresh_from_db()
        assert stale_favorite.favorited is False
        assert stale_favorite.position == 1

        first_autostar = DashboardFavoriteUser.objects.get(
            organization=self.organization,
            user_id=self.user.id,
            dashboard__prebuilt_id=PrebuiltDashboardId.AI_AGENTS_OVERVIEW,
        )
        assert first_autostar.favorited is True
        assert first_autostar.position == 2

    def test_endpoint_does_not_re_favorite_unstarred_prebuilt_dashboards(self) -> None:
        pre_favorited_prebuilt_ids = {
            d["prebuilt_id"] for d in PREBUILT_DASHBOARDS if d.get("pre_favorited")
        }

        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:dashboards-sync-all-registered-prebuilt-dashboards",
            ]
        ):
            response = self.do_request("get", self.url)
            assert response.status_code == 200

            # The user deliberately unstars one of the pre-favorited prebuilt dashboards.
            unstarred_prebuilt_id = next(iter(pre_favorited_prebuilt_ids))
            unstarred_dashboard = Dashboard.objects.get(
                organization=self.organization, prebuilt_id=unstarred_prebuilt_id
            )
            DashboardFavoriteUser.objects.unfavorite_dashboard(
                organization=self.organization,
                user_id=self.user.id,
                dashboard=unstarred_dashboard,
            )

            # A subsequent load must not silently re-star it.
            response = self.do_request("get", self.url)
            assert response.status_code == 200

        favorites = DashboardFavoriteUser.objects.filter(
            organization=self.organization, user_id=self.user.id, favorited=True
        )
        favorited_prebuilt_ids = set(
            Dashboard.objects.filter(
                id__in=favorites.values_list("dashboard_id", flat=True)
            ).values_list("prebuilt_id", flat=True)
        )
        assert favorited_prebuilt_ids == pre_favorited_prebuilt_ids - {unstarred_prebuilt_id}

    def test_endpoint_preserves_existing_stars_and_appends_prebuilts(self) -> None:
        # User already has a starred (non-prebuilt) dashboard before rollout.
        DashboardFavoriteUser.objects.insert_favorite_dashboard(
            organization=self.organization,
            user_id=self.user.id,
            dashboard=self.dashboard_2,
        )

        pre_favorited_prebuilt_ids = {
            d["prebuilt_id"] for d in PREBUILT_DASHBOARDS if d.get("pre_favorited")
        }

        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:dashboards-sync-all-registered-prebuilt-dashboards",
            ]
        ):
            response = self.do_request("get", self.url)
        assert response.status_code == 200

        favorites = list(
            DashboardFavoriteUser.objects.filter(
                organization=self.organization, user_id=self.user.id, favorited=True
            ).order_by("position")
        )
        # Existing star is retained and kept at the front; prebuilts appended after.
        assert favorites[0].dashboard_id == self.dashboard_2.id
        assert favorites[0].position == 0

        favorited_prebuilt_ids = set(
            Dashboard.objects.filter(
                id__in=[f.dashboard_id for f in favorites],
                prebuilt_id__isnull=False,
            ).values_list("prebuilt_id", flat=True)
        )
        assert favorited_prebuilt_ids == pre_favorited_prebuilt_ids

    def test_endpoint_auto_stars_prebuilts_in_alphabetical_order(self) -> None:
        with self.feature(
            [
                "organizations:dashboards-prebuilt-insights-dashboards",
                "organizations:dashboards-sync-all-registered-prebuilt-dashboards",
            ]
        ):
            response = self.do_request("get", self.url, {"filter": "onlyFavorites"})
        assert response.status_code == 200

        # The sidebar (onlyFavorites) returns auto-starred prebuilts by position, and the
        # auto-star inserts them alphabetically, mirroring Explore.
        titles = [row["title"] for row in response.data]
        assert titles == sorted(titles)
        assert titles == ["AI Agents Overview", "Backend Overview", "Web Vitals"]

    def test_post_with_text_widget(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Chart",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
                {
                    "title": "Text Widget",
                    "displayType": "text",
                    "description": "This is a text widget description",
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(
            organization=self.organization, title="Dashboard from Post"
        )
        assert dashboard.created_by_id == self.user.id

        widgets = self.get_widgets(dashboard.id)
        assert len(widgets) == 2

        text_widget = widgets[1]
        assert text_widget.title == "Text Widget"
        assert text_widget.display_type == DashboardWidgetDisplayTypes.TEXT
        assert text_widget.description == "This is a text widget description"
        assert text_widget.widget_type is None

        assert DashboardWidgetQuery.objects.filter(widget=text_widget).count() == 0

    def test_agents_traces_table_dashboard_save_and_update(self) -> None:
        # Regression: the AI Agents Overview prebuilt config has an
        # agents_traces_table widget without a widget_type. The backend defaults
        # it to error-events on create. On the next PUT the frontend round-trips
        # widget_type=error-events, which would otherwise fail validation.
        data = {
            "title": "AI Agents Overview",
            "widgets": [
                {
                    "title": "Traces",
                    "displayType": "agents_traces_table",
                    "queries": [
                        {
                            "name": "",
                            "fields": [],
                            "columns": [],
                            "aggregates": [],
                            "conditions": "",
                        }
                    ],
                },
            ],
        }
        create = self.do_request("post", self.url, data=data)
        assert create.status_code == 201, create.data
        dashboard_id = create.data["id"]
        widget_id = create.data["widgets"][0]["id"]
        widget_type = create.data["widgets"][0].get("widgetType")

        put_url = f"/api/0/organizations/{self.organization.slug}/dashboards/{dashboard_id}/"
        put_data = {
            "title": "AI Agents Overview",
            "widgets": [
                {
                    "id": widget_id,
                    "title": "Traces",
                    "displayType": "agents_traces_table",
                    "widgetType": widget_type,
                    "queries": [
                        {
                            "name": "",
                            "fields": [],
                            "columns": [],
                            "aggregates": [],
                            "conditions": "",
                        }
                    ],
                },
            ],
        }
        update = self.do_request("put", put_url, data=put_data)
        assert update.status_code == 200, update.data

    def test_post_text_widget_after_restrictive_dataset_widget(self) -> None:
        # Regression: DRF reuses a single child serializer for ``many=True``,
        # so a previous widget's widget_type can leak via serializer context
        # and incorrectly fail validation for a later TEXT widget.
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "title": "Mobile Size",
                    "displayType": "line",
                    "widgetType": "preprod-app-size",
                    "interval": "5m",
                    "queries": [
                        {
                            "name": "",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "",
                        }
                    ],
                },
                {
                    "title": "Text Widget",
                    "displayType": "text",
                    "description": "Notes",
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 201, response.data

    def test_post_with_text_widget_ignores_queries(self) -> None:
        data = {
            "title": "Dashboard from Post",
            "widgets": [
                {
                    "title": "Text Widget with Queries",
                    "displayType": "text",
                    "description": "This should ignore queries",
                    "queries": [
                        {
                            "name": "errors",
                            "conditions": "event.type:error",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data
        assert "widgets" in response.data, response.data
        assert response.data["widgets"][0]["queries"][0] == "Text widgets don't have queries"

    def test_post_validate_only_success_without_creating(self) -> None:
        data: dict[str, Any] = {
            "title": "Validated Dashboard",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url + "?validateOnly=1", data=data)
        assert response.status_code == 200
        assert not Dashboard.objects.filter(
            organization=self.organization, title="Validated Dashboard"
        ).exists()

    def test_post_tracemetrics_line_chart_rejects_equation_with_aggregate(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard with Tracemetrics Equation",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Metrics Equation",
                    "widgetType": "tracemetrics",
                    "queries": [
                        {
                            "name": "",
                            "fields": [
                                "equation|sum(value,metric_name,counter,none) / 100",
                                "avg(value,metric_name,gauge,none)",
                            ],
                            "columns": [],
                            "aggregates": [
                                "equation|sum(value,metric_name,counter,none) / 100",
                                "avg(value,metric_name,gauge,none)",
                            ],
                            "conditions": "",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 1, "minH": 2},
                },
            ],
        }
        response = self.do_request("post", self.url, data=data)
        assert response.status_code == 400, response.data
        assert "queries" in response.data["widgets"][0], response.data

    def test_post_tracemetrics_table_rejects_fields_without_aggregate(self) -> None:
        data: dict[str, Any] = {
            "title": "Dashboard with Tracemetrics Table",
            "widgets": [
                {
                    "displayType": "table",
                    "title": "Metric Samples",
                    "widgetType": "tracemetrics",
                    "queries": [
                        {
                            "name": "",
                            "fields": ["metric.name"],
                            "columns": ["metric.name"],
                            "aggregates": ["sum(value,foo,counter,none)"],
                            "conditions": "",
                        }
                    ],
                    "layout": {"x": 0, "y": 0, "w": 1, "h": 1, "minH": 2},
                },
            ],
        }

        with self.feature("organizations:tracemetrics-dashboard-table"):
            response = self.do_request("post", self.url, data=data)

        assert response.status_code == 400, response.data
        assert response.data["widgets"][0]["queries"] == [
            "Application Metrics table widgets require at least one aggregate. Add an aggregate or remove this widget."
        ]

    def test_post_validate_only_error_for_invalid_dashboard(self) -> None:
        data: dict[str, Any] = {
            "title": "Invalid Dashboard",
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": "event.type:transaction",
                        }
                    ],
                },
            ],
        }
        response = self.do_request("post", self.url + "?validateOnly=1", data=data)
        assert response.status_code == 400
        assert response.data["widgets"][0]["interval"][0] == "This field may not be blank."
        assert not Dashboard.objects.filter(
            organization=self.organization, title="Invalid Dashboard"
        ).exists()

    # resolve_params only raises on an empty project list outside tests.

    def _single_widget_dashboard(
        self, title: str, conditions: str = "event.type:transaction"
    ) -> dict[str, Any]:
        return {
            "title": title,
            "widgets": [
                {
                    "displayType": "line",
                    "interval": "5m",
                    "title": "Transaction count()",
                    "queries": [
                        {
                            "name": "Transactions",
                            "fields": ["count()"],
                            "columns": [],
                            "aggregates": ["count()"],
                            "conditions": conditions,
                        }
                    ],
                },
            ],
        }

    @patch("sentry.search.events.builder.base.in_test_environment", return_value=False)
    def test_post_validation_succeeds_for_user_without_team_membership(
        self, mock_in_test_environment: MagicMock
    ) -> None:
        """get_projects filters by team membership, so this resolves to []."""
        assert self.project  # lazy fixture; the org needs a project
        teamless_user = self.create_user()
        self.create_member(
            organization=self.organization, user=teamless_user, role="member", teams=[]
        )
        self.login_as(teamless_user)

        response = self.do_request(
            "post", self.url + "?validateOnly=1", data=self._single_widget_dashboard("Teamless")
        )
        assert response.status_code == 200, response.data
        assert not Dashboard.objects.filter(
            organization=self.organization, title="Teamless"
        ).exists()

    @patch("sentry.search.events.builder.base.in_test_environment", return_value=False)
    def test_post_creates_dashboard_for_teamless_member_of_open_membership_org(
        self, mock_in_test_environment: MagicMock
    ) -> None:
        """Creation must work too, not just validation."""
        org = self.create_organization(owner=self.user, flags=1)  # allow_joinleave
        team = self.create_team(organization=org)
        self.create_project(organization=org, teams=[team])
        member = self.create_user()
        self.create_member(organization=org, user=member, role="member", teams=[])
        self.login_as(member)

        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": org.slug},
        )
        response = self.do_request("post", url, data=self._single_widget_dashboard("Open Org"))
        assert response.status_code == 201, response.data
        assert Dashboard.objects.filter(organization=org, title="Open Org").exists()

    @patch("sentry.search.events.builder.base.in_test_environment", return_value=False)
    def test_post_validation_accepts_accessible_project_filters_for_teamless_member(
        self, mock_in_test_environment: MagicMock
    ) -> None:
        org = self.create_organization(owner=self.user, flags=1)
        team = self.create_team(organization=org)
        project_one = self.create_project(organization=org, teams=[team])
        project_two = self.create_project(organization=org, teams=[team])
        member = self.create_user()
        self.create_member(organization=org, user=member, role="member", teams=[])
        self.login_as(member)

        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": org.slug},
        )
        response = self.do_request(
            "post",
            url + "?validateOnly=1",
            data=self._single_widget_dashboard(
                "Project Filters",
                f"project:{project_one.slug} OR project:{project_two.slug}",
            ),
        )
        assert response.status_code == 200, response.data
        assert not Dashboard.objects.filter(organization=org, title="Project Filters").exists()

    def test_post_dashboard_with_accessible_project_filter_for_teamless_member(self) -> None:
        org = self.create_organization(owner=self.user, flags=1)  # allow_joinleave
        team = self.create_team(organization=org)
        project = self.create_project(organization=org, teams=[team])
        member = self.create_user()
        self.create_member(organization=org, user=member, role="member", teams=[])
        self.login_as(member)

        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": org.slug},
        )
        response = self.do_request(
            "post", url, data={"title": "Open Org Project", "projects": [project.id]}
        )
        assert response.status_code == 201, response.data
        dashboard = Dashboard.objects.get(organization=org, title="Open Org Project")
        assert list(dashboard.projects.values_list("id", flat=True)) == [project.id]

    def test_post_dashboard_with_inaccessible_project_filter_for_teamless_member(self) -> None:
        org = self.create_organization(owner=self.user, flags=0)  # no allow_joinleave
        team = self.create_team(organization=org)
        project = self.create_project(organization=org, teams=[team])
        member = self.create_user()
        self.create_member(organization=org, user=member, role="member", teams=[])
        self.login_as(member)

        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": org.slug},
        )
        response = self.do_request(
            "post", url, data={"title": "Closed Org Project", "projects": [project.id]}
        )
        assert response.status_code == 403
        assert not Dashboard.objects.filter(organization=org, title="Closed Org Project").exists()

    @patch("sentry.search.events.builder.base.in_test_environment", return_value=False)
    def test_post_validation_errors_when_no_project_is_accessible(
        self, mock_in_test_environment: MagicMock
    ) -> None:
        """Without allow_joinleave a teamless member can reach no project."""
        org = self.create_organization(owner=self.user, flags=0)  # no allow_joinleave
        team = self.create_team(organization=org)
        self.create_project(organization=org, teams=[team])
        member = self.create_user()
        self.create_member(organization=org, user=member, role="member", teams=[])
        self.login_as(member)

        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": org.slug},
        )
        response = self.do_request(
            "post", url + "?validateOnly=1", data=self._single_widget_dashboard("Closed Org")
        )
        assert response.status_code == 400, response.data
        assert response.data["widgets"][0]["queries"][0]["conditions"] == [
            "Could not validate query: no project available."
        ]
        assert not Dashboard.objects.filter(organization=org, title="Closed Org").exists()

    @patch("sentry.search.events.builder.base.in_test_environment", return_value=False)
    def test_post_validation_does_not_error_for_organization_without_projects(
        self, mock_in_test_environment: MagicMock
    ) -> None:
        """With no projects there is no fallback, so this hits the backstop."""
        empty_org = self.create_organization(owner=self.user)
        url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": empty_org.slug},
        )
        self.login_as(self.user)

        response = self.do_request(
            "post", url + "?validateOnly=1", data=self._single_widget_dashboard("No Projects")
        )
        assert response.status_code == 400, response.data
        # Exact match: the exception text must not be echoed back.
        assert response.data["widgets"][0]["queries"][0]["conditions"] == [
            "Could not validate query: no project available."
        ]
        assert not Dashboard.objects.filter(organization=empty_org, title="No Projects").exists()


@with_feature("organizations:granular-permission-scopes")
class OrganizationDashboardsScopeTest(OrganizationDashboardWidgetTestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
        self.url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.details_url = reverse(
            "sentry-api-0-organization-dashboard-details",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "dashboard_id": self.dashboard.id,
            },
        )

    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def _restore_revision_url(self) -> str:
        revision = DashboardRevision.objects.create(
            dashboard=self.dashboard,
            created_by_id=self.user.id,
            title="Old Title",
            source="edit",
            snapshot={"title": "Old Title", "widgets": []},
            snapshot_schema_version=DashboardRevision.SNAPSHOT_SCHEMA_VERSION,
        )
        return reverse(
            "sentry-api-0-organization-dashboard-revision-restore",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "dashboard_id": self.dashboard.id,
                "revision_id": revision.id,
            },
        )

    def test_read_scope_can_read(self) -> None:
        self._use_token(["dashboard:read"])
        assert self.client.get(self.url).status_code == 200
        assert self.client.get(self.details_url).status_code == 200

    def test_read_scope_cannot_create(self) -> None:
        self._use_token(["dashboard:read"])
        response = self.client.post(self.url, data={"title": "Created"})
        assert response.status_code == 403
        assert not Dashboard.objects.filter(
            organization=self.organization, title="Created"
        ).exists()

    def test_read_scope_cannot_update(self) -> None:
        self._use_token(["dashboard:read"])
        response = self.client.put(self.details_url, data={"title": "Renamed"}, format="json")
        assert response.status_code == 403
        self.dashboard.refresh_from_db()
        assert self.dashboard.title == "Dashboard 1"

    def test_read_scope_cannot_delete(self) -> None:
        self._use_token(["dashboard:read"])
        response = self.client.delete(self.details_url)
        assert response.status_code == 403
        assert Dashboard.objects.filter(id=self.dashboard.id).exists()

    def test_read_scope_cannot_restore_revision(self) -> None:
        url = self._restore_revision_url()
        self._use_token(["dashboard:read"])
        response = self.client.post(url)
        assert response.status_code == 403
        self.dashboard.refresh_from_db()
        assert self.dashboard.title == "Dashboard 1"

    def test_write_scope_cannot_read(self) -> None:
        # Write does not imply read.
        self._use_token(["dashboard:write"])
        assert self.client.get(self.url).status_code == 403
        assert self.client.get(self.details_url).status_code == 403

    def test_read_and_write_scopes_can_read_and_write(self) -> None:
        self._use_token(["dashboard:read", "dashboard:write"])
        assert self.client.get(self.details_url).status_code == 200
        response = self.client.put(self.details_url, data={"title": "Renamed"}, format="json")
        assert response.status_code == 200, response.content

    def test_write_scope_can_create_update_and_delete(self) -> None:
        self._use_token(["dashboard:write"])
        with outbox_runner():
            response = self.client.post(self.url, data={"title": "Created"})
        assert response.status_code == 201, response.content

        response = self.client.put(self.details_url, data={"title": "Renamed"}, format="json")
        assert response.status_code == 200, response.content

        response = self.client.delete(self.details_url)
        assert response.status_code == 204, response.content
        assert not Dashboard.objects.filter(id=self.dashboard.id).exists()

    def test_write_scope_can_restore_revision(self) -> None:
        url = self._restore_revision_url()
        self._use_token(["dashboard:write"])
        response = self.client.post(url)
        assert response.status_code == 200, response.content
        self.dashboard.refresh_from_db()
        assert self.dashboard.title == "Old Title"

    def test_read_only_bundle_can_read(self) -> None:
        self._use_token(["bundle:read_only"])
        assert self.client.get(self.url).status_code == 200
        assert self.client.get(self.details_url).status_code == 200

    def test_read_only_bundle_cannot_write(self) -> None:
        self._use_token(["bundle:read_only"])
        assert self.client.post(self.url, data={"title": "Created"}).status_code == 403
        response = self.client.put(self.details_url, data={"title": "Renamed"}, format="json")
        assert response.status_code == 403
        assert self.client.delete(self.details_url).status_code == 403
        self.dashboard.refresh_from_db()
        assert self.dashboard.title == "Dashboard 1"

    @override_settings(SENTRY_SCOPE_BUNDLES={"bundle:read_only": frozenset()})
    def test_read_only_bundle_expands_per_request(self) -> None:
        self._use_token(["bundle:read_only"])
        assert self.client.get(self.url).status_code == 403


@with_feature("organizations:granular-permission-scopes")
class OrganizationDashboardsGranularScopesTest(OrganizationDashboardWidgetTestCase):
    """With granular scopes, dashboard endpoints require dashboard:* instead of org:read."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"auth.deprecated-scope-translation.enabled": True}))
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
        self.url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.details_url = reverse(
            "sentry-api-0-organization-dashboard-details",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "dashboard_id": self.dashboard.id,
            },
        )

    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_org_read_token_is_translated(self) -> None:
        self._use_token(["org:read"])
        assert self.client.get(self.url).status_code == 200
        with outbox_runner():
            response = self.client.post(self.url, data={"title": "Created"})
        assert response.status_code == 201, response.content
        response = self.client.put(self.details_url, data={"title": "Renamed"}, format="json")
        assert response.status_code == 200, response.content
        assert self.client.delete(self.details_url).status_code == 204

    @override_settings(DEPRECATED_SCOPE_TRANSLATIONS={})
    def test_org_read_not_accepted(self) -> None:
        self._use_token(["org:read"])
        assert self.client.get(self.url).status_code == 403
        assert self.client.delete(self.details_url).status_code == 403
        assert Dashboard.objects.filter(id=self.dashboard.id).exists()

    @override_settings(DEPRECATED_SCOPE_TRANSLATIONS={})
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_org_read_accepted_when_translation_disabled(self) -> None:
        self._use_token(["org:read"])
        assert self.client.get(self.url).status_code == 200

    @override_settings(DEPRECATED_SCOPE_TRANSLATIONS={})
    @with_feature({"organizations:granular-permission-scopes": False})
    def test_org_read_accepted_without_granular_scopes(self) -> None:
        self._use_token(["org:read"])
        assert self.client.get(self.url).status_code == 200

    def test_member_session_has_access(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)
        assert self.client.get(self.url).status_code == 200
        with outbox_runner():
            response = self.client.post(self.url, data={"title": "Created"})
        assert response.status_code == 201, response.content


@with_feature("organizations:explore-interpolation-and-smoothing")
class OrganizationDashboardTransformationsTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.project = self.create_project()
        self.url = reverse(
            "sentry-api-0-organization-dashboards",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.data: dict[str, Any] = {
            "title": "Transformed dashboard",
            "widgets": [
                {
                    "title": "Transformed widget",
                    "displayType": "line",
                    "widgetType": "spans",
                    "queries": [
                        {
                            "fields": ["count()", "count()"],
                            "aggregates": ["count()", "count()"],
                            "columns": [],
                            "conditions": "",
                            "transformations": {
                                "0": ["fill(locf)", "smooth(sma,3)"],
                                "1": ["fill(zero)"],
                            },
                        }
                    ],
                }
            ],
        }

    def details_url(self, dashboard_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-dashboard-details",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "dashboard_id": dashboard_id,
            },
        )

    def test_create_and_read_transformations(self) -> None:
        self.data["widgets"][0]["queries"].append(
            {
                "fields": ["count()", "count()"],
                "aggregates": ["count()", "count()"],
                "conditions": "",
                "transformations": {"1": ["smooth(sma,5)", "fill(linear)"]},
            }
        )
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        queries = response.data["widgets"][0]["queries"]
        assert queries[0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }
        assert queries[1]["transformations"] == {"1": ["smooth(sma,5)", "fill(linear)"]}

        response = self.client.get(self.details_url(response.data["id"]))
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }
        assert response.data["widgets"][0]["queries"][1]["transformations"] == {
            "1": ["smooth(sma,5)", "fill(linear)"]
        }

        queries = response.data["widgets"][0]["queries"]
        response = self.client.put(
            self.details_url(response.data["id"]),
            {
                "widgets": [
                    {
                        "id": response.data["widgets"][0]["id"],
                        "queries": [{"id": queries[1]["id"]}, {"id": queries[0]["id"]}],
                    }
                ]
            },
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {
            "1": ["smooth(sma,5)", "fill(linear)"]
        }
        assert response.data["widgets"][0]["queries"][1]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

    def test_create_and_read_latest_smoothing_transformations(self) -> None:
        transformations = {
            "0": ["fill( linear )", "smooth( ema , 7 , 0.25 )"],
            "1": ["smooth(asap,7)", "fill(zero)"],
        }
        self.data["widgets"][0]["queries"][0]["transformations"] = transformations
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == transformations

        response = self.client.get(self.details_url(response.data["id"]))
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == transformations

    def test_rejects_invalid_transformations(self) -> None:
        invalid_transformations: list[object] = [
            None,
            [],
            {"0": "fill(locf)"},
            {"0": [None]},
            {"0": [5]},
            {"0": [True]},
            {"": ["fill(locf)"]},
            {"-1": ["fill(locf)"]},
            {"+1": ["fill(locf)"]},
            {" 1": ["fill(locf)"]},
            {"1 ": ["fill(locf)"]},
            {"1\n": ["fill(locf)"]},
            {"00": ["fill(locf)"]},
            {"01": ["fill(locf)"]},
            {"٠": ["fill(locf)"]},
            {"¹": ["fill(locf)"]},
            {"2": ["fill(locf)"]},
            {"9" * 5000: ["fill(locf)"]},
            {"0": ["unknown(locf)"]},
            {"0": ["fill(sma)"]},
            {"0": ["smooth(sma)"]},
            {"0": ["smooth(sma,0)"]},
            {"0": ["smooth(sma,-3)"]},
            {"0": ["smooth(sma,1.5)"]},
            {"0": ["fill(locf) AS alias"]},
        ]
        for transformations in invalid_transformations:
            self.data["widgets"][0]["queries"][0]["transformations"] = transformations
            response = self.client.post(self.url, self.data)
            assert response.status_code == 400, response.data
            assert "transformations" in response.data["widgets"][0]["queries"][0]
        assert not Dashboard.objects.filter(
            organization=self.organization, title="Transformed dashboard"
        ).exists()

    def test_rejects_invalid_transformations_on_create_and_update(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        dashboard_id = response.data["id"]
        widget = response.data["widgets"][0]
        query_id = widget["queries"][0]["id"]

        invalid_transformation_cases: list[tuple[list[str], str]] = [
            (
                ["fill(locf)", "fill(zero)"],
                "Only one transformation per function type is allowed per yAxis",
            ),
            (
                ["smooth(sma,3)", "smooth(sma,5)"],
                "Only one transformation per function type is allowed per yAxis",
            ),
            (
                ["smooth(asap,7)", "smooth(ema,3)"],
                "Only one transformation per function type is allowed per yAxis",
            ),
            (
                ["fill(zero)", "smooth(sma,3)", "fill(locf)"],
                "At most 2 transformations are allowed per yAxis",
            ),
            (
                ["fill(locf)", "fill(invalid)"],
                "fill(invalid): mode argument invalid: expected one of locf, zero, linear",
            ),
        ]
        for transformations, message in invalid_transformation_cases:
            self.data["widgets"][0]["queries"][0]["transformations"] = {"0": transformations}
            response = self.client.post(self.url, self.data)
            assert response.status_code == 400, response.data
            assert response.data["widgets"][0]["queries"][0]["transformations"] == {"0": [message]}
            assert Dashboard.objects.filter(organization=self.organization).count() == 1

            response = self.client.put(
                self.details_url(dashboard_id),
                {
                    "widgets": [
                        {
                            "id": widget["id"],
                            "queries": [
                                {"id": query_id, "transformations": {"0": transformations}}
                            ],
                        }
                    ]
                },
            )
            assert response.status_code == 400, response.data
            assert response.data["widgets"][0]["queries"][0]["transformations"] == {"0": [message]}
        assert DashboardWidgetQuery.objects.get(id=query_id).transformations == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

    def test_partial_update_preserves_replaces_and_clears(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget = response.data["widgets"][0]
        query_id = widget["queries"][0]["id"]

        response = self.client.put(
            url,
            {"widgets": [{"id": widget["id"], "queries": [{"id": query_id, "name": "Renamed"}]}]},
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

        response = self.client.put(
            url,
            {
                "widgets": [
                    {
                        "id": widget["id"],
                        "queries": [{"id": query_id, "transformations": {"1": []}}],
                    }
                ]
            },
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {"1": []}

        response = self.client.put(
            url,
            {
                "widgets": [
                    {"id": widget["id"], "queries": [{"id": query_id, "transformations": {}}]}
                ]
            },
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {}

    def test_partial_update_validates_effective_aggregate_positions(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget = response.data["widgets"][0]
        query_id = widget["queries"][0]["id"]
        updates: list[dict[str, Any]] = [
            {"aggregates": ["count()"]},
            {"transformations": {"2": ["fill(zero)"]}},
        ]
        for update in updates:
            response = self.client.put(
                url,
                {"widgets": [{"id": widget["id"], "queries": [{"id": query_id, **update}]}]},
            )
            assert response.status_code == 400, response.data
            assert response.data["widgets"][0]["queries"][0]["transformations"] == [
                "Transformations index must match an aggregate position."
            ]
        query = DashboardWidgetQuery.objects.get(id=query_id)
        assert query.aggregates == ["count()", "count()"]
        assert query.transformations == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }
        response = self.client.put(
            url,
            {
                "widgets": [
                    {
                        "id": widget["id"],
                        "queries": [
                            {
                                "id": query_id,
                                "aggregates": ["count()"],
                                "transformations": {},
                            }
                        ],
                    }
                ]
            },
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["aggregates"] == ["count()"]
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {}

    def test_add_query_to_existing_widget_and_restore_revision(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        dashboard_id = response.data["id"]
        widget = response.data["widgets"][0]
        old_query_id = widget["queries"][0]["id"]
        response = self.client.put(
            self.details_url(dashboard_id),
            {
                "widgets": [
                    {
                        "id": widget["id"],
                        "queries": [
                            {"id": old_query_id},
                            {
                                "fields": ["count()"],
                                "aggregates": ["count()"],
                                "conditions": "",
                                "transformations": {"0": ["smooth(sma,7)"]},
                            },
                        ],
                    }
                ]
            },
        )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][1]["transformations"] == {
            "0": ["smooth(sma,7)"]
        }
        revision = DashboardRevision.objects.get(dashboard_id=dashboard_id)
        assert revision.snapshot["widgets"][0]["queries"][0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

        url = reverse(
            "sentry-api-0-organization-dashboard-revision-restore",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "dashboard_id": dashboard_id,
                "revision_id": revision.id,
            },
        )
        with self.feature({"organizations:explore-interpolation-and-smoothing": False}):
            response = self.client.post(url)
        assert response.status_code == 400, response.data
        assert DashboardRevision.objects.filter(dashboard_id=dashboard_id).count() == 1
        assert DashboardWidgetQuery.objects.filter(widget_id=widget["id"]).count() == 2

        response = self.client.post(url)
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["id"] != old_query_id
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

    def test_validate_widget_and_dashboard_without_saving(self) -> None:
        self.data["widgets"][0]["queries"][0]["transformations"] = {"2": ["fill(locf)"]}
        url = reverse(
            "sentry-api-0-organization-dashboard-widget-details",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        response = self.client.post(url, self.data["widgets"][0])
        assert response.status_code == 400, response.data
        assert response.data["queries"][0]["transformations"] == [
            "Transformations index must match an aggregate position."
        ]
        response = self.client.post(f"{self.url}?validateOnly=true", self.data)
        assert response.status_code == 400, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == [
            "Transformations index must match an aggregate position."
        ]

    def test_supplied_query_id_cannot_bypass_aggregate_bounds_on_create(self) -> None:
        other_dashboard = self.create_dashboard(organization=self.organization)
        other_widget = self.create_dashboard_widget(dashboard=other_dashboard)
        other_query = self.create_dashboard_widget_query(
            widget=other_widget, order=0, aggregates=["count()", "count()"]
        )
        query = self.data["widgets"][0]["queries"][0]
        query["id"] = str(other_query.id)
        del query["aggregates"]
        response = self.client.post(self.url, self.data)
        assert response.status_code == 400, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == [
            "Transformations index must match an aggregate position."
        ]

    def test_duplicate_query_ids_cannot_bypass_transformation_bounds(self) -> None:
        self.data["widgets"][0]["queries"][0]["transformations"] = {}
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget_id = response.data["widgets"][0]["id"]
        query_id = response.data["widgets"][0]["queries"][0]["id"]
        updates = [
            {"id": query_id, "transformations": {"1": ["fill(zero)"]}},
            {"id": query_id, "aggregates": ["count()"]},
        ]
        for widgets in [
            [{"id": widget_id, "queries": updates}],
            [
                {"id": widget_id, "queries": [updates[0]]},
                {"id": widget_id, "queries": [updates[1]]},
            ],
        ]:
            response = self.client.put(url, {"widgets": widgets})
            assert response.status_code == 400, response.data
            assert response.data["widgets"] == ["Query IDs must be unique."]
        query = DashboardWidgetQuery.objects.get(id=query_id)
        assert query.aggregates == ["count()", "count()"]
        assert query.transformations == {}

    def test_duplicated_widget_can_copy_query_ids(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget = response.data["widgets"][0]
        query = widget["queries"][0]
        duplicate = {
            "title": widget["title"],
            "displayType": widget["displayType"],
            "widgetType": widget["widgetType"],
            "queries": [
                {
                    "id": query["id"],
                    "fields": query["fields"],
                    "aggregates": query["aggregates"],
                    "columns": query["columns"],
                    "conditions": query["conditions"],
                    "name": query["name"],
                    "orderby": query["orderby"],
                    "transformations": query["transformations"],
                }
            ],
        }
        response = self.client.put(
            url,
            {
                "widgets": [
                    {"id": widget["id"], "queries": [{"id": query["id"]}]},
                    duplicate,
                ]
            },
        )
        assert response.status_code == 200, response.data
        widgets = response.data["widgets"]
        assert len(widgets) == 2
        copied_query_ids = {widget["queries"][0]["id"] for widget in widgets}
        assert query["id"] in copied_query_ids
        assert len(copied_query_ids) == 2

    def test_query_from_another_dashboard_cannot_supply_aggregate_bounds(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget = response.data["widgets"][0]
        other_dashboard = self.create_dashboard(organization=self.organization)
        other_widget = self.create_dashboard_widget(dashboard=other_dashboard)
        other_query = self.create_dashboard_widget_query(
            widget=other_widget, order=0, aggregates=["count()", "count()"]
        )
        response = self.client.put(
            url,
            {
                "widgets": [
                    {
                        "id": widget["id"],
                        "queries": [
                            {"id": str(other_query.id), "transformations": {"1": ["fill(zero)"]}}
                        ],
                    }
                ]
            },
        )
        assert response.status_code == 400, response.data
        other_query.refresh_from_db()
        assert other_query.transformations is None
        response = self.client.get(url)
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {
            "0": ["fill(locf)", "smooth(sma,3)"],
            "1": ["fill(zero)"],
        }

    def test_legacy_query_serializes_empty_transformations(self) -> None:
        del self.data["widgets"][0]["queries"][0]["transformations"]
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {}
        query = DashboardWidgetQuery.objects.get(id=response.data["widgets"][0]["queries"][0]["id"])
        assert query.transformations is None

    def test_feature_disabled_rejects_new_transformations(self) -> None:
        with self.feature({"organizations:explore-interpolation-and-smoothing": False}):
            response = self.client.post(self.url, self.data)
        assert response.status_code == 400, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == [
            "Transformations are not enabled for this organization."
        ]

    def test_feature_disabled_preserves_and_clears_saved_transformations(self) -> None:
        response = self.client.post(self.url, self.data)
        assert response.status_code == 201, response.data
        url = self.details_url(response.data["id"])
        widget = response.data["widgets"][0]
        query_id = widget["queries"][0]["id"]
        with self.feature({"organizations:explore-interpolation-and-smoothing": False}):
            response = self.client.put(url, {"title": "Renamed dashboard"})
            assert response.status_code == 200, response.data
            assert response.data["widgets"][0]["queries"][0]["transformations"] == {
                "0": ["fill(locf)", "smooth(sma,3)"],
                "1": ["fill(zero)"],
            }
            response = self.client.put(
                url,
                {
                    "widgets": [
                        {"id": widget["id"], "queries": [{"id": query_id, "transformations": {}}]}
                    ]
                },
            )
        assert response.status_code == 200, response.data
        assert response.data["widgets"][0]["queries"][0]["transformations"] == {}
