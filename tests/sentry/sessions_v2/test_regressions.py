"""Session cohort regressions with Snuba's RPCs replaced by an in-memory session store: these
never touch ClickHouse.

`FakeSessions` answers `Sessions.run_table_query` the way the sessions dataset would for the
few shapes the regression queries ask for (filters on `key:value`, `has:key`, group by one column,
`count_unique(session.id)` and `marker_rate(...)` of `key:value` / `key:>n` queries), over a
list of sessions with a time each.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.grouptype import SessionHealthRegressionGroupType
from sentry.sessions_v2.marker_evaluation import MarkerSpec
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.sessions_v2.regressions import (
    ProjectRegressions,
    RegressionThresholds,
    StoredFinding,
    _Rate,
    _Scope,
    dedupe_findings,
    evaluate_project,
    finding_key,
    two_proportion_z,
    volume_z,
)
from sentry.sessions_v2.tasks import (
    run_session_regression_detector,
    schedule_session_regression_detectors,
)
from sentry.testutils.cases import TestCase

MODULE = "sentry.sessions_v2.regressions"
FEATURE = "organizations:sessions-v2"
WINDOW_END = datetime(2024, 12, 21, 3, 0, tzinfo=UTC)
FRUSTRATED = "tags[sentry.enrichment.user_frustrated,number]:>=0.8"


@dataclass
class FakeSession:
    at: datetime
    attrs: dict[str, str] = field(default_factory=dict)
    statuses: tuple[str, ...] = ("exited",)
    errors: int = 0
    id: str = field(default_factory=lambda: str(uuid4()))

    def rows(self) -> list[dict[str, Any]]:
        # One row per status the session was in, the way Relay writes updates.
        return [
            {**self.attrs, "session.status": status, "session.errors": self.errors}
            for status in self.statuses
        ]


_TERM = re.compile(r'(!?)(has:)?([\w.\[\],]+)(?::(\[[^\]]*\]|"[^"]*"|[^\s]+))?')


def _term_matcher(term: str) -> Callable[[dict[str, Any]], bool]:
    match = _TERM.fullmatch(term)
    assert match, term
    negated, has, key, value = match.groups()
    if has:
        return lambda row: (row.get(key) not in (None, "")) != bool(negated)
    assert value is not None, term
    if value.startswith("["):
        values = [v.strip().strip('"') for v in value[1:-1].split(",")]
        return lambda row: (str(row.get(key)) in values) != bool(negated)
    if value.startswith(">"):
        bound = float(value[1:])
        return lambda row: float(row.get(key) or 0) > bound
    value = value.strip('"')
    return lambda row: (str(row.get(key)) == value) != bool(negated)


def _query_matcher(query: str) -> Callable[[dict[str, Any]], bool]:
    terms = re.findall(r'[^\s"\[]+(?:"[^"]*"|\[[^\]]*\])?[^\s]*', query)
    matchers = [_term_matcher(term) for term in terms]
    return lambda row: all(m(row) for m in matchers)


class FakeSessions:
    def __init__(self, sessions: Sequence[FakeSession]) -> None:
        self.sessions = list(sessions)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *, params: SnubaParams, query_string: str, **kwargs: Any) -> Any:
        self.calls.append({"query_string": query_string, **kwargs})
        assert params.start is not None and params.end is not None
        matches = _query_matcher(query_string)
        in_range = [
            s
            for s in self.sessions
            if params.start <= s.at < params.end and any(matches(row) for row in s.rows())
        ]
        columns: list[str] = kwargs["selected_columns"]
        groupbys = [c for c in columns if "(" not in c]
        groups: dict[tuple[str, ...], list[FakeSession]] = defaultdict(list)
        for session in in_range:
            key = tuple(str(session.attrs.get(g, "")) for g in groupbys)
            groups[key].append(session)
        data = []
        for key, members in groups.items():
            row: dict[str, Any] = dict(zip(groupbys, key))
            for column in columns:
                if column == "count_unique(session.id)":
                    row[column] = len(members)
                elif column.startswith("marker_rate(`"):
                    hit = _query_matcher(column[len("marker_rate(`") : -2])
                    hits = sum(1 for s in members if any(hit(r) for r in s.rows()))
                    row[column] = hits / len(members) if members else 0
                elif column.startswith("count_unique_if(`") and column.endswith("`,session.id)"):
                    hit = _query_matcher(column[len("count_unique_if(`") : -len("`,session.id)")])
                    row[column] = sum(1 for s in members if any(hit(r) for r in s.rows()))
            data.append(row)
        orderby = kwargs.get("orderby")
        if orderby:
            data.sort(key=lambda row: -row.get("count_unique(session.id)", 0))
        return {"data": data[: kwargs["limit"]]}


def sessions_over(count: int, start: datetime, hours: float, **kwargs: Any) -> list[FakeSession]:
    """`count` sessions spread over `hours` from `start`."""
    step = timedelta(hours=hours) / max(count, 1)
    return [FakeSession(at=start + step * i, **kwargs) for i in range(count)]


def rollout_story() -> list[FakeSession]:
    """web-shop@2.4.0 errors more, only with new_checkout on Safari in DE."""
    baseline_start = WINDOW_END - timedelta(days=8)
    today = WINDOW_END - timedelta(days=1)
    base = {"release": "web-shop@2.4.0", "os.name": "macOS", "flags.new_checkout": "false"}
    sessions = []
    # A week of healthy-ish sessions: 3% errored.
    for day in range(7):
        start = baseline_start + timedelta(days=day)
        sessions += sessions_over(97, start, 23, attrs={**base, "browser.name": "Chrome"})
        sessions += sessions_over(
            3, start, 23, attrs={**base, "browser.name": "Chrome"}, statuses=("ok", "errored")
        )

    # Today: flag-on Safari sessions in DE error a lot. Flag-on sessions elsewhere, Safari
    # without the flag and DE without the flag are as healthy as before, so the split has to
    # name all three.
    def cohort(flag: str, browser: str, country: str) -> dict[str, str]:
        return {
            **base,
            "flags.new_checkout": flag,
            "browser.name": browser,
            "user.geo.country_code": country,
        }

    errored = ("ok", "errored")
    sessions += sessions_over(30, today, 23, attrs=cohort("true", "Safari", "DE"), statuses=errored)
    sessions += sessions_over(5, today, 23, attrs=cohort("true", "Safari", "DE"))
    sessions += sessions_over(10, today, 23, attrs=cohort("true", "Chrome", "DE"))
    sessions += sessions_over(10, today, 23, attrs=cohort("true", "Safari", "US"))
    sessions += sessions_over(10, today, 23, attrs=cohort("false", "Safari", "US"))
    sessions += sessions_over(10, today, 23, attrs=cohort("false", "Chrome", "DE"))
    sessions += sessions_over(23, today, 23, attrs=cohort("false", "Chrome", "US"))
    sessions += sessions_over(2, today, 23, attrs=cohort("false", "Chrome", "US"), statuses=errored)
    return sessions


class StatsTest(TestCase):
    def test_two_proportion_z(self) -> None:
        assert two_proportion_z(_Rate(0, 0), _Rate(1, 10)) is None
        assert two_proportion_z(_Rate(5, 10), _Rate(5, 10)) == 0
        z = two_proportion_z(_Rate(30, 100), _Rate(21, 700))
        assert z is not None and z > 8

    def test_volume_z(self) -> None:
        assert volume_z(100, []) is None
        assert volume_z(100, [100] * 7) == 0
        # A flat baseline still has Poisson noise: 400 vs 100 is 30 sigma, not infinite.
        assert volume_z(400, [100] * 7) == 30
        z = volume_z(20_000, [400, 380, 420, 410, 390, 405, 395])
        assert z is not None and z > 100


def _finding(marker_id: str, delta: float, sessions: float, kind: str = "marker") -> StoredFinding:
    return {
        "kind": kind,  # type: ignore[typeddict-item]
        "marker": marker_id,
        "markerId": marker_id,
        "metric": marker_id,
        "baseline": 0.0,
        "current": delta,
        "delta": delta,
        "zScore": 5.0,
        "split": [],
        "sessions": sessions,
    }


class DedupeFindingsTest(TestCase):
    def test_release_that_explains_the_project_keeps_it(self) -> None:
        project = _Scope(None, [_finding("errored", 0.05, 1000)])
        bad = _Scope("2.4.0", [_finding("errored", 0.2, 200)])
        other = _Scope("2.3.1", [_finding("errored", 0.03, 800)])

        dedupe_findings([project, bad, other], 0.5)

        assert project.findings == []
        assert [f["markerId"] for f in bad.findings] == ["errored"]
        assert other.findings == []

    def test_project_keeps_a_change_no_release_explains(self) -> None:
        # 50 extra hits for the project, 20 and 18 for its releases: everywhere at once.
        project = _Scope(None, [_finding("errored", 0.05, 1000)])
        a = _Scope("a", [_finding("errored", 0.04, 500)])
        b = _Scope("b", [_finding("errored", 0.036, 500)])

        dedupe_findings([project, a, b], 0.5)

        assert [f["markerId"] for f in project.findings] == ["errored"]
        assert a.findings == b.findings == []

    def test_release_only_and_opposite_directions(self) -> None:
        # A release that improved doesn't explain a project-wide regression.
        project = _Scope(None, [_finding("errored", 0.05, 1000)])
        better = _Scope("a", [_finding("errored", -0.2, 500)])
        # Only releases saw it: the largest change is kept.
        small = _Scope("b", [_finding("crashed", 0.1, 50)])
        large = _Scope("c", [_finding("crashed", 0.05, 400)])

        dedupe_findings([project, better, small, large], 0.5)

        assert [f["markerId"] for f in project.findings] == ["errored"]
        assert better.findings == small.findings == []
        assert [f["markerId"] for f in large.findings] == ["crashed"]

    def test_key_is_the_same_for_every_release_and_cohort(self) -> None:
        tonight: StoredFinding = {
            **_finding("errored", 0.2, 200),
            "split": [{"key": "browser.name", "value": "Safari"}],
        }
        last_night = _finding("errored", 0.1, 900)
        assert finding_key(tonight) == finding_key(last_night) == "marker:errored"
        assert finding_key(_finding("volume", 10, 0, kind="volume")) == "volume:volume"


class FlagKeysTest(TestCase):
    def test_flag_keys_of_any_type(self) -> None:
        # SDKs send flags as booleans (setSessionAttribute('flags.x', true)) as well as strings,
        # so the flag keys of any type are asked for.
        response = MagicMock()
        response.attributes = [MagicMock(), MagicMock()]
        response.attributes[0].name = "flags.new_checkout"
        response.attributes[1].name = "plan"
        computer = ProjectRegressions(self.project, datetime.now(UTC))
        with patch(f"{MODULE}.attribute_names_rpc", return_value=response) as rpc:
            assert computer.flag_keys() == ["flags.new_checkout"]
        request = rpc.call_args.args[0]
        assert request.type == AttributeKey.Type.TYPE_UNSPECIFIED
        assert request.value_substring_match == "flags."


class RegressionsTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.flag_keys = patch.object(
            ProjectRegressions, "_fetch_flag_keys", return_value=["flags.new_checkout"]
        )
        self.flag_keys.start()
        self.addCleanup(self.flag_keys.stop)
        self.enrichment = patch(f"{MODULE}.EnrichmentAttributes.run_table_query")
        self.enrichment_mock = self.enrichment.start()
        self.enrichment_mock.return_value = {"data": []}
        self.addCleanup(self.enrichment.stop)

    def fake(self, sessions: Sequence[FakeSession]) -> FakeSessions:
        fake = FakeSessions(sessions)
        patcher = patch(f"{MODULE}.Sessions.run_table_query", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class EvaluateProjectTest(RegressionsTestCase):
    def test_mcp_client_split_ignores_missing_client_names(self) -> None:
        today = WINDOW_END - timedelta(days=1)
        base = {"session.lifecycle": "mcp"}
        cursor = {**base, "mcp.client.name": "cursor"}
        other = {**base, "mcp.client.name": "claude-code"}
        errored = ("ok", "errored")
        # The unnamed cohort has the most excess hits, but is not a client cohort. Cursor
        # accounts for half of the parent's excess, so it is the split once unnamed rows are
        # excluded.
        fake = self.fake(
            [
                *sessions_over(20, today, 23, attrs=base, statuses=errored),
                *sessions_over(10, today, 23, attrs=cursor, statuses=errored),
                *sessions_over(30, today, 23, attrs=other, statuses=errored),
                *sessions_over(40, today, 23, attrs=other),
            ]
        )
        computer = ProjectRegressions(self.project, WINDOW_END)
        marker = MarkerSpec("errored", "Errored", "session.status:errored", "session")

        assert computer.split(_Scope(None), marker, _Rate(60, 100), 0.5) == [
            {"key": "mcp.client.name", "value": "cursor"}
        ]
        split_calls = [call for call in fake.calls if "mcp.client.name" in call["selected_columns"]]
        assert split_calls
        assert all("has:mcp.client.name" in call["query_string"] for call in split_calls)

    def test_rollout_regression_with_split(self) -> None:
        self.fake(rollout_story())

        evaluation = evaluate_project(self.project, WINDOW_END)

        assert evaluation.window_end == WINDOW_END
        # Nothing else moved: no crashed, ANR or unhandled sessions, and the same volume.
        assert list(evaluation.regressions) == ["marker:errored"]
        assert evaluation.holding == {"marker:errored"}
        regression = evaluation.regressions["marker:errored"]
        # The release explains all of the project's change, so it is the release's.
        assert regression.release == "web-shop@2.4.0"
        errored = regression.finding
        assert errored["kind"] == "marker"
        assert errored["metric"] == "marker_rate(`session.status:errored`)"
        assert errored["baseline"] == 0.03
        # 32 of today's 100 sessions errored.
        assert errored["current"] == 0.32
        assert errored["delta"] == 0.29
        assert errored["zScore"] is not None and errored["zScore"] > 3
        assert errored["split"] == [
            {"key": "flags.new_checkout", "value": "true"},
            {"key": "browser.name", "value": "Safari"},
            {"key": "user.geo.country_code", "value": "DE"},
        ]

    def test_no_sessions_queries_nothing_more(self) -> None:
        fake = self.fake([])

        evaluation = evaluate_project(self.project, WINDOW_END)

        assert evaluation.regressions == {}
        assert evaluation.holding == frozenset()
        assert len(fake.calls) == 1

    def test_below_case_threshold_is_only_holding(self) -> None:
        self.fake(rollout_story())

        evaluation = evaluate_project(
            self.project, WINDOW_END, RegressionThresholds(case_delta=0.5)
        )

        assert evaluation.regressions == {}
        assert evaluation.holding == {"marker:errored"}

    def test_saved_marker_of_another_project_is_ignored(self) -> None:
        other = self.create_project(organization=self.organization)
        HealthMarker.objects.create(
            organization=self.organization, project=other, name="Other", query="session.errors:>0"
        )
        mine = HealthMarker.objects.create(
            organization=self.organization, name="Any errors", query="session.errors:>0"
        )
        fake = self.fake(rollout_story())

        evaluation = evaluate_project(self.project, WINDOW_END)

        columns = fake.calls[0]["selected_columns"]
        assert "marker_rate(`session.errors:>0`)" in columns
        assert columns.count("marker_rate(`session.errors:>0`)") == 1
        assert mine.name not in {r.finding["marker"] for r in evaluation.regressions.values()}

    def test_volume_spike_names_the_user(self) -> None:
        baseline_start = WINDOW_END - timedelta(days=8)
        today = WINDOW_END - timedelta(days=1)
        sessions: list[FakeSession] = []
        for day in range(7):
            sessions += sessions_over(
                40, baseline_start + timedelta(days=day), 23, attrs={"user.id": f"u{day}"}
            )
        sessions += sessions_over(40, today, 23, attrs={"user.id": "u-normal"})
        sessions += sessions_over(400, today, 2, attrs={"user.id": "loop-user"})
        self.fake(sessions)

        evaluation = evaluate_project(self.project, WINDOW_END)

        regression = evaluation.regressions["volume:volume"]
        assert regression.release is None
        volume = regression.finding
        assert volume["metric"] == "count_unique(session.id)"
        assert volume["marker"] is None
        assert volume["baseline"] == 40
        assert volume["current"] == 440
        assert volume["delta"] == 400
        assert volume["zScore"] is not None and volume["zScore"] > 4
        assert volume["split"] == [{"key": "user.id", "value": "loop-user"}]

    def test_classifier_rates_count_only_sessions_the_classifier_looked_at(self) -> None:
        self.create_telemetry_classifier(
            name="User frustrated",
            result_attribute="user_frustrated",
            prebuilt_classifier_key="conversation_frustrated_user",
        )
        today = WINDOW_END - timedelta(days=1)
        baseline_start = WINDOW_END - timedelta(days=8)
        release = {"release": "web-shop@2.4.0"}

        def verdict(matched: bool) -> dict[str, str]:
            return {
                **release,
                "classifier.name": "user_frustrated",
                "classifier.user_frustrated": "true" if matched else "false",
            }

        fake = self.fake(
            [
                *rollout_story(),
                # A week of conversations: 3% frustrated. Tonight: 30%.
                *sessions_over(21, baseline_start, 24 * 7 - 1, attrs=verdict(True)),
                *sessions_over(679, baseline_start, 24 * 7 - 1, attrs=verdict(False)),
                *sessions_over(30, today, 23, attrs=verdict(True)),
                *sessions_over(70, today, 23, attrs=verdict(False)),
            ]
        )

        evaluation = evaluate_project(self.project, WINDOW_END)

        # The rates are read from the verdict rows of the sessions dataset, never from the
        # enrichment rows.
        classifier_calls = [
            call
            for call in fake.calls
            if "count_unique_if(`has:classifier.user_frustrated`,session.id)"
            in call["selected_columns"]
        ]
        assert classifier_calls
        assert all(call["query_string"] == "has:classifier.name" for call in classifier_calls)
        assert not any(
            "gen_ai.conversation.id" in str(call.kwargs)
            for call in self.enrichment_mock.call_args_list
        )

        # Once, under the release that explains it, not again for the project.
        regression = evaluation.regressions["classifier:classifier:user_frustrated"]
        assert regression.release == "web-shop@2.4.0"
        classifier = regression.finding
        assert classifier["marker"] == "User frustrated"
        assert classifier["baseline"] == 0.03
        assert classifier["current"] == 0.3
        # Out of the 100 sessions the classifier looked at tonight, not the release's 230.
        assert classifier["sessions"] == 100
        assert classifier["metric"] == "classifier_rate(user_frustrated)"

    def test_conversation_marker_counts_sessions(self) -> None:
        marker = HealthMarker.objects.create(
            organization=self.organization,
            name="Frustrated sessions",
            query=FRUSTRATED,
            kind=HealthMarkerKind.CONVERSATION,
        )
        self.fake(rollout_story())

        def enrichment(**kwargs: Any) -> Any:
            columns = kwargs["selected_columns"]
            current = kwargs["params"].start == WINDOW_END - timedelta(days=1)
            if "count_unique(sentry.session_id)" not in columns:
                return {"data": []}
            row: dict[str, Any] = {
                "count_unique(sentry.session_id)": 50,
                f"count_unique_if(`{FRUSTRATED}`,sentry.session_id)": 25 if current else 7,
            }
            if "release" in columns:
                row["release"] = "web-shop@2.4.0"
            return {"data": [row]}

        self.enrichment_mock.side_effect = enrichment

        evaluation = evaluate_project(self.project, WINDOW_END)

        finding = evaluation.regressions[f"marker:{marker.id}"].finding
        # Out of all the release's sessions: 100 today, 700 over the week before.
        assert finding["current"] == 0.25
        assert finding["baseline"] == 0.01
        assert finding["markerId"] == str(marker.id)


class TasksTest(TestCase):
    @patch("sentry.sessions_v2.tasks.run_session_regression_detector.delay")
    def test_nightly_fans_out_to_enabled_orgs(self, delay: MagicMock) -> None:
        other_org = self.create_organization()
        self.create_project(organization=other_org)
        project = self.project

        with self.feature({FEATURE: [self.organization.slug]}):
            schedule_session_regression_detectors()

        assert [call.kwargs["project_id"] for call in delay.call_args_list] == [project.id]

    @patch("sentry.sessions_v2.detector.run_session_regression_detector")
    def test_project_task(self, run: MagicMock) -> None:
        window_end = WINDOW_END.isoformat()
        run_session_regression_detector(project_id=self.project.id, window_end=window_end)
        run.assert_not_called()

        with self.feature(FEATURE):
            run_session_regression_detector(project_id=self.project.id, window_end=window_end)
        run.assert_called_once_with(self.project, WINDOW_END)


class GroupTypeTest(TestCase):
    def test_gated_by_sessions_v2(self) -> None:
        assert not SessionHealthRegressionGroupType.allow_ingest(self.organization)
        assert SessionHealthRegressionGroupType.build_visible_feature_name() == [FEATURE]
        with self.feature(FEATURE):
            assert SessionHealthRegressionGroupType.allow_ingest(self.organization)
            assert SessionHealthRegressionGroupType.allow_post_process_group(self.organization)
