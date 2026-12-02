from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence, Set
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Literal

from django.db.models import Q

from sentry.models.commitcomparison import CommitComparison
from sentry.preprod.models import PreprodArtifact, PreprodArtifactSizeMetrics
from sentry.preprod.vcs.status_checks.size.rules import (
    InvalidRulesReason,
    StrictRules,
    get_status_checks_enabled,
    read_rules_strictly,
)
from sentry.preprod.vcs.status_checks.size.tasks import (
    _fetch_base_size_metrics,
    _get_artifact_filter_context,
    _get_candidate_metrics_for_rule,
    _get_metric_value,
    _rule_matches_artifact,
)
from sentry.preprod.vcs.status_checks.size.types import StatusCheckRule, TriggeredRule

MISSING_BASE_LIMIT_SECONDS = 600
UNFINISHED_BASE_LIMIT_SECONDS = 1800

type Component = tuple[int | None, str | None]
type ComponentMatches = tuple[Component, list[PreprodArtifactSizeMetrics]]
type Check = tuple[StatusCheckRule, PreprodArtifactSizeMetrics]
type NotRanCause = Literal["no_quota", "skipped", "other"]


class SizeStatus(StrEnum):
    FAILURE = "failure"
    ACTION_REQUIRED = "action_required"
    PENDING = "pending"
    SUCCESS = "success"


class SizeStatusReason(StrEnum):
    CHECKS_DISABLED = "checks_disabled"
    NOT_SIZE_BUILD = "not_size_build"

    INVALID_RULES = "invalid_rules"
    NO_QUOTA = "no_quota"
    ARTIFACT_FAILED = "artifact_failed"
    SKIPPED_MISSING_IDENTITY = "skipped_missing_identity"
    SKIPPED_AFTER_RESULTS = "skipped_after_results"
    MAIN_METRIC_MISSING = "main_metric_missing"
    ANALYSIS_FAILED = "analysis_failed"
    MISSING_IDENTITY = "missing_identity"
    HEAD_VALUE_MISSING = "head_value_missing"
    BASE_MAY_HAVE_FAILED = "base_may_have_failed"
    BASE_FAILED = "base_failed"
    BASE_NO_QUOTA = "base_no_quota"
    BASE_SKIPPED = "base_skipped"
    BASE_NOT_RAN_OTHER = "base_not_ran_other"
    BASE_VALUE_UNUSABLE = "base_value_unusable"
    BASE_COMPONENT_UNKNOWN = "base_component_unknown"
    BASE_MISSING_TIMED_OUT = "base_missing_timed_out"
    BASE_UNFINISHED_TIMED_OUT = "base_unfinished_timed_out"

    OVER_LIMIT = "over_limit"

    ARTIFACT_PROCESSING = "artifact_processing"
    ANALYSIS_UNFINISHED = "analysis_unfinished"
    BASE_MISSING = "base_missing"
    BASE_UNFINISHED = "base_unfinished"

    NO_RULES = "no_rules"
    SKIPPED = "skipped"
    WITHIN_LIMITS = "within_limits"
    FIRST_UPLOAD = "first_upload"
    NO_BASE_SHA = "no_base_sha"
    NEW_COMPONENT = "new_component"
    NOTHING_TO_CHECK = "nothing_to_check"


REASON_STATUS: dict[SizeStatusReason, SizeStatus | None] = {
    SizeStatusReason.CHECKS_DISABLED: None,
    SizeStatusReason.NOT_SIZE_BUILD: None,
    SizeStatusReason.INVALID_RULES: SizeStatus.FAILURE,
    SizeStatusReason.NO_QUOTA: SizeStatus.FAILURE,
    SizeStatusReason.ARTIFACT_FAILED: SizeStatus.FAILURE,
    SizeStatusReason.SKIPPED_MISSING_IDENTITY: SizeStatus.FAILURE,
    SizeStatusReason.SKIPPED_AFTER_RESULTS: SizeStatus.FAILURE,
    SizeStatusReason.MAIN_METRIC_MISSING: SizeStatus.FAILURE,
    SizeStatusReason.ANALYSIS_FAILED: SizeStatus.FAILURE,
    SizeStatusReason.MISSING_IDENTITY: SizeStatus.FAILURE,
    SizeStatusReason.HEAD_VALUE_MISSING: SizeStatus.FAILURE,
    SizeStatusReason.BASE_MAY_HAVE_FAILED: SizeStatus.FAILURE,
    SizeStatusReason.BASE_FAILED: SizeStatus.FAILURE,
    SizeStatusReason.BASE_NO_QUOTA: SizeStatus.FAILURE,
    SizeStatusReason.BASE_SKIPPED: SizeStatus.FAILURE,
    SizeStatusReason.BASE_NOT_RAN_OTHER: SizeStatus.FAILURE,
    SizeStatusReason.BASE_VALUE_UNUSABLE: SizeStatus.FAILURE,
    SizeStatusReason.BASE_COMPONENT_UNKNOWN: SizeStatus.FAILURE,
    SizeStatusReason.BASE_MISSING_TIMED_OUT: SizeStatus.FAILURE,
    SizeStatusReason.BASE_UNFINISHED_TIMED_OUT: SizeStatus.FAILURE,
    SizeStatusReason.OVER_LIMIT: SizeStatus.ACTION_REQUIRED,
    SizeStatusReason.ARTIFACT_PROCESSING: SizeStatus.PENDING,
    SizeStatusReason.ANALYSIS_UNFINISHED: SizeStatus.PENDING,
    SizeStatusReason.BASE_MISSING: SizeStatus.PENDING,
    SizeStatusReason.BASE_UNFINISHED: SizeStatus.PENDING,
    SizeStatusReason.NO_RULES: SizeStatus.SUCCESS,
    SizeStatusReason.SKIPPED: SizeStatus.SUCCESS,
    SizeStatusReason.WITHIN_LIMITS: SizeStatus.SUCCESS,
    SizeStatusReason.FIRST_UPLOAD: SizeStatus.SUCCESS,
    SizeStatusReason.NO_BASE_SHA: SizeStatus.SUCCESS,
    SizeStatusReason.NEW_COMPONENT: SizeStatus.SUCCESS,
    SizeStatusReason.NOTHING_TO_CHECK: SizeStatus.SUCCESS,
}


NOT_RAN_CAUSES: dict[SizeStatusReason, NotRanCause] = {
    SizeStatusReason.BASE_NO_QUOTA: "no_quota",
    SizeStatusReason.BASE_SKIPPED: "skipped",
    SizeStatusReason.BASE_NOT_RAN_OTHER: "other",
}


class BaseLookup(StrEnum):
    NOT_REACHED = "not_reached"
    NOT_NEEDED = "not_needed"
    NO_BASE_SHA = "no_base_sha"
    SELECTED = "selected"
    NO_METRICS = "no_metrics"
    MAY_BE_PROCESSING = "may_be_processing"
    MAY_HAVE_FAILED = "may_have_failed"
    FIRST_UPLOAD = "first_upload"
    MISSING = "missing"


class MatchingRule(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class NeededBaseMetric:
    component_type: str
    state: str
    not_ran_cause: NotRanCause | None
    base_artifact_failed: bool
    updated_offset_seconds: int | None


@dataclass(frozen=True)
class SizeStatusResult:
    status: SizeStatus | None
    reason: SizeStatusReason
    all_reasons: tuple[SizeStatusReason, ...]
    triggered_rules: tuple[TriggeredRule, ...] = ()
    invalid_rules_reason: InvalidRulesReason | None = None
    head_had_saved_results: bool = False
    has_matching_rule: MatchingRule = MatchingRule.NOT_APPLICABLE
    base_lookup: BaseLookup = BaseLookup.NOT_REACHED
    base_artifact_id: int | None = None
    base_upload_offset_seconds: int | None = None
    needed_base_metrics: tuple[NeededBaseMetric, ...] = ()
    other_completed_base: bool | None = None


@dataclass(frozen=True)
class SelectedBase:
    artifact: PreprodArtifact
    metrics: tuple[PreprodArtifactSizeMetrics, ...]


@dataclass(frozen=True)
class SizeStatusInputs:
    artifact: PreprodArtifact
    checks_enabled: bool
    rules: StrictRules
    metrics: tuple[PreprodArtifactSizeMetrics, ...]
    base_lookup: BaseLookup = BaseLookup.NOT_REACHED
    base: SelectedBase | None = None
    other_uploads_completed_components: tuple[frozenset[Component], ...] = ()


def calculate_size_status(artifact: PreprodArtifact, *, now: datetime) -> SizeStatusResult:
    return derive_size_status(load_size_status_inputs(artifact), now=now)


def load_size_status_inputs(artifact: PreprodArtifact) -> SizeStatusInputs:
    current_artifact = PreprodArtifact.objects.select_related(
        "project", "commit_comparison", "build_configuration"
    ).get(id=artifact.id)
    inputs = SizeStatusInputs(
        artifact=current_artifact,
        checks_enabled=get_status_checks_enabled(current_artifact.project),
        rules=read_rules_strictly(current_artifact.project),
        metrics=tuple(
            PreprodArtifactSizeMetrics.objects.filter(preprod_artifact_id=current_artifact.id)
        ),
    )
    if _get_early_reason(inputs) is not None:
        return inputs
    return _load_base(inputs)


def _load_base(inputs: SizeStatusInputs) -> SizeStatusInputs:
    artifact = inputs.artifact
    comparison = artifact.commit_comparison
    needed_components = _get_components_needing_base(_get_checks(inputs))

    if not needed_components:
        return replace(inputs, base_lookup=BaseLookup.NOT_NEEDED)
    if comparison is None or not comparison.base_sha:
        return replace(inputs, base_lookup=BaseLookup.NO_BASE_SHA)

    base_artifacts, metrics_by_artifact = _fetch_base_size_metrics([artifact])
    base_artifact = base_artifacts.get(artifact.id)
    if base_artifact is None:
        return replace(
            inputs, base_lookup=_explain_missing_base(artifact, comparison, comparison.base_sha)
        )

    base = SelectedBase(
        artifact=base_artifact,
        metrics=tuple(metrics_by_artifact.get(base_artifact.id, [])),
    )
    return replace(
        inputs,
        base_lookup=BaseLookup.SELECTED if base.metrics else BaseLookup.NO_METRICS,
        base=base,
        other_uploads_completed_components=(
            _load_other_uploads_completed_components(artifact, base)
            if _get_unusable_components(_match_components(needed_components, base))
            else ()
        ),
    )


def _explain_missing_base(
    artifact: PreprodArtifact, comparison: CommitComparison, base_sha: str
) -> BaseLookup:
    possible_base_states = set(
        PreprodArtifact._base_commit_artifacts(
            artifact.project.organization_id, comparison.head_repo_name, base_sha
        )
        .filter(
            Q(app_id__isnull=True)
            | Q(app_id="")
            | Q(app_id=artifact.app_id, artifact_type__isnull=True),
            project_id=artifact.project_id,
            build_configuration_id=artifact.build_configuration_id,
            preprodartifactsizemetrics__isnull=False,
        )
        .exclude(id=artifact.id)
        .order_by()
        .values_list("state", flat=True)
        .distinct()
    )
    if possible_base_states & {
        PreprodArtifact.ArtifactState.UPLOADING,
        PreprodArtifact.ArtifactState.UPLOADED,
    }:
        return BaseLookup.MAY_BE_PROCESSING
    if possible_base_states:
        return BaseLookup.MAY_HAVE_FAILED
    return BaseLookup.MISSING if _has_earlier_upload(artifact) else BaseLookup.FIRST_UPLOAD


def _has_earlier_upload(artifact: PreprodArtifact) -> bool:
    return PreprodArtifact.objects.filter(
        Q(date_added__lt=artifact.date_added)
        | Q(date_added=artifact.date_added, id__lt=artifact.id),
        project_id=artifact.project_id,
        app_id=artifact.app_id,
        preprodartifactsizemetrics__isnull=False,
    ).exists()


def _load_other_uploads_completed_components(
    artifact: PreprodArtifact, base: SelectedBase
) -> tuple[frozenset[Component], ...]:
    completed_components = PreprodArtifactSizeMetrics.objects.filter(
        preprod_artifact__in=artifact.get_base_artifact_for_commit().exclude(id=base.artifact.id),
        state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
    ).values_list("preprod_artifact_id", "metrics_artifact_type", "identifier")
    components_by_upload: defaultdict[int, set[Component]] = defaultdict(set)
    for upload_id, component_type, identifier in completed_components:
        components_by_upload[upload_id].add((component_type, identifier))
    return tuple(frozenset(components) for components in components_by_upload.values())


def derive_size_status(inputs: SizeStatusInputs, *, now: datetime) -> SizeStatusResult:
    reason = _get_early_reason(inputs)
    if reason is None:
        result = _check_rules(inputs, now=now)
    else:
        result = SizeStatusResult(
            status=REASON_STATUS[reason],
            reason=reason,
            all_reasons=(reason,),
            invalid_rules_reason=(
                inputs.rules.invalid_reason if reason == SizeStatusReason.INVALID_RULES else None
            ),
            has_matching_rule=(
                _get_matching_rule_answer(inputs)
                if reason == SizeStatusReason.NO_QUOTA
                else MatchingRule.NOT_APPLICABLE
            ),
        )
    main_metric = _get_only_main_metric(inputs.metrics)
    return replace(
        result,
        head_had_saved_results=(
            main_metric is not None and main_metric.analysis_file_id is not None
        ),
    )


def _get_early_reason(inputs: SizeStatusInputs) -> SizeStatusReason | None:
    artifact = inputs.artifact
    metrics = inputs.metrics

    if not inputs.checks_enabled:
        return SizeStatusReason.CHECKS_DISABLED
    if not metrics:
        return SizeStatusReason.NOT_SIZE_BUILD

    if inputs.rules.invalid_reason is not None:
        return SizeStatusReason.INVALID_RULES
    if not inputs.rules.rules:
        return SizeStatusReason.NO_RULES

    main_metric = _get_only_main_metric(metrics)
    if _did_not_run_because(main_metric, PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA):
        return SizeStatusReason.NO_QUOTA

    if artifact.state == PreprodArtifact.ArtifactState.FAILED:
        return SizeStatusReason.ARTIFACT_FAILED
    if artifact.state != PreprodArtifact.ArtifactState.PROCESSED:
        return SizeStatusReason.ARTIFACT_PROCESSING

    if main_metric is None:
        return SizeStatusReason.MAIN_METRIC_MISSING

    if _did_not_run_because(main_metric, PreprodArtifactSizeMetrics.ErrorCode.SKIPPED):
        if _is_identity_missing(artifact):
            return SizeStatusReason.SKIPPED_MISSING_IDENTITY
        if main_metric.analysis_file_id is not None:
            return SizeStatusReason.SKIPPED_AFTER_RESULTS
        return SizeStatusReason.SKIPPED

    states = {metric.state for metric in metrics}
    if PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED in states:
        return SizeStatusReason.ANALYSIS_FAILED
    if states != {PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED}:
        return SizeStatusReason.ANALYSIS_UNFINISHED

    if _is_identity_missing(artifact):
        return SizeStatusReason.MISSING_IDENTITY

    return None


def _check_rules(inputs: SizeStatusInputs, *, now: datetime) -> SizeStatusResult:
    checks = _get_checks(inputs)
    age_seconds = (now - inputs.artifact.date_added).total_seconds()
    reasons: set[SizeStatusReason] = set()
    triggered_rules: list[TriggeredRule] = []

    for rule, metric in checks:
        reason = _check_metric(inputs, rule, metric, age_seconds)
        reasons.add(reason)
        if reason == SizeStatusReason.OVER_LIMIT:
            triggered_rules.append(_create_triggered_rule(inputs.artifact, rule, metric))

    all_reasons = _sort_by_severity(reasons or {SizeStatusReason.NOTHING_TO_CHECK})
    result = SizeStatusResult(
        status=REASON_STATUS[all_reasons[0]],
        reason=all_reasons[0],
        all_reasons=all_reasons,
        triggered_rules=tuple(triggered_rules),
        base_lookup=inputs.base_lookup,
    )
    return _add_base_details(result, inputs, checks, inputs.base) if inputs.base else result


def _sort_by_severity(reasons: Set[SizeStatusReason]) -> tuple[SizeStatusReason, ...]:
    return tuple(reason for reason in SizeStatusReason if reason in reasons)


def _get_checks(inputs: SizeStatusInputs) -> list[Check]:
    metrics = sorted(
        inputs.metrics, key=lambda metric: _get_component_sort_key(_get_component(metric))
    )
    return [
        (rule, metric)
        for rule in _get_matching_rules(inputs)
        for metric in _get_candidate_metrics_for_rule(rule, metrics)
    ]


def _check_metric(
    inputs: SizeStatusInputs,
    rule: StatusCheckRule,
    metric: PreprodArtifactSizeMetrics,
    age_seconds: float,
) -> SizeStatusReason:
    value = _get_metric_value(metric, rule.metric)
    if value is None:
        return SizeStatusReason.HEAD_VALUE_MISSING
    if rule.measurement == "absolute":
        return _compare_to_limit(value, rule)

    if inputs.base_lookup == BaseLookup.SELECTED and inputs.base is not None:
        return _check_growth(inputs.base, rule, metric, value, age_seconds)

    match inputs.base_lookup:
        case BaseLookup.NO_BASE_SHA:
            return SizeStatusReason.NO_BASE_SHA
        case BaseLookup.FIRST_UPLOAD:
            return SizeStatusReason.FIRST_UPLOAD
        case BaseLookup.MAY_HAVE_FAILED:
            return SizeStatusReason.BASE_MAY_HAVE_FAILED
        case BaseLookup.MAY_BE_PROCESSING:
            return _get_unfinished_base_reason(age_seconds)
        case BaseLookup.MISSING | BaseLookup.NO_METRICS:
            if age_seconds >= MISSING_BASE_LIMIT_SECONDS:
                return SizeStatusReason.BASE_MISSING_TIMED_OUT
            return SizeStatusReason.BASE_MISSING
        case _:
            raise ValueError(f"Diff check has an unexpected base lookup: {inputs.base_lookup}")


def _check_growth(
    base: SelectedBase,
    rule: StatusCheckRule,
    metric: PreprodArtifactSizeMetrics,
    value: int,
    age_seconds: float,
) -> SizeStatusReason:
    component = _get_component(metric)
    matches = _get_base_metrics_for_component(component, base)
    if not matches:
        return _get_absent_component_reason(component, base, age_seconds)
    if len(matches) > 1:
        return SizeStatusReason.BASE_COMPONENT_UNKNOWN

    base_metric = matches[0]
    unusable_reason = _get_unusable_metric_reason(base, base_metric, age_seconds)
    if unusable_reason is not None:
        return unusable_reason

    base_value = _get_metric_value(base_metric, rule.metric)
    if base_value is None:
        return SizeStatusReason.BASE_VALUE_UNUSABLE
    if rule.measurement == "absolute_diff":
        return _compare_to_limit(value - base_value, rule)
    if base_value == 0:
        return SizeStatusReason.BASE_VALUE_UNUSABLE
    return _compare_to_limit((value - base_value) * 100 / base_value, rule)


def _compare_to_limit(value: float, rule: StatusCheckRule) -> SizeStatusReason:
    return SizeStatusReason.OVER_LIMIT if value > rule.value else SizeStatusReason.WITHIN_LIMITS


def _get_absent_component_reason(
    component: Component, base: SelectedBase, age_seconds: float
) -> SizeStatusReason:
    if _is_absent_component_new(component, base):
        return SizeStatusReason.NEW_COMPONENT
    if base.artifact.state == PreprodArtifact.ArtifactState.FAILED:
        return SizeStatusReason.BASE_FAILED

    reasons = {
        reason
        for base_metric in base.metrics
        if (reason := _get_unusable_metric_reason(base, base_metric, age_seconds)) is not None
    }
    return _sort_by_severity(reasons or {SizeStatusReason.BASE_COMPONENT_UNKNOWN})[0]


def _is_absent_component_new(component: Component, base: SelectedBase) -> bool:
    component_type, _ = component
    return (
        component_type != PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT
        and _get_only_main_metric(base.metrics) is not None
        and len({_get_component(metric) for metric in base.metrics}) == len(base.metrics)
        and all(_is_completed(metric) for metric in base.metrics)
    )


def _is_completed(metric: PreprodArtifactSizeMetrics) -> bool:
    return metric.state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED


def _get_unusable_metric_reason(
    base: SelectedBase, base_metric: PreprodArtifactSizeMetrics, age_seconds: float
) -> SizeStatusReason | None:
    if _is_completed(base_metric):
        return None
    if base_metric.state == PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN:
        return _get_not_ran_reason(base_metric)
    if (
        base_metric.state == PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED
        or base.artifact.state == PreprodArtifact.ArtifactState.FAILED
    ):
        return SizeStatusReason.BASE_FAILED
    return _get_unfinished_base_reason(age_seconds)


def _get_not_ran_reason(base_metric: PreprodArtifactSizeMetrics) -> SizeStatusReason:
    if base_metric.error_code == PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA:
        return SizeStatusReason.BASE_NO_QUOTA
    if base_metric.error_code == PreprodArtifactSizeMetrics.ErrorCode.SKIPPED:
        return SizeStatusReason.BASE_SKIPPED
    return SizeStatusReason.BASE_NOT_RAN_OTHER


def _get_unfinished_base_reason(age_seconds: float) -> SizeStatusReason:
    if age_seconds >= UNFINISHED_BASE_LIMIT_SECONDS:
        return SizeStatusReason.BASE_UNFINISHED_TIMED_OUT
    return SizeStatusReason.BASE_UNFINISHED


def _create_triggered_rule(
    artifact: PreprodArtifact, rule: StatusCheckRule, metric: PreprodArtifactSizeMetrics
) -> TriggeredRule:
    return TriggeredRule(
        rule=rule,
        artifact_id=artifact.id,
        app_id=artifact.app_id,
        platform=artifact.get_platform_label(),
        metrics_artifact_type=metric.metrics_artifact_type,
        identifier=metric.identifier,
        build_configuration_name=(
            artifact.build_configuration.name if artifact.build_configuration else None
        ),
    )


def _add_base_details(
    result: SizeStatusResult,
    inputs: SizeStatusInputs,
    checks: Sequence[Check],
    base: SelectedBase,
) -> SizeStatusResult:
    head_date = inputs.artifact.date_added
    matched_components = _match_components(_get_components_needing_base(checks), base)
    unusable_components = _get_unusable_components(matched_components)
    return replace(
        result,
        base_artifact_id=base.artifact.id,
        base_upload_offset_seconds=_get_offset_seconds(head_date, base.artifact.date_added),
        needed_base_metrics=tuple(
            _describe_needed_metric(component, matches, base, head_date)
            for component, matches in matched_components
        ),
        other_completed_base=(
            any(
                unusable_components <= completed_components
                for completed_components in inputs.other_uploads_completed_components
            )
            if unusable_components
            else None
        ),
    )


def _get_components_needing_base(checks: Sequence[Check]) -> list[Component]:
    components = {
        _get_component(metric)
        for rule, metric in checks
        if rule.measurement != "absolute" and _get_metric_value(metric, rule.metric) is not None
    }
    return sorted(components, key=_get_component_sort_key)


def _get_component(metric: PreprodArtifactSizeMetrics) -> Component:
    return metric.metrics_artifact_type, metric.identifier


def _get_component_sort_key(component: Component) -> tuple[int, bool, str]:
    component_type, identifier = component
    return (
        -1 if component_type is None else component_type,
        identifier is not None,
        identifier or "",
    )


def _get_base_metrics_for_component(
    component: Component, base: SelectedBase
) -> list[PreprodArtifactSizeMetrics]:
    matches = [metric for metric in base.metrics if _get_component(metric) == component]
    component_type, _ = component
    if matches and component_type == PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT:
        return _get_main_metrics(base.metrics)
    return matches


def _match_components(
    components: Sequence[Component], base: SelectedBase
) -> list[ComponentMatches]:
    matched = [
        (component, _get_base_metrics_for_component(component, base)) for component in components
    ]
    return [
        (component, matches)
        for component, matches in matched
        if matches or not _is_absent_component_new(component, base)
    ]


def _get_unusable_components(matched_components: Sequence[ComponentMatches]) -> set[Component]:
    return {
        component
        for component, matches in matched_components
        if len(matches) != 1 or not _is_completed(matches[0])
    }


def _describe_needed_metric(
    component: Component,
    matches: Sequence[PreprodArtifactSizeMetrics],
    base: SelectedBase,
    head_date: datetime,
) -> NeededBaseMetric:
    component_type = _get_component_type_label(component)
    base_artifact_failed = base.artifact.state == PreprodArtifact.ArtifactState.FAILED
    if len(matches) != 1:
        return NeededBaseMetric(
            component_type=component_type,
            state="duplicate" if matches else "missing",
            not_ran_cause=None,
            base_artifact_failed=base_artifact_failed,
            updated_offset_seconds=None,
        )

    base_metric = matches[0]
    state = PreprodArtifactSizeMetrics.SizeAnalysisState(base_metric.state)
    return NeededBaseMetric(
        component_type=component_type,
        state=state.name.lower(),
        not_ran_cause=(
            NOT_RAN_CAUSES[_get_not_ran_reason(base_metric)]
            if state == PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN
            else None
        ),
        base_artifact_failed=base_artifact_failed,
        updated_offset_seconds=_get_offset_seconds(head_date, base_metric.date_updated),
    )


def _get_component_type_label(component: Component) -> str:
    component_type, _ = component
    if component_type is None:
        return "unknown"
    labels = dict(PreprodArtifactSizeMetrics.MetricsArtifactType.as_choices())
    return labels.get(component_type, "unknown")


def _get_offset_seconds(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds())


def _get_only_main_metric(
    metrics: Sequence[PreprodArtifactSizeMetrics],
) -> PreprodArtifactSizeMetrics | None:
    main_metrics = _get_main_metrics(metrics)
    return main_metrics[0] if len(main_metrics) == 1 else None


def _get_main_metrics(
    metrics: Sequence[PreprodArtifactSizeMetrics],
) -> list[PreprodArtifactSizeMetrics]:
    return [
        metric
        for metric in metrics
        if metric.metrics_artifact_type
        == PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT
    ]


def _did_not_run_because(
    metric: PreprodArtifactSizeMetrics | None,
    error_code: PreprodArtifactSizeMetrics.ErrorCode,
) -> bool:
    return (
        metric is not None
        and metric.state == PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN
        and metric.error_code == error_code
    )


def _is_identity_missing(artifact: PreprodArtifact) -> bool:
    return not artifact.app_id or artifact.artifact_type is None


def _get_matching_rule_answer(inputs: SizeStatusInputs) -> MatchingRule:
    if _is_identity_missing(inputs.artifact):
        return MatchingRule.UNKNOWN
    return MatchingRule.YES if _get_matching_rules(inputs) else MatchingRule.NO


def _get_matching_rules(inputs: SizeStatusInputs) -> list[StatusCheckRule]:
    context = _get_artifact_filter_context(inputs.artifact)
    return [rule for rule in inputs.rules.rules if _rule_matches_artifact(rule, context)]
