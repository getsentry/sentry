"""Unit tests of the Users page's reads, with the Snuba RPCs mocked: they never touch ClickHouse."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from sentry.exceptions import InvalidSearchQuery
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import users
from sentry.snuba.sessions_rpc import Sessions, UserJoin
from sentry.testutils.cases import TestCase


class ParseUserQueryTest(TestCase):
    def test_empty(self) -> None:
        parsed = users.parse_user_query("  ")
        assert not parsed.is_filtered
        assert parsed.session_query == ""

    def test_session_terms_stay_on_sessions(self) -> None:
        parsed = users.parse_user_query(
            'release:1.0 !os.name:Windows flags.new_checkout:true browser.name:"Mobile Safari"'
        )
        assert parsed.sessions == [
            "release:1.0",
            "!os.name:Windows",
            "flags.new_checkout:true",
            'browser.name:"Mobile Safari"',
        ]
        assert not parsed.having
        assert not parsed.errors

    def test_has_and_not_has(self) -> None:
        parsed = users.parse_user_query("has:os.name !has:browser.name")
        assert parsed.sessions == ["has:os.name", "!has:browser.name"]

    def test_lists(self) -> None:
        parsed = users.parse_user_query("release:[1.0,2.0] !country:[DE,FR]")
        assert parsed.sessions == ["release:[1.0,2.0]", "!country:[DE,FR]"]

    def test_user_counts_become_having(self) -> None:
        parsed = users.parse_user_query("crashed:>0 sessions:<=5 releases:2")
        assert parsed.having == [
            f"{users.CRASHED}:>0",
            f"{users.SESSIONS}:<=5",
            f"{users.RELEASES}:2",
        ]
        assert not parsed.sessions

    def test_user_count_rejects_not_equal(self) -> None:
        with pytest.raises(InvalidSearchQuery):
            users.parse_user_query("!sessions:3")

    def test_error_terms_keep_users_with_a_matching_event(self) -> None:
        parsed = users.parse_user_query("error.type:TypeError level:fatal user.email:*@example.com")
        assert parsed.errors == [
            "error.type:TypeError",
            "level:fatal",
            "user.email:*@example.com",
        ]
        assert parsed.needs_error_users

    def test_error_counts(self) -> None:
        parsed = users.parse_user_query("errors:>3")
        assert parsed.error_counts == [(">", 3.0)]
        assert parsed.needs_error_users

    def test_free_text_splits_identities_from_words(self) -> None:
        parsed = users.parse_user_query("cust-42 someone@example.com 10.0.0.1")
        assert parsed.free_text == ["cust-42"]
        assert parsed.identities == ["someone@example.com", "10.0.0.1"]

    def test_boolean_queries_stay_whole_on_sessions(self) -> None:
        parsed = users.parse_user_query("release:1.0 OR release:2.0")
        assert parsed.raw == "release:1.0 OR release:2.0"
        assert parsed.session_query == "release:1.0 OR release:2.0"


class UserQueryTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        end = datetime(2026, 12, 22, tzinfo=UTC)
        self.params = SnubaParams(
            start=end - timedelta(days=7),
            end=end,
            projects=[self.project],
            organization=self.organization,
        )


class BuildUserScopeTest(UserQueryTestCase):
    def test_session_terms_only(self) -> None:
        scope = users.build_user_scope(self.params, users.parse_user_query("release:1.0"))
        assert scope is not None
        assert scope.queries() == ["has:user.id release:1.0"]
        assert scope.occurrences == []
        assert not scope.truncated

    def test_boolean_query_is_parenthesised(self) -> None:
        parsed = users.parse_user_query("release:1.0 OR os.name:Linux")
        scope = users.build_user_scope(self.params, parsed)
        assert scope is not None
        assert scope.queries() == ["has:user.id (release:1.0 OR os.name:Linux)"]

    @patch.object(users, "_run_errors")
    def test_error_terms_are_joined_server_side(self, run_errors: Any) -> None:
        parsed = users.parse_user_query("error.type:TypeError level:fatal")
        scope = users.build_user_scope(self.params, parsed)
        assert scope is not None
        # No list of users: Snuba keeps the session rows of users with a matching event.
        run_errors.assert_not_called()
        assert scope.user_ids is None
        assert scope.occurrences == ["error.type:TypeError level:fatal"]
        assert scope.queries() == ["has:user.id"]

    @patch.object(users, "_run_errors")
    def test_error_counts_are_joined_on_the_user(self, run_errors: Any) -> None:
        parsed = users.parse_user_query("level:error errors:>3")
        scope = users.build_user_scope(self.params, parsed)
        assert scope is not None
        # No list of users: Snuba keeps the users whose matching events number more than 3.
        run_errors.assert_not_called()
        assert scope.user_ids is None
        assert scope.occurrences == []
        assert self.params.start is not None and self.params.end is not None
        assert scope.joins == [
            UserJoin(
                "occurrences",
                "level:error",
                "count():>3",
                self.params.start.timestamp(),
                self.params.end.timestamp(),
            )
        ]
        assert scope.queries() == ["has:user.id"]

    @patch.object(users, "_run_errors")
    def test_error_counts_admitting_zero_keep_every_matching_user(self, run_errors: Any) -> None:
        # `errors:<3` keeps users with no error at all, whom a join never reaches: listed, as
        # before, over every user with a matching event.
        many = [{"user.id": f"u{i:05}", "count()": 1} for i in range(2500)]

        def errors(
            params: Any,
            query: str,
            columns: Any,
            orderby: Any,
            limit: int,
            *a: Any,
            offset: int = 0,
            **kw: Any,
        ) -> Any:
            rows = many + [{"user.id": "many", "count()": 9}]
            if "user.id:[" in query:
                ids = set(query.split("user.id:[", 1)[1].rstrip("]").replace('"', "").split(", "))
                return [row for row in rows if row["user.id"] in ids]
            return rows[offset : offset + limit]

        run_errors.side_effect = errors
        scope = users.build_user_scope(self.params, users.parse_user_query("errors:<3"))
        assert scope is not None
        assert scope.joins == []
        assert scope.user_ids is not None and len(scope.user_ids) == 2500
        assert "many" not in scope.user_ids
        assert len(scope.queries()) == 3

    @patch.object(users, "_run_errors")
    def test_no_error_users_matches_nobody(self, run_errors: Any) -> None:
        run_errors.return_value = []
        assert users.build_user_scope(self.params, users.parse_user_query("errors:<3")) is None

    @patch.object(users, "_run_sessions")
    @patch.object(users, "_run_errors")
    def test_email_matches_events_sessions_and_the_id(
        self, run_errors: Any, run_sessions: Any
    ) -> None:
        run_errors.return_value = [{"user.id": "u-1", "count()": 1}]
        run_sessions.return_value = [{"user.id": "u-2"}]
        scope = users.build_user_scope(self.params, users.parse_user_query("someone@example.com"))
        assert scope is not None
        assert scope.queries() == ['has:user.id user.id:["someone@example.com", "u-1", "u-2"]']

    @patch.object(users, "_run_sessions")
    @patch.object(users, "_run_errors")
    def test_free_text_matches_attributes_and_identity(
        self, run_errors: Any, run_sessions: Any
    ) -> None:
        run_errors.return_value = [{"user.id": "cust-1", "count()": 1}]
        run_sessions.return_value = [{"user.id": "smith-2"}]
        scope = users.build_user_scope(self.params, users.parse_user_query("smith"))
        assert scope is not None
        assert scope.queries() == ['has:user.id user.id:["cust-1", "smith-2"]']
        assert run_sessions.call_args.args[1].startswith('has:user.id (user.id:"*smith*"')

    @patch.object(users, "_run_sessions")
    def test_per_user_counts_are_joined_on_the_user(self, run_sessions: Any) -> None:
        scope = users.build_user_scope(
            self.params, users.parse_user_query("release:1.0 sessions:>5 sessions:<=20")
        )
        assert scope is not None
        run_sessions.assert_not_called()
        assert scope.user_ids is None
        assert self.params.start is not None and self.params.end is not None
        assert scope.joins == [
            UserJoin(
                "sessions",
                "has:user.id release:1.0",
                "count_unique(session.id):>5 count_unique(session.id):<=20",
                self.params.start.timestamp(),
                self.params.end.timestamp(),
            )
        ]

    @patch.object(users, "_run_sessions")
    def test_counts_of_matching_sessions_join_their_condition(self, run_sessions: Any) -> None:
        # crashed:>1 is "more than one crashed session": the crashed sessions, counted.
        scope = users.build_user_scope(self.params, users.parse_user_query("crashed:>1"))
        assert scope is not None
        run_sessions.assert_not_called()
        assert [(j.query, j.having) for j in scope.joins] == [
            ("has:user.id (session.status:crashed)", "count_unique(session.id):>1")
        ]

    @patch.object(users, "_run_sessions")
    def test_counts_admitting_zero_are_listed(self, run_sessions: Any) -> None:
        # crashed:0 keeps users with no crashed session, whom a join on crashed sessions never
        # reaches: listed with the grouped read's HAVING, as before.
        run_sessions.return_value = [{"user.id": f"u{i}"} for i in range(1500)]
        scope = users.build_user_scope(self.params, users.parse_user_query("crashed:0"))
        assert scope is not None
        assert scope.joins == []
        assert scope.user_ids is not None and len(scope.user_ids) == 1500
        assert run_sessions.call_args.args[1] == f"has:user.id {users.CRASHED}:0"
        assert len(scope.queries()) == 2

    @patch.object(users, "_run_sessions")
    def test_aggregate_filters_typed_as_they_are_are_listed(self, run_sessions: Any) -> None:
        run_sessions.return_value = [{"user.id": "a"}]
        scope = users.build_user_scope(
            self.params, users.parse_user_query("count_unique(release):>1")
        )
        assert scope is not None
        assert scope.user_ids == ["a"]

    @patch.object(users, "_run_sessions")
    def test_verdict_terms_list_per_user_counts(self, run_sessions: Any) -> None:
        # A verdict term is answered on the session's rows, which a last-state join can't see.
        run_sessions.return_value = [{"user.id": "a"}]
        scope = users.build_user_scope(
            self.params, users.parse_user_query("classifier.user_frustrated:true sessions:>1")
        )
        assert scope is not None
        assert scope.joins == []
        assert scope.user_ids == ["a"]

    def test_scope_past_the_limit_is_truncated(self) -> None:
        scope = users.UserScope(query="has:user.id")
        with patch.object(users, "MAX_SCOPED_USERS", 3):
            scope.narrow(["a", "b", "c", "d"])
        assert scope.truncated
        assert scope.user_ids == ["a", "b", "c"]


class UserStatsTest(UserQueryTestCase):
    @patch.object(users, "fetch_active_users", return_value=(0, []))
    @patch.object(Sessions, "run_timeseries_query")
    @patch.object(users, "_count_returning", return_value=0)
    @patch.object(users, "_run_sessions")
    @patch.object(users, "_run_errors")
    def test_per_user_terms_join_every_read(
        self,
        run_errors: Any,
        run_sessions: Any,
        returning: Any,
        timeseries: Any,
        active: Any,
    ) -> None:
        # 2,500 users with more than 3 errors: one read each, the users never listed.
        def sessions(params: Any, query: str, columns: list[str], *a: Any, **kw: Any) -> Any:
            if columns == [users.USERS, users.UNHEALTHY_USERS, users.CRASHED_USERS]:
                return [{users.USERS: 2500, users.UNHEALTHY_USERS: 3, users.CRASHED_USERS: 0}]
            return []

        run_sessions.side_effect = sessions
        timeseries.return_value.data = {"data": []}

        stats = users.fetch_user_stats(self.params, "errors:>3", None)

        run_errors.assert_not_called()
        assert stats["users"] == 2500
        assert stats["affectedUsers"] == 3
        assert stats["narrowed"] is False
        assert self.params.start is not None and self.params.end is not None
        joined = UserJoin(
            "occurrences",
            "",
            "count():>3",
            self.params.start.timestamp(),
            self.params.end.timestamp(),
        )
        for call in run_sessions.call_args_list:
            assert call.args[1].startswith("has:user.id")
            assert call.kwargs["joins"] == [joined]
        assert timeseries.call_args.kwargs["additional_queries"].users == [joined]
        assert returning.call_args.args[4] == [joined]
        assert active.call_args.args[3] == [joined]

    @patch.object(users, "fetch_active_users")
    @patch.object(Sessions, "run_timeseries_query")
    @patch.object(users, "_count_returning")
    @patch.object(users, "_run_sessions")
    def test_nobody_joined_is_the_empty_answer(
        self, run_sessions: Any, returning: Any, timeseries: Any, active: Any
    ) -> None:
        run_sessions.return_value = [{users.USERS: 0}]
        stats = users.fetch_user_stats(self.params, "sessions:>500", None)
        assert stats["users"] == 0 and stats["series"] == [] and stats["releases"] == []
        returning.assert_not_called()
        timeseries.assert_not_called()
        active.assert_not_called()

    @patch.object(users, "fetch_active_users", return_value=(0, []))
    @patch.object(Sessions, "run_timeseries_query")
    @patch.object(users, "_count_returning", return_value=0)
    @patch.object(users, "_run_sessions")
    @patch.object(users, "_run_errors")
    def test_counts_add_up_over_chunks(
        self,
        run_errors: Any,
        run_sessions: Any,
        returning: Any,
        timeseries: Any,
        active: Any,
    ) -> None:
        # 2,500 users with fewer than 3 errors (a count admitting zero, so listed): three
        # chunks, each counted, the counts summed.
        all_users = [{"user.id": f"u{i:05}", "count()": 1} for i in range(2500)]

        def errors(
            params: Any,
            query: str,
            columns: Any,
            orderby: Any,
            limit: int,
            *a: Any,
            offset: int = 0,
            **kw: Any,
        ) -> Any:
            if "user.id:[" in query:
                ids = set(query.split("user.id:[", 1)[1].rstrip("]").replace('"', "").split(", "))
                return [row for row in all_users if row["user.id"] in ids]
            return all_users[offset : offset + limit]

        def sessions(params: Any, query: str, columns: list[str], *a: Any, **kw: Any) -> Any:
            ids = query.count('"u')
            if columns == [users.USERS, users.UNHEALTHY_USERS, users.CRASHED_USERS]:
                return [{users.USERS: ids, users.UNHEALTHY_USERS: 1, users.CRASHED_USERS: 0}]
            return []

        run_errors.side_effect = errors
        run_sessions.side_effect = sessions
        timeseries.return_value.data = {"data": []}

        stats = users.fetch_user_stats(self.params, "errors:<3", None)

        assert stats["users"] == 2500
        assert stats["affectedUsers"] == 3
        assert stats["narrowed"] is False

    @patch.object(users, "_snuba_params", side_effect=lambda p, **kw: (p, kw))
    @patch.object(Sessions, "run_last_state_table_query")
    def test_returning_users_are_one_joined_count(self, table: Any, _params: Any) -> None:
        table.return_value = {"data": [{users.USERS: 7}]}
        assert self.params.start is not None and self.params.end is not None
        length = self.params.end - self.params.start
        before = SnubaParams(
            start=self.params.start - length,
            end=self.params.start,
            projects=[self.project],
            organization=self.organization,
        )
        assert before.start is not None and before.end is not None
        sessions_join = UserJoin("sessions", "has:user.id", "count_unique(session.id):>1", 1.0, 2.0)

        count = users._count_returning(
            self.params, before, "has:user.id", ["level:fatal"], [sessions_join]
        )

        assert count == 7
        assert table.call_count == 1
        kwargs = table.call_args.kwargs
        # The request reaches back to `before`; the sessions counted started in range.
        assert kwargs["params"][1] == {"start": before.start}
        assert kwargs["state_query"] == f"session.timestamp:>={int(self.params.start.timestamp())}"
        assert kwargs["query_string"] == "has:user.id"
        joins = kwargs["additional_queries"].users
        assert joins == [
            sessions_join,
            # Error terms become joins bounded to the range, so the wider request keeps them.
            UserJoin(
                "occurrences",
                "level:fatal",
                "",
                self.params.start.timestamp(),
                self.params.end.timestamp(),
            ),
            # And the users must have a session that started in `before`.
            UserJoin(
                "sessions",
                "has:user.id",
                "",
                before.start.timestamp(),
                before.end.timestamp(),
            ),
        ]

    @patch.object(users, "fetch_active_users", return_value=(0, []))
    @patch.object(Sessions, "run_timeseries_query")
    @patch.object(users, "_count_returning", return_value=0)
    @patch.object(users, "_run_sessions")
    def test_error_terms_join_every_read(
        self, run_sessions: Any, returning: Any, timeseries: Any, active: Any
    ) -> None:
        run_sessions.return_value = []
        timeseries.return_value.data = {"data": []}
        users.fetch_user_stats(self.params, "error.type:TypeError", None)
        for call in run_sessions.call_args_list:
            assert call.kwargs["occurrences"] == ["error.type:TypeError"]
        assert timeseries.call_args.kwargs["additional_queries"].occurrences == [
            "error.type:TypeError"
        ]


class ActivityGranularityTest(UserQueryTestCase):
    def test_fits_the_buckets(self) -> None:
        # 7 days in at most 24 buckets: 12 hours.
        assert users.activity_granularity(self.params) == 12 * 3600
        # 7 days in at most 48 buckets: 4 hours.
        assert users.activity_granularity(self.params, 48) == 4 * 3600


class FetchUsersTest(UserQueryTestCase):
    @patch.object(users, "fetch_new_users", return_value={"a"})
    @patch.object(users, "fetch_user_activity", return_value={"a": [1, 0, 2]})
    @patch.object(users, "fetch_user_markers", return_value={})
    @patch.object(users, "fetch_latest_attributes")
    @patch.object(users, "fetch_user_error_counts")
    @patch.object(users, "_run_sessions")
    def test_sorts_by_errors_after_reading_them(
        self,
        run_sessions: Any,
        error_counts: Any,
        latest: Any,
        markers: Any,
        activity: Any,
        new_users: Any,
    ) -> None:
        run_sessions.return_value = [
            {"user.id": "a", users.SESSIONS: 3, users.LAST_SEEN: 100},
            {"user.id": "b", users.SESSIONS: 1, users.LAST_SEEN: 200},
        ]
        error_counts.return_value = {"a": (1, 1), "b": (7, 2)}
        latest.return_value = {"a": {"release": "1.0", "country": "DE"}}

        rows = users.fetch_users(self.params, "", "errors", 0, 10)

        assert [row["userId"] for row in rows] == ["b", "a"]
        assert rows[0]["errors"] == 7 and rows[0]["issues"] == 2
        assert rows[1]["release"] == "1.0"
        assert rows[1]["country"] == "DE"
        assert rows[1]["isNew"] is True
        assert rows[1]["activity"] == [1, 0, 2]
        assert rows[0]["isNew"] is False


class UserClassifiersTest(UserQueryTestCase):
    def verdict(self, session: str, attribute: str, matched: str, **extra: Any) -> dict[str, Any]:
        return {
            "session.id": session,
            "timestamp": "2026-12-21T12:00:00+00:00",
            "trace": "1" * 32,
            "release": "chat@3.1.0",
            "classifier.name": attribute,
            "classifier.label": attribute.replace("_", " ").capitalize(),
            "classifier.matched": matched,
            "tags[classifier.probability,number]": 0.95 if matched == "true" else 0.05,
            "tags[classifier.threshold,number]": 0.8,
            "classifier.polarity": "negative",
            "classifier.model": "local-rules",
            "classifier.evidence": '{"kind": "message", "role": "user", "excerpt": "useless"}',
            "classifier.span_id": "a2",
            "gen_ai.conversation.id": "conv-1",
            **extra,
        }

    @patch.object(users, "_run_sessions")
    def test_history_across_sessions(self, run_sessions: Any) -> None:
        a, b = "6361289d8b9b49ebad8e3dd10d34df7f", "7361289d8b9b49ebad8e3dd10d34df7f"
        run_sessions.return_value = [
            self.verdict(a, "user_frustrated", "true"),
            # An older verdict about the same conversation.
            self.verdict(a, "user_frustrated", "false"),
            self.verdict(b, "user_frustrated", "false", **{"gen_ai.conversation.id": "conv-2"}),
            self.verdict(a, "repeated_tool_failures", "false"),
        ]

        history = users.fetch_user_classifiers(self.params, "cust-4217")

        query = run_sessions.call_args[0][1]
        assert query == 'user.id:"cust-4217" has:classifier.name'
        assert history["models"] == ["local-rules"]
        assert history["summary"] == [
            {
                "attribute": "user_frustrated",
                "label": "User frustrated",
                "polarity": "negative",
                "sessions": 2,
                "matched": 1,
            },
            {
                "attribute": "repeated_tool_failures",
                "label": "Repeated tool failures",
                "polarity": "negative",
                "sessions": 1,
                "matched": 0,
            },
        ]
        first = history["verdicts"][0]
        assert len(history["verdicts"]) == 3
        assert first["sessionId"] == "6361289d-8b9b-49eb-ad8e-3dd10d34df7f"
        assert first["matched"] is True
        assert first["probability"] == 0.95
        assert first["evidence"] == {"kind": "message", "role": "user", "excerpt": "useless"}
        assert first["conversationId"] == "conv-1"
        assert first["release"] == "chat@3.1.0"
