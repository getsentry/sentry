"""
Sessions v2 session items as their own billed data category (`session_item`), behind
`organizations:sessions-v2-ingest`: quotas, the Relay project config and usage stats.

None of these tests touch Snuba: the outcomes queries are mocked.
"""

from __future__ import annotations

from typing import Any, cast
from unittest import mock

import pytest
from django.urls import reverse
from django.utils import timezone

from sentry import quotas
from sentry.constants import SESSION_ITEM_DATA_CATEGORY, DataCategory
from sentry.quotas.base import (
    RETENTIONS_CONFIG_MAPPING,
    QuotaScope,
    RetentionSettings,
    build_session_item_abuse_quotas,
    get_session_trimming_config,
)
from sentry.quotas.redis import RedisQuota
from sentry.relay.config import get_project_config
from sentry.snuba.outcomes import (
    CategoryDimension,
    QueryDefinition,
    validate_categories_for_organization,
)
from sentry.snuba.sessions_v2 import InvalidField
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.options import override_options

FEATURE = "organizations:sessions-v2-ingest"

pytestmark = pytest.mark.skipif(
    SESSION_ITEM_DATA_CATEGORY is None,
    reason="the installed sentry-relay predates DataCategory.SESSION_ITEM",
)
# `DataCategory.SESSION_ITEM` only exists from the sentry-relay release that adds it.
SESSION_ITEM = cast(DataCategory, SESSION_ITEM_DATA_CATEGORY)


class SessionItemCategoryTest(TestCase):
    def test_category_is_its_own(self) -> None:
        assert int(SESSION_ITEM) == 39
        assert SESSION_ITEM.api_name() == "session_item"
        assert DataCategory.parse("session_item") == SESSION_ITEM
        # The legacy session category is left as it was.
        assert DataCategory.SESSION != SESSION_ITEM
        assert DataCategory.parse("session") == DataCategory.SESSION

    def test_retention_key(self) -> None:
        assert RETENTIONS_CONFIG_MAPPING[SESSION_ITEM] == "session"
        assert DataCategory.SESSION not in RETENTIONS_CONFIG_MAPPING


class SessionItemAbuseQuotaTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.quota = RedisQuota()
        patcher = mock.patch.object(RedisQuota, "get_monitor_quota", return_value=(None, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _session_item_quotas(self) -> list[Any]:
        return [q for q in self.quota.get_quotas(self.project) if SESSION_ITEM in q.categories]

    def test_quota_definitions(self) -> None:
        by_id = {q.id: q for q in build_session_item_abuse_quotas()}
        assert by_id["pasi"].scope == QuotaScope.PROJECT
        assert by_id["pasi"].option == "project-abuse-quota.session-item-limit"
        assert by_id["oasi"].scope == QuotaScope.ORGANIZATION
        assert by_id["oasi"].option == "organization-abuse-quota.session-item-limit"
        for q in by_id.values():
            assert q.categories == [SESSION_ITEM]
            assert q.feature == FEATURE

    def test_no_quota_without_feature(self) -> None:
        self.organization.update_option("organization-abuse-quota.session-item-limit", 50)
        self.organization.update_option("project-abuse-quota.session-item-limit", 20)

        assert self._session_item_quotas() == []

    def test_no_quota_without_limit(self) -> None:
        with self.feature(FEATURE):
            assert self._session_item_quotas() == []

    def test_per_org_and_per_project_quota(self) -> None:
        self.organization.update_option("organization-abuse-quota.session-item-limit", 50)
        self.organization.update_option("project-abuse-quota.session-item-limit", 20)

        with self.feature(FEATURE):
            by_id = {q.id: q for q in self._session_item_quotas()}

        assert set(by_id) == {"pasi", "oasi"}
        org_quota = by_id["oasi"]
        assert org_quota.scope == QuotaScope.ORGANIZATION
        assert org_quota.categories == {SESSION_ITEM}
        assert org_quota.window == 10
        assert org_quota.limit == 500
        assert org_quota.reason_code == "org_abuse_limit"
        assert org_quota.to_json()["categories"] == ["session_item"]

        project_quota = by_id["pasi"]
        assert project_quota.scope == QuotaScope.PROJECT
        assert project_quota.limit == 200
        assert project_quota.reason_code == "project_abuse_limit"

    def test_global_option_applies_with_feature_only(self) -> None:
        with override_options({"organization-abuse-quota.session-item-limit": 7}):
            assert self._session_item_quotas() == []
            with self.feature(FEATURE):
                (quota,) = self._session_item_quotas()
        assert quota.id == "oasi"
        assert quota.limit == 70

    def test_reject_all(self) -> None:
        self.organization.update_option("organization-abuse-quota.session-item-limit", -1)
        with self.feature(FEATURE):
            (quota,) = self._session_item_quotas()
        assert quota.limit == 0
        assert quota.reason_code == "disabled"

    def test_legacy_session_quota_is_unchanged(self) -> None:
        self.organization.update_option("project-abuse-quota.session-limit", 3)
        with self.feature(FEATURE):
            session_quotas = [
                q
                for q in self.quota.get_quotas(self.project)
                if DataCategory.SESSION in q.categories
            ]
        (quota,) = session_quotas
        assert quota.id == "pas"
        assert quota.categories == {DataCategory.SESSION}


class SessionItemProjectConfigTest(TestCase):
    def _config(self) -> dict[str, Any]:
        return get_project_config(self.project).to_dict()["config"]

    def test_without_feature_nothing_is_sent(self) -> None:
        retentions = {
            SESSION_ITEM: RetentionSettings(standard=90, downsampled=30),
        }
        with (
            mock.patch.object(quotas.backend, "get_retentions", return_value=retentions),
            mock.patch.object(
                quotas.backend,
                "get_trimming_configs",
                return_value={"session": {"maxSize": 1, "maxAttributes": 1}},
            ),
        ):
            config = self._config()

        assert FEATURE not in config.get("features", [])
        assert "retentions" not in config
        assert "trimming" not in config

    def test_with_feature_default_trimming(self) -> None:
        with self.feature(FEATURE):
            config = self._config()

        assert FEATURE in config["features"]
        assert config["trimming"] == {"session": {"maxSize": 8192, "maxAttributes": 64}}

    def test_with_feature_trimming_per_org(self) -> None:
        self.organization.update_option("sessions-v2.trimming.max-size", 2048)
        self.organization.update_option("sessions-v2.trimming.max-attributes", 16)
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)

        with self.feature(FEATURE):
            config = self._config()
            other_config = get_project_config(other_project).to_dict()["config"]

        assert config["trimming"]["session"] == {"maxSize": 2048, "maxAttributes": 16}
        assert other_config["trimming"]["session"] == {"maxSize": 8192, "maxAttributes": 64}

    def test_with_feature_global_trimming_options(self) -> None:
        with override_options(
            {"sessions-v2.trimming.max-size": 4096, "sessions-v2.trimming.max-attributes": 32}
        ):
            assert get_session_trimming_config(self.organization) == {
                "maxSize": 4096,
                "maxAttributes": 32,
            }

    def test_backend_trimming_wins_and_span_is_kept(self) -> None:
        backend_trimming = {
            "span": {"maxSize": 17},
            "session": {"maxSize": 100, "maxAttributes": 5},
        }
        with (
            self.feature(FEATURE),
            mock.patch.object(
                quotas.backend, "get_trimming_configs", return_value=backend_trimming
            ),
        ):
            config = self._config()

        assert config["trimming"] == backend_trimming

    def test_without_feature_span_trimming_is_unchanged(self) -> None:
        with mock.patch.object(
            quotas.backend,
            "get_trimming_configs",
            return_value={"span": {"maxSize": 17}, "session": {"maxSize": 1}},
        ):
            config = self._config()

        assert config["trimming"] == {"span": {"maxSize": 17}}

    def test_with_feature_session_retention(self) -> None:
        retentions = {
            SESSION_ITEM: RetentionSettings(standard=90, downsampled=30),
            DataCategory.LOG_BYTE: RetentionSettings(standard=30, downsampled=30),
        }
        with (
            self.feature(FEATURE),
            mock.patch.object(quotas.backend, "get_retentions", return_value=retentions),
        ):
            config = self._config()

        assert config["retentions"] == {
            "log": {"standard": 30, "downsampled": 30},
            "session": {"standard": 90, "downsampled": 30},
        }

    def test_without_feature_other_retentions_are_unchanged(self) -> None:
        retentions = {
            SESSION_ITEM: RetentionSettings(standard=90, downsampled=30),
            DataCategory.LOG_BYTE: RetentionSettings(standard=30, downsampled=30),
        }
        with mock.patch.object(quotas.backend, "get_retentions", return_value=retentions):
            config = self._config()

        assert config["retentions"] == {"log": {"standard": 30, "downsampled": 30}}

    def test_relay_accepts_the_config(self) -> None:
        from sentry_relay.processing import normalize_project_config

        retentions = {
            SESSION_ITEM: RetentionSettings(standard=90, downsampled=30),
        }
        self.organization.update_option("organization-abuse-quota.session-item-limit", 50)
        with (
            self.feature(FEATURE),
            mock.patch.object(quotas.backend, "get_retentions", return_value=retentions),
        ):
            config = self._config()

        config["features"] = sorted(config["features"])
        normalized = normalize_project_config(config)
        assert normalized["trimming"] == {"session": {"maxSize": 8192, "maxAttributes": 64}}
        assert normalized["retentions"] == {"session": {"standard": 90, "downsampled": 30}}


class SessionItemOutcomesQueryTest(TestCase):
    def test_category_filter(self) -> None:
        assert CategoryDimension("category").resolve_filter(["session_item"]) == [SESSION_ITEM]

    def test_category_row(self) -> None:
        row: dict[str, Any] = {"category": int(SESSION_ITEM)}
        CategoryDimension("category").map_row(row)
        assert row == {"category": "session_item"}

    def test_query_condition(self) -> None:
        query = QueryDefinition(
            fields=["sum(quantity)"],
            stats_period="1d",
            interval="1h",
            organization_id=self.organization.id,
            category=["session_item"],
        )
        (condition,) = [c for c in query.conditions if c.lhs.name == "category"]
        assert condition.rhs == [SESSION_ITEM]

    def test_validate_categories_for_organization(self) -> None:
        with pytest.raises(InvalidField):
            validate_categories_for_organization(["session_item"], self.organization)
        validate_categories_for_organization(["error", "session"], self.organization)
        with self.feature(FEATURE):
            validate_categories_for_organization(["session_item"], self.organization)


class SessionItemOrgStatsEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-stats-v2"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(self.endpoint, args=[self.organization.slug])

    def _get(self, **params: Any) -> Any:
        return self.client.get(
            self.url,
            {
                "statsPeriod": "1d",
                "interval": "1d",
                "field": "sum(quantity)",
                "project": "-1",
                **params,
            },
        )

    def test_rejects_session_items_without_feature(self) -> None:
        with mock.patch("sentry.snuba.outcomes.raw_snql_query") as snql:
            response = self._get(category="session_item")
        assert response.status_code == 400, response.content
        assert "session_item" in response.data["detail"]
        snql.assert_not_called()

    def test_session_items_are_their_own_category(self) -> None:
        now = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        bucket = now.isoformat()
        rows = [
            {"category": int(SESSION_ITEM), "outcome": 0, "quantity": 12},
            {"category": int(SESSION_ITEM), "outcome": 2, "quantity": 3},
            {"category": int(DataCategory.SESSION), "outcome": 0, "quantity": 99},
            {"category": int(DataCategory.ERROR), "outcome": 0, "quantity": 5},
        ]

        def fake_snql(request: Any, referrer: str) -> dict[str, Any]:
            if referrer == "outcomes.totals":
                return {"data": [dict(r) for r in rows]}
            return {"data": [{**r, "time": bucket} for r in rows]}

        with (
            self.feature(FEATURE),
            mock.patch("sentry.snuba.outcomes.raw_snql_query", side_effect=fake_snql),
        ):
            response = self._get(groupBy=["category", "outcome"])

        assert response.status_code == 200, response.content
        totals = {
            (g["by"]["category"], g["by"]["outcome"]): g["totals"]["sum(quantity)"]
            for g in response.data["groups"]
        }
        assert totals == {
            ("session_item", "accepted"): 12,
            ("session_item", "rate_limited"): 3,
            ("session", "accepted"): 99,
            ("error", "accepted"): 5,
        }

    def test_filter_by_session_items(self) -> None:
        captured: list[Any] = []

        def fake_snql(request: Any, referrer: str) -> dict[str, Any]:
            captured.append(request)
            return {"data": []}

        with (
            self.feature(FEATURE),
            mock.patch("sentry.snuba.outcomes.raw_snql_query", side_effect=fake_snql),
        ):
            response = self._get(category="session_item", groupBy="outcome")

        assert response.status_code == 200, response.content
        assert captured
        for request in captured:
            (condition,) = [c for c in request.query.where if c.lhs.name == "category"]
            assert condition.rhs == [SESSION_ITEM]


class ConsumeSessionItemQuotaTest(TestCase):
    """Sentry's own session items (classifier verdict rows) count against Relay's counters."""

    def setUp(self) -> None:
        super().setUp()
        self.quota = RedisQuota()
        patcher = mock.patch.object(RedisQuota, "get_monitor_quota", return_value=(None, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_base_quota_accepts_everything(self) -> None:
        from sentry.quotas.base import Quota

        assert Quota().consume(self.project, SESSION_ITEM, 5) is None

    def test_no_quota_accepts(self) -> None:
        with self.feature(FEATURE):
            assert self.quota.consume(self.project, SESSION_ITEM) is None

    def test_counts_against_the_relay_counter(self) -> None:
        # 2 per second over a 10 second window: 20 session items.
        self.organization.update_option("project-abuse-quota.session-item-limit", 2)
        timestamp = 1_800_000_005.0

        with self.feature(FEATURE):
            (quota,) = [q for q in self.quota.get_quotas(self.project) if q.id == "pasi"]
            for _ in range(20):
                assert self.quota.consume(self.project, SESSION_ITEM, timestamp=timestamp) is None
            assert (
                self.quota.consume(self.project, SESSION_ITEM, timestamp=timestamp)
                == "project_abuse_limit"
            )

        # The counter is the one Relay increments: `quota:<id>{<org>}<project>:<slot>`.
        assert quota.window is not None
        shift = self.organization.id % quota.window
        slot = int((timestamp - shift) // quota.window)
        key = f"quota:pasi{{{self.organization.id}}}{self.project.id}:{slot}"
        assert int(self.quota.cluster.get(key)) == 20
        assert self.quota.cluster.ttl(key) > 0

    def test_relay_usage_and_refunds_count(self) -> None:
        self.organization.update_option("organization-abuse-quota.session-item-limit", 1)
        timestamp = 1_800_000_005.0

        with self.feature(FEATURE):
            (quota,) = [q for q in self.quota.get_quotas(self.project) if q.id == "oasi"]
            assert quota.window is not None
            shift = self.organization.id % quota.window
            slot = int((timestamp - shift) // quota.window)
            # Organization quotas have no project in their key.
            key = f"quota:oasi{{{self.organization.id}}}:{slot}"

            # Relay already counted the whole quota (10 items).
            self.quota.cluster.set(key, 10)
            assert self.quota.consume(self.project, SESSION_ITEM, timestamp=timestamp) == (
                "org_abuse_limit"
            )
            # A rejection counts nothing.
            assert int(self.quota.cluster.get(key)) == 10

            # A refund frees one.
            self.quota.cluster.set(f"r:{key}", 1)
            assert self.quota.consume(self.project, SESSION_ITEM, timestamp=timestamp) is None
            assert int(self.quota.cluster.get(key)) == 11

    def test_reject_all(self) -> None:
        self.organization.update_option("project-abuse-quota.session-item-limit", -1)
        with self.feature(FEATURE):
            assert self.quota.consume(self.project, SESSION_ITEM) == "disabled"

    def test_other_categories_are_not_counted(self) -> None:
        self.organization.update_option("project-abuse-quota.session-item-limit", -1)
        with self.feature(FEATURE):
            assert self.quota.consume(self.project, DataCategory.SESSION) is None
