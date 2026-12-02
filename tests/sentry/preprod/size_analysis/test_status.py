from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext

from sentry.preprod.models import PreprodArtifact, PreprodArtifactSizeMetrics
from sentry.preprod.size_analysis.status import (
    REASON_STATUS,
    BaseLookup,
    MatchingRule,
    SizeStatus,
    SizeStatusReason,
    SizeStatusResult,
    calculate_size_status,
    derive_size_status,
    load_size_status_inputs,
)
from sentry.preprod.vcs.status_checks.size.rules import (
    ENABLED_OPTION_KEY,
    RULES_OPTION_KEY,
    InvalidRulesReason,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.task_runner import BurstTaskRunner
from sentry.testutils.silo import cell_silo_test

NOW = datetime(2025, 12, 1, 12, tzinfo=UTC)
MB = 1024 * 1024

ArtifactState = PreprodArtifact.ArtifactState
ArtifactType = PreprodArtifact.ArtifactType
ErrorCode = PreprodArtifactSizeMetrics.ErrorCode
MetricsArtifactType = PreprodArtifactSizeMetrics.MetricsArtifactType
SizeAnalysisState = PreprodArtifactSizeMetrics.SizeAnalysisState
Reason = SizeStatusReason

VALID: dict[str, Any] = {
    "id": "rule",
    "metric": "install_size",
    "measurement": "absolute",
    "value": 200 * MB,
}
OTHER_APP: dict[str, Any] = {**VALID, "filterQuery": "app_id:com.example.other"}

COMPLETED: dict[str, Any] = {"state": SizeAnalysisState.COMPLETED}
FAILED: dict[str, Any] = {"state": SizeAnalysisState.FAILED}
PENDING: dict[str, Any] = {"state": SizeAnalysisState.PENDING}
NO_QUOTA: dict[str, Any] = {"state": SizeAnalysisState.NOT_RAN, "error_code": ErrorCode.NO_QUOTA}
SKIPPED: dict[str, Any] = {"state": SizeAnalysisState.NOT_RAN, "error_code": ErrorCode.SKIPPED}
NOT_RAN_OTHER: dict[str, Any] = {"state": SizeAnalysisState.NOT_RAN, "error_code": None}

MISSING_IDENTITIES: list[dict[str, Any]] = [
    {"app_id": None},
    {"app_id": ""},
    {"artifact_type": None},
    {"app_id": None, "artifact_type": None},
    {"app_id": "", "artifact_type": None},
]

EARLY_REASONS = frozenset(
    {
        Reason.CHECKS_DISABLED,
        Reason.NOT_SIZE_BUILD,
        Reason.INVALID_RULES,
        Reason.NO_RULES,
        Reason.NO_QUOTA,
        Reason.ARTIFACT_FAILED,
        Reason.ARTIFACT_PROCESSING,
        Reason.MAIN_METRIC_MISSING,
        Reason.SKIPPED_MISSING_IDENTITY,
        Reason.SKIPPED_AFTER_RESULTS,
        Reason.SKIPPED,
        Reason.ANALYSIS_FAILED,
        Reason.ANALYSIS_UNFINISHED,
        Reason.MISSING_IDENTITY,
    }
)

REASONS_BY_STATUS: dict[str | None, list[str]] = {
    None: ["checks_disabled", "not_size_build"],
    "failure": [
        "invalid_rules",
        "no_quota",
        "artifact_failed",
        "skipped_missing_identity",
        "skipped_after_results",
        "main_metric_missing",
        "analysis_failed",
        "missing_identity",
        "head_value_missing",
        "base_may_have_failed",
        "base_failed",
        "base_no_quota",
        "base_skipped",
        "base_not_ran_other",
        "base_value_unusable",
        "base_component_unknown",
        "base_missing_timed_out",
        "base_unfinished_timed_out",
    ],
    "action_required": ["over_limit"],
    "pending": ["artifact_processing", "analysis_unfinished", "base_missing", "base_unfinished"],
    "success": [
        "no_rules",
        "skipped",
        "within_limits",
        "first_upload",
        "no_base_sha",
        "new_component",
        "nothing_to_check",
    ],
}


def test_reason_statuses() -> None:
    assert list(REASON_STATUS) == list(SizeStatusReason)
    assert list(REASON_STATUS.items()) == [
        (reason, status) for status, reasons in REASONS_BY_STATUS.items() for reason in reasons
    ]
    assert list(SizeStatus) == ["failure", "action_required", "pending", "success"]


class SizeStatusTestCase(TestCase):
    def set_rules(self, rules: object) -> None:
        self.project.update_option(RULES_OPTION_KEY, rules)

    def create_artifact(self, **artifact_fields: Any) -> PreprodArtifact:
        return self.create_preprod_artifact(
            **{
                "state": ArtifactState.PROCESSED,
                "artifact_type": ArtifactType.APK,
                "app_id": "com.example.app",
                "date_added": NOW - timedelta(minutes=1),
                **artifact_fields,
            }
        )


@cell_silo_test
class SizeStatusEarlyDecisionTest(SizeStatusTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.set_rules([VALID])

    def create_build(
        self, main_metric: dict[str, Any] = COMPLETED, **artifact_fields: Any
    ) -> PreprodArtifact:
        artifact = self.create_artifact(**artifact_fields)
        self.create_preprod_artifact_size_metrics(
            artifact,
            metrics_type=MetricsArtifactType.MAIN_ARTIFACT,
            max_install_size=150 * MB,
            **main_metric,
        )
        return artifact

    def create_watch_metric(self, artifact: PreprodArtifact, **fields: Any) -> None:
        self.create_preprod_artifact_size_metrics(
            artifact,
            metrics_type=MetricsArtifactType.WATCH_ARTIFACT,
            identifier="com.example.app.watch",
            **fields,
        )

    def assert_result(
        self,
        artifact: PreprodArtifact,
        status: SizeStatus | None,
        reason: SizeStatusReason,
        *,
        invalid_rules_reason: InvalidRulesReason | None = None,
        head_had_saved_results: bool = False,
        has_matching_rule: MatchingRule = MatchingRule.NOT_APPLICABLE,
        base_lookup: BaseLookup = BaseLookup.NOT_REACHED,
    ) -> None:
        assert calculate_size_status(artifact, now=NOW) == SizeStatusResult(
            status=status,
            reason=reason,
            all_reasons=(reason,),
            triggered_rules=(),
            invalid_rules_reason=invalid_rules_reason,
            head_had_saved_results=head_had_saved_results,
            has_matching_rule=has_matching_rule,
            base_lookup=base_lookup,
            base_artifact_id=None,
            base_upload_offset_seconds=None,
            needed_base_metrics=(),
            other_completed_base=None,
        )

    def test_early_reasons(self) -> None:
        no_main = self.create_artifact()
        self.create_watch_metric(no_main)
        cases: list[tuple[SizeStatusReason, list[object], PreprodArtifact, dict[str, Any]]] = [
            (Reason.NOT_SIZE_BUILD, [VALID], self.create_artifact(), {}),
            (
                Reason.INVALID_RULES,
                [VALID, 1],
                self.create_build(),
                {"invalid_rules_reason": InvalidRulesReason.RULE_NOT_AN_OBJECT},
            ),
            (Reason.NO_RULES, [], self.create_build(), {}),
            (
                Reason.NO_QUOTA,
                [VALID],
                self.create_build(NO_QUOTA),
                {"has_matching_rule": MatchingRule.YES},
            ),
            (Reason.ARTIFACT_FAILED, [VALID], self.create_build(state=ArtifactState.FAILED), {}),
            (
                Reason.ARTIFACT_PROCESSING,
                [VALID],
                self.create_build(state=ArtifactState.UPLOADED),
                {},
            ),
            (Reason.MAIN_METRIC_MISSING, [VALID], no_main, {}),
            (
                Reason.SKIPPED_MISSING_IDENTITY,
                [VALID],
                self.create_build(SKIPPED, app_id=None),
                {},
            ),
            (
                Reason.SKIPPED_AFTER_RESULTS,
                [VALID],
                self.create_build({**SKIPPED, "analysis_file_id": 1}),
                {"head_had_saved_results": True},
            ),
            (Reason.SKIPPED, [VALID], self.create_build(SKIPPED), {}),
            (Reason.ANALYSIS_FAILED, [VALID], self.create_build(FAILED), {}),
            (Reason.ANALYSIS_UNFINISHED, [VALID], self.create_build(PENDING), {}),
            (Reason.MISSING_IDENTITY, [OTHER_APP], self.create_build(artifact_type=None), {}),
        ]
        assert {reason for reason, *_ in cases} | {Reason.CHECKS_DISABLED} == EARLY_REASONS

        for reason, rules, build, expected in cases:
            with self.subTest(reason=reason):
                self.set_rules(rules)
                self.assert_result(build, REASON_STATUS[reason], reason, **expected)

    def test_checks_disabled_comes_first(self) -> None:
        self.project.update_option(ENABLED_OPTION_KEY, False)
        self.set_rules([VALID, 1])

        self.assert_result(self.create_build(), None, Reason.CHECKS_DISABLED)
        self.assert_result(self.create_artifact(), None, Reason.CHECKS_DISABLED)

    def test_no_quota_comes_before_artifact_state(self) -> None:
        for state in ArtifactState:
            with self.subTest(state=state.name):
                self.assert_result(
                    self.create_build(NO_QUOTA, state=state),
                    SizeStatus.FAILURE,
                    Reason.NO_QUOTA,
                    has_matching_rule=MatchingRule.YES,
                )

    def test_no_quota_without_a_matching_rule(self) -> None:
        self.set_rules([OTHER_APP])

        self.assert_result(
            self.create_build(NO_QUOTA),
            SizeStatus.FAILURE,
            Reason.NO_QUOTA,
            has_matching_rule=MatchingRule.NO,
        )

    def test_no_quota_matching_rule_is_unknown_without_identity(self) -> None:
        for rule in (VALID, OTHER_APP):
            self.set_rules([rule])
            for identity in MISSING_IDENTITIES:
                with self.subTest(rule=rule, identity=identity):
                    self.assert_result(
                        self.create_build(NO_QUOTA, **identity),
                        SizeStatus.FAILURE,
                        SizeStatusReason.NO_QUOTA,
                        has_matching_rule=MatchingRule.UNKNOWN,
                    )

    def test_artifact_state_comes_before_skip(self) -> None:
        cases = [
            (ArtifactState.FAILED, SizeStatus.FAILURE, Reason.ARTIFACT_FAILED),
            (ArtifactState.UPLOADING, SizeStatus.PENDING, Reason.ARTIFACT_PROCESSING),
        ]

        for state, status, reason in cases:
            with self.subTest(state=state.name):
                self.assert_result(self.create_build(SKIPPED, state=state), status, reason)

    def test_error_update_never_succeeds(self) -> None:
        cases = [
            (SKIPPED, Reason.ARTIFACT_FAILED),
            (NO_QUOTA, Reason.NO_QUOTA),
            (PENDING, Reason.ARTIFACT_FAILED),
        ]

        for main_metric, reason in cases:
            with self.subTest(main_metric=main_metric):
                build = self.create_build(
                    main_metric, state=ArtifactState.FAILED, app_id=None, artifact_type=None
                )
                result = calculate_size_status(build, now=NOW)
                assert (result.status, result.reason) == (SizeStatus.FAILURE, reason)

    def test_skip_after_results(self) -> None:
        build = self.create_build({**SKIPPED, "analysis_file_id": 1})
        self.create_watch_metric(build)

        self.assert_result(
            build,
            SizeStatus.FAILURE,
            Reason.SKIPPED_AFTER_RESULTS,
            head_had_saved_results=True,
        )

    def test_xcarchive_is_a_real_type(self) -> None:
        self.assert_result(
            self.create_build(SKIPPED, artifact_type=ArtifactType.XCARCHIVE),
            SizeStatus.SUCCESS,
            Reason.SKIPPED,
        )

    def test_failed_metric_wins_in_any_order(self) -> None:
        main_first = self.create_build(PENDING)
        self.create_watch_metric(main_first, **FAILED)
        watch_first = self.create_artifact()
        self.create_watch_metric(watch_first, **FAILED)
        self.create_preprod_artifact_size_metrics(
            watch_first, metrics_type=MetricsArtifactType.MAIN_ARTIFACT, **PENDING
        )

        self.assert_result(main_first, SizeStatus.FAILURE, Reason.ANALYSIS_FAILED)
        self.assert_result(watch_first, SizeStatus.FAILURE, Reason.ANALYSIS_FAILED)

    def test_metric_state_comes_before_missing_identity(self) -> None:
        self.assert_result(
            self.create_build(PENDING, app_id=None, artifact_type=None),
            SizeStatus.PENDING,
            Reason.ANALYSIS_UNFINISHED,
        )
        self.assert_result(
            self.create_build(FAILED, app_id=None, artifact_type=None),
            SizeStatus.FAILURE,
            Reason.ANALYSIS_FAILED,
        )


HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40
MAIN_ID = "com.example.app"
WATCH_ID = "com.example.app.watch"
CLIP_ID = "com.example.app.clip"

MAIN = MetricsArtifactType.MAIN_ARTIFACT
WATCH = MetricsArtifactType.WATCH_ARTIFACT
CLIP = MetricsArtifactType.APP_CLIP_ARTIFACT

ABSOLUTE: dict[str, Any] = {**VALID, "id": "absolute"}
ABSOLUTE_DIFF: dict[str, Any] = {
    **VALID,
    "id": "absolute_diff",
    "measurement": "absolute_diff",
    "value": 60 * MB,
}
RELATIVE_DIFF: dict[str, Any] = {
    **VALID,
    "id": "relative_diff",
    "measurement": "relative_diff",
    "value": 60,
}
MAIN_GROWTH: dict[str, Any] = {**ABSOLUTE_DIFF, "id": "growth", "value": 10 * MB}
ALL_GROWTH: dict[str, Any] = {**MAIN_GROWTH, "artifactType": "all_artifacts"}
WATCH_GROWTH: dict[str, Any] = {**MAIN_GROWTH, "artifactType": "watch_artifact"}

type LateCase = tuple[SizeStatusReason, list[dict[str, Any]], Callable[[], PreprodArtifact]]


@cell_silo_test
class SizeStatusRuleTest(SizeStatusTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.head_comparison = self.create_commit_comparison(
            head_sha=HEAD_SHA, base_sha=BASE_SHA, head_repo_name="owner/repo"
        )
        self.base_comparison = self.create_commit_comparison(
            head_sha=BASE_SHA, base_sha="c" * 40, head_repo_name="owner/repo"
        )
        self.other_comparison = self.create_commit_comparison(
            head_sha="d" * 40, base_sha="e" * 40, head_repo_name="owner/repo"
        )

    @contextmanager
    def scenario(self, **params: object) -> Generator[None]:
        with self.subTest(**params):
            PreprodArtifact.objects.all().delete()
            yield

    def create_metric(
        self,
        artifact: PreprodArtifact,
        component: MetricsArtifactType = MAIN,
        *,
        size: int | None,
        identifier: str | None = None,
        **fields: Any,
    ) -> None:
        metric = self.create_preprod_artifact_size_metrics(
            artifact, metrics_type=component, identifier=identifier, **fields
        )
        PreprodArtifactSizeMetrics.objects.filter(id=metric.id).update(
            max_install_size=size, max_download_size=MB
        )

    def create_head(
        self, *, age: int = 60, size: int | None = 150 * MB, **fields: Any
    ) -> PreprodArtifact:
        head = self.create_artifact(
            **{
                "commit_comparison": self.head_comparison,
                "date_added": NOW - timedelta(seconds=age),
                **fields,
            }
        )
        self.create_metric(head, size=size)
        return head

    def create_head_with_watch(self, *, age: int = 60) -> PreprodArtifact:
        head = self.create_head(age=age)
        self.create_metric(head, WATCH, size=50 * MB, identifier=WATCH_ID)
        return head

    def create_base_artifact(self, **fields: Any) -> PreprodArtifact:
        return self.create_artifact(
            **{
                "commit_comparison": self.base_comparison,
                "date_added": NOW - timedelta(days=1),
                **fields,
            }
        )

    def create_base(
        self, metric: dict[str, Any] = COMPLETED, *, size: int | None = 100 * MB, **fields: Any
    ) -> PreprodArtifact:
        base = self.create_base_artifact(**fields)
        self.create_metric(base, size=size, **metric)
        return base

    def create_possible_base(self, **fields: Any) -> PreprodArtifact:
        upload_fields: dict[str, Any] = {
            "app_id": None,
            "artifact_type": None,
            "state": ArtifactState.UPLOADED,
            **fields,
        }
        return self.create_base(PENDING, **upload_fields)

    def create_earlier_build(self) -> PreprodArtifact:
        return self.create_base(
            commit_comparison=self.other_comparison, date_added=NOW - timedelta(days=2)
        )

    def assert_result(
        self,
        artifact: PreprodArtifact,
        status: str,
        reason: str,
        base_lookup: str,
        *,
        all_reasons: tuple[str, ...] | None = None,
    ) -> SizeStatusResult:
        result = calculate_size_status(artifact, now=NOW)
        assert (result.status, result.reason, result.all_reasons, result.base_lookup) == (
            status,
            reason,
            all_reasons or (reason,),
            base_lookup,
        )
        return result

    def get_late_cases(self) -> list[LateCase]:
        def with_base(metric: dict[str, Any], *, age: int = 60, **fields: Any) -> PreprodArtifact:
            self.create_base(metric, **fields)
            return self.create_head_with_watch(age=age)

        def with_upload(state: ArtifactState) -> PreprodArtifact:
            self.create_possible_base(state=state)
            return self.create_head_with_watch()

        def with_earlier_build(age: int) -> PreprodArtifact:
            self.create_earlier_build()
            return self.create_head_with_watch(age=age)

        def with_clip(base: PreprodArtifact, metric: dict[str, Any]) -> PreprodArtifact:
            self.create_metric(base, CLIP, size=10 * MB, identifier=CLIP_ID, **metric)
            return self.create_head_with_watch()

        growth = [ALL_GROWTH]
        watch = [WATCH_GROWTH]
        matching = [
            {**ABSOLUTE, "value": 0, "filterQuery": f"app_id:{MAIN_ID} platform_name:android"}
        ]
        return [
            (Reason.HEAD_VALUE_MISSING, growth, lambda: self.create_head(size=None)),
            (Reason.BASE_MAY_HAVE_FAILED, growth, lambda: with_upload(ArtifactState.FAILED)),
            (Reason.BASE_FAILED, growth, lambda: with_base(PENDING, state=ArtifactState.FAILED)),
            (Reason.BASE_NO_QUOTA, growth, lambda: with_base(NO_QUOTA)),
            (Reason.BASE_NO_QUOTA, watch, lambda: with_clip(self.create_base(), NO_QUOTA)),
            (Reason.BASE_SKIPPED, growth, lambda: with_base(SKIPPED)),
            (Reason.BASE_NOT_RAN_OTHER, growth, lambda: with_base(NOT_RAN_OTHER)),
            (Reason.BASE_VALUE_UNUSABLE, growth, lambda: with_base(COMPLETED, size=None)),
            (
                Reason.BASE_COMPONENT_UNKNOWN,
                growth,
                lambda: with_clip(self.create_base_artifact(), COMPLETED),
            ),
            (Reason.BASE_MISSING_TIMED_OUT, growth, lambda: with_earlier_build(600)),
            (Reason.BASE_UNFINISHED_TIMED_OUT, growth, lambda: with_base(PENDING, age=1800)),
            (Reason.OVER_LIMIT, growth, lambda: with_base(COMPLETED)),
            (Reason.OVER_LIMIT, matching, self.create_head),
            (Reason.BASE_MISSING, growth, lambda: with_earlier_build(60)),
            (Reason.BASE_UNFINISHED, growth, lambda: with_base(PENDING)),
            (Reason.BASE_UNFINISHED, watch, lambda: with_clip(self.create_base(), PENDING)),
            (Reason.WITHIN_LIMITS, growth, lambda: with_base(COMPLETED, size=145 * MB)),
            (Reason.FIRST_UPLOAD, growth, self.create_head_with_watch),
            (Reason.NO_BASE_SHA, growth, lambda: self.create_head(commit_comparison=None)),
            (Reason.NEW_COMPONENT, watch, lambda: with_base(COMPLETED)),
            (Reason.NOTHING_TO_CHECK, [OTHER_APP], self.create_head),
        ]

    def test_late_reasons(self) -> None:
        cases = self.get_late_cases()
        assert {reason for reason, _, _ in cases} == set(SizeStatusReason) - EARLY_REASONS

        for index, (reason, rules, create_case) in enumerate(cases):
            with self.scenario(case=index, reason=reason):
                self.set_rules(rules)
                head = create_case()
                with (
                    BurstTaskRunner() as burst,
                    CaptureQueriesContext(connection) as queries,
                ):
                    inputs = load_size_status_inputs(head)
                    with self.assertNumQueries(0):
                        result = derive_size_status(inputs, now=NOW)

                assert (result.status, result.reason) == (REASON_STATUS[reason], reason)
                assert burst.queue == []
                assert {query["sql"].split()[0] for query in queries} == {"SELECT"}

    def test_limits_are_strictly_greater(self) -> None:
        self.create_base()
        within = ("success", "within_limits")
        over = ("action_required", "over_limit")
        cases: list[tuple[dict[str, Any], float, int, tuple[str, str], str]] = [
            (ABSOLUTE, 150 * MB, 150 * MB, within, "not_needed"),
            (ABSOLUTE, 150 * MB - 1, 150 * MB, over, "not_needed"),
            (ABSOLUTE_DIFF, 50 * MB, 150 * MB, within, "selected"),
            (ABSOLUTE_DIFF, 50 * MB - 1, 150 * MB, over, "selected"),
            (RELATIVE_DIFF, 50, 150 * MB, within, "selected"),
            (RELATIVE_DIFF, 49.9, 150 * MB, over, "selected"),
            (RELATIVE_DIFF, 7, 107 * MB, within, "selected"),
            (RELATIVE_DIFF, 7, 107 * MB + 1, over, "selected"),
        ]

        for rule, value, size, (status, reason), base_lookup in cases:
            with self.subTest(measurement=rule["measurement"], value=value, size=size):
                self.set_rules([{**rule, "value": value}])
                self.assert_result(self.create_head(size=size), status, reason, base_lookup)

    def test_base_time_limits(self) -> None:
        self.set_rules([ABSOLUTE_DIFF])
        cases: list[tuple[int, str, str, Callable[[], PreprodArtifact]]] = [
            (600, "base_missing", "missing", self.create_earlier_build),
            (1800, "base_unfinished", "selected", lambda: self.create_base(PENDING)),
        ]

        for limit, reason, base_lookup, create_base in cases:
            for age, status, expected in (
                (limit - 1, "pending", reason),
                (limit, "failure", f"{reason}_timed_out"),
            ):
                with self.scenario(reason=reason, age=age):
                    create_base()
                    self.assert_result(self.create_head(age=age), status, expected, base_lookup)

    def test_failure_comes_before_success(self) -> None:
        self.create_base(NO_QUOTA)
        head = self.create_head()

        for rules in ([MAIN_GROWTH, ABSOLUTE], [ABSOLUTE, MAIN_GROWTH]):
            with self.subTest(rules=rules):
                self.set_rules(rules)
                self.assert_result(
                    head,
                    "failure",
                    "base_no_quota",
                    "selected",
                    all_reasons=("base_no_quota", "within_limits"),
                )

    def test_possible_base_needs_the_same_or_no_app_id(self) -> None:
        self.set_rules([ABSOLUTE_DIFF])
        cases = [
            ("com.example.app", "pending", "base_unfinished", "may_be_processing"),
            ("com.example.other", "success", "first_upload", "first_upload"),
        ]

        for app_id, status, reason, base_lookup in cases:
            with self.scenario(app_id=app_id):
                self.create_possible_base(app_id=app_id, date_added=NOW - timedelta(seconds=1))
                self.assert_result(self.create_head(), status, reason, base_lookup)

    def test_base_fails_before_app_id(self) -> None:
        self.set_rules([MAIN_GROWTH])
        base = self.create_possible_base()
        head = self.create_head()
        self.assert_result(head, "pending", "base_unfinished", "may_be_processing")

        PreprodArtifact.objects.filter(id=base.id).update(state=ArtifactState.FAILED)
        self.assert_result(head, "failure", "base_may_have_failed", "may_have_failed")

    def test_duplicate_base_main_metrics(self) -> None:
        self.set_rules([MAIN_GROWTH])
        head = self.create_head()
        base = self.create_base(size=145 * MB)
        self.create_metric(base, size=145 * MB, identifier=MAIN_ID)

        result = self.assert_result(head, "failure", "base_component_unknown", "selected")
        assert result.other_completed_base is False
