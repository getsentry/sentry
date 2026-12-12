from __future__ import annotations

import logging

from django.utils import timezone

from sentry import features
from sentry.auth.principal import RequestPrincipal, acting_user, acting_user_id
from sentry.ingest.inbound_filters import FilterStatKeys
from sentry.models.custominboundfilter import DataType
from sentry.models.project import Project
from sentry.timeseries_annotations.models import (
    TITLE_MAX_LENGTH,
    AnnotationScope,
    AnnotationType,
)
from sentry.timeseries_annotations.service import (
    TimeseriesAnnotationData,
    create_timeseries_annotation,
)
from sentry.utils import metrics
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

# Names this producer in skip telemetry so each producer's skips are their own series.
_PRODUCER = "inbound_filter"

# Built-in inbound filters drop events from a single telemetry dataset. Most act on the
# error pipeline; the health-check filter drops transactions (spans). The scope tells the
# chart which dataset's volume stepped when the filter changed.
_BUILTIN_FILTER_SCOPE: dict[str, AnnotationScope] = {
    FilterStatKeys.LOCALHOST: AnnotationScope.ERRORS,
    FilterStatKeys.BROWSER_EXTENSION: AnnotationScope.ERRORS,
    FilterStatKeys.LEGACY_BROWSER: AnnotationScope.ERRORS,
    FilterStatKeys.WEB_CRAWLER: AnnotationScope.ERRORS,
    FilterStatKeys.HEALTH_CHECK: AnnotationScope.SPANS,
}

# Custom inbound filters carry their own dataset, so map it straight onto the scope.
_CUSTOM_DATA_TYPE_SCOPE: dict[DataType, AnnotationScope] = {
    DataType.ALL: AnnotationScope.GLOBAL,
    DataType.ERROR: AnnotationScope.ERRORS,
    DataType.LOG: AnnotationScope.LOGS,
    DataType.METRIC: AnnotationScope.TRACEMETRICS,
    DataType.SPAN: AnnotationScope.SPANS,
}

# The dataset a filter acts on, in words, for the annotation description.
_SCOPE_DATASET_LABEL: dict[AnnotationScope, str] = {
    AnnotationScope.GLOBAL: "all datasets",
    AnnotationScope.ERRORS: "errors",
    AnnotationScope.LOGS: "logs",
    AnnotationScope.TRACEMETRICS: "metrics",
    AnnotationScope.SPANS: "spans",
    AnnotationScope.OCCURRENCES: "occurrences",
}


def _actor(principal: RequestPrincipal) -> ActorId | None:
    user_id = acting_user_id(principal)
    return ActorId(ActorType.USER, user_id) if user_id is not None else None


def _create_filter_change_annotation(
    project: Project,
    scope: AnnotationScope,
    title: str,
    description: str,
    tags: dict[str, str],
    principal: RequestPrincipal,
) -> None:
    organization = project.organization
    actor = acting_user(principal)
    if not features.has(
        "organizations:timeseries-annotations-usecase-filter-change", organization, actor=actor
    ):
        metrics.incr(
            "timeseries_annotations.producer_skipped_flag_off", tags={"producer": _PRODUCER}
        )
        logger.info(
            "timeseries_annotations.producer_skipped_flag_off",
            extra={
                "producer": _PRODUCER,
                "organization_id": organization.id,
                "project_id": project.id,
            },
        )
        return
    # Best-effort context: a producer failure must never break the filter write.
    try:
        create_timeseries_annotation(
            TimeseriesAnnotationData(
                organization_id=project.organization_id,
                project_id=project.id,
                annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
                scope=scope,
                title=title[:TITLE_MAX_LENGTH],
                description=description,
                start_timestamp=timezone.now(),
                pinned=True,
                tags=tags,
                created_by=_actor(principal),
            )
        )
    except Exception:
        logger.exception("timeseries_annotations.inbound_filter_producer_failed")


def record_builtin_filter_change_as_annotation(
    project: Project, filter_id: str, principal: RequestPrincipal
) -> None:
    """Annotate a change to a built-in inbound filter. Call only when state changed."""
    scope = _BUILTIN_FILTER_SCOPE.get(filter_id, AnnotationScope.GLOBAL)
    dataset = _SCOPE_DATASET_LABEL[scope]
    _create_filter_change_annotation(
        project,
        scope,
        title=f"{filter_id} updated",
        description=f"Built-in filter '{filter_id}' for {dataset} updated",
        tags={"filter": filter_id},
        principal=principal,
    )


def record_custom_filter_change_as_annotation(
    project: Project,
    filter_id: int,
    data_type: DataType,
    action: str,
    name: str | None,
    condition_count: int,
    principal: RequestPrincipal,
) -> None:
    """Annotate a create/update/delete of a custom inbound filter."""
    scope = _CUSTOM_DATA_TYPE_SCOPE.get(data_type, AnnotationScope.GLOBAL)
    dataset = _SCOPE_DATASET_LABEL[scope]
    filter_name = name or "Custom inbound filter"
    conditions = "condition" if condition_count == 1 else "conditions"
    _create_filter_change_annotation(
        project,
        scope,
        title=f"{filter_name} {action}",
        description=(
            f"Custom filter '{filter_name}' for {dataset} "
            f"with {condition_count} {conditions} {action}"
        ),
        tags={"filter_id": str(filter_id), "data_type": data_type.value},
        principal=principal,
    )
