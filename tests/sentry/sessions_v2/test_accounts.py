"""Unit tests of the Accounts page's reads, with the Snuba RPCs mocked: they never touch ClickHouse."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse

from sentry.exceptions import InvalidSearchQuery
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import accounts
from sentry.sessions_v2 import users as u
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.features import with_feature

MODULE = "sentry.sessions_v2.accounts"


def account(name: str, sessions: int, unhealthy: int, **extra: Any) -> dict[str, Any]:
    return {
        "account.id": name,
        u.SESSIONS: sessions,
        u.UNHEALTHY: unhealthy,
        u.USERS: sessions // 2,
        u.CRASHED: 0,
        u.ERRORED: unhealthy,
        u.UNHEALTHY_USERS: unhealthy,
        u.LAST_SEEN: 1_700_000_000,
        **extra,
    }


class AccountKeyTest(TestCase):
    def test_valid(self) -> None:
        assert accounts.validate_account_key(" organization.slug ") == "organization.slug"

    def test_invalid(self) -> None:
        for key in ("", "a b", "session.status", "x`y", "1abc"):
            with pytest.raises(InvalidSearchQuery):
                accounts.validate_account_key(key)


class RankAccountsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        now = datetime.now(UTC)
        self.params = SnubaParams(
            start=now - timedelta(days=1),
            end=now,
            projects=[self.project],
            organization=self.organization,
        )

    def run_rank(
        self, rows: list[dict[str, Any]], baseline: list[dict[str, Any]], sort: Any = "trouble"
    ) -> tuple[list[accounts.AccountRow], accounts.AccountTotals]:
        total = {
            u.SESSIONS: sum(row[u.SESSIONS] for row in rows),
            u.UNHEALTHY: sum(row[u.UNHEALTHY] for row in rows),
            u.USERS: 10,
            "count_unique(account.id)": len(rows),
        }

        def run_sessions(params: Any, query: str, columns: list[str], *args: Any) -> list[Any]:
            if params.end == self.params.start:
                return baseline
            if columns[0] == "account.id":
                return rows
            return [total]

        with patch(f"{MODULE}._run_sessions", side_effect=run_sessions):
            return accounts.rank_accounts(self.params, "account.id", "", sort)

    def test_flags_degraded_and_struggling_first(self) -> None:
        rows = [
            account("big-fine", 1000, 20),
            account("worse-than-last-week", 200, 30),
            account("worse-than-everyone", 200, 40),
            account("tiny", 3, 2),
        ]
        baseline = [
            account("big-fine", 5000, 100),
            account("worse-than-last-week", 1000, 10),
            account("worse-than-everyone", 1000, 200),
        ]
        ranked, totals = self.run_rank(rows, baseline)
        by_name = {row["account"]: row for row in ranked}

        assert by_name["worse-than-last-week"]["status"] == "degraded"
        assert by_name["worse-than-last-week"]["change"] == pytest.approx(-0.14)
        assert by_name["worse-than-everyone"]["status"] == "struggling"
        assert by_name["big-fine"]["status"] == "healthy"
        # Too few sessions to judge.
        assert by_name["tiny"]["status"] == "healthy"
        assert by_name["tiny"]["baselineHealthyRate"] is None
        assert [row["account"] for row in ranked[:2]] == [
            "worse-than-everyone",
            "worse-than-last-week",
        ]
        assert totals["degraded"] == 1
        assert totals["struggling"] == 1
        assert totals["accounts"] == 4

    def test_sort_by_change(self) -> None:
        rows = [account("a", 100, 10), account("b", 100, 30), account("new", 100, 0)]
        baseline = [account("a", 100, 0), account("b", 100, 0)]
        ranked, _ = self.run_rank(rows, baseline, sort="change")
        assert [row["account"] for row in ranked] == ["b", "a", "new"]


class AccountsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018  the org needs a project to have something to read

    def url(self, name: str = "sentry-api-0-organization-session-accounts", **kwargs: str) -> str:
        return reverse(name, kwargs={"organization_id_or_slug": self.organization.slug, **kwargs})

    def test_without_feature(self) -> None:
        assert self.client.get(self.url()).status_code == 404

    @with_feature("organizations:sessions-v2")
    @patch("sentry.sessions_v2.endpoints.organization_accounts.fetch_accounts")
    def test_list(self, fetch: MagicMock) -> None:
        fetch.return_value = ([{"account": "acme"}], {})
        response = self.client.get(self.url(), {"key": "plan", "sort": "change"})
        assert response.status_code == 200, response.data
        assert response.data == [{"account": "acme"}]
        _, key, query, sort, *_ = fetch.call_args[0]
        assert (key, query, sort) == ("plan", "", "change")

    @with_feature("organizations:sessions-v2")
    def test_invalid_key(self) -> None:
        response = self.client.get(self.url(), {"key": "a b"})
        assert response.status_code == 400

    @with_feature("organizations:sessions-v2")
    @patch("sentry.sessions_v2.endpoints.organization_accounts.fetch_account", return_value=None)
    def test_unknown_account(self, fetch: MagicMock) -> None:
        url = self.url("sentry-api-0-organization-session-account-details", account="nope")
        assert self.client.get(url).status_code == 404
