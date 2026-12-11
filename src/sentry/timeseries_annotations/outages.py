"""Region-wide Sentry outages.

A Sentry outage is one annotation the Sentry system writes for the whole region. Every
org in the region reads the same row, served under its own org id with internal tags
hidden. All the outage-specific rules live here so there is one place to read them:

- who may write one (the one outage service account),
- how it is read region-wide (by that account, not by type alone),
- how it is rendered to a reader (own org id, tags stripped).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rest_framework.request import Request
from sentry_sdk import traces

from sentry import options
from sentry.auth.principal import resolve_actor
from sentry.timeseries_annotations.models import AnnotationType, TimeseriesAnnotation
from sentry.timeseries_annotations.service import window_overlap
from sentry.viewer_context import ActorType

EXPOSE_FEATURE = "organizations:timeseries-annotations-expose-outages"
_OUTAGE_ACCOUNT_OPTION = "timeseries-annotations.outage-service-account-id"
# A region sees ~14 outages a year, so the newest 50 in any window is well above anything
# real and bounds the response regardless.
_MAX_REGION_OUTAGES = 50


def outage_account_id() -> int:
    """The service account allowed to write outages, or 0 when outages are disabled."""
    return options.get(_OUTAGE_ACCOUNT_OPTION)


def is_outage_writer(request: Request) -> bool:
    """Whether the request is the one service account allowed to write outages."""
    account_id = outage_account_id()
    if not account_id:
        return False
    actor = resolve_actor(request.user, request.auth)
    return (
        actor is not None
        and actor.type == ActorType.SERVICE_ACCOUNT
        and actor.actor_id == account_id
    )


def resolve_pinned(annotation_type: int, requested: bool) -> bool:
    """Outages are always pinned, regardless of the caller's payload."""
    return annotation_type == AnnotationType.SENTRY_OUTAGE or requested


def wants_outages(types: list[int] | None) -> bool:
    """Whether a read for ``types`` should include region outages (all types, or outages)."""
    return types is None or AnnotationType.SENTRY_OUTAGE in types


def region_outages(start: datetime, end: datetime) -> list[TimeseriesAnnotation]:
    """Region outages overlapping ``[start, end]``.

    A region outage is defined by its creator, the one outage account, not by its type
    alone: an outage-typed row written by any other path is never fanned out to the region.
    With no outage account configured, there are no region outages.
    """
    account_id = outage_account_id()
    if not account_id:
        return []
    queryset = (
        TimeseriesAnnotation.objects.filter(
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            created_by_service_account_id=account_id,
        )
        .filter(window_overlap(start, end))
        .order_by("-start_timestamp", "-id")
    )
    with traces.start_span(
        name="timeseries_annotations.region_outages",
        attributes={"sentry.op": "timeseries_annotations.region_outages"},
    ) as span:
        outages = list(queryset[:_MAX_REGION_OUTAGES])
        if span is not None:
            span.set_attribute("region_outage_count", len(outages))
    return outages


def render_for_reader(item: dict[str, Any], reader_organization_id: int) -> None:
    """Rewrite one serialized outage row in place for the reader: own org id, no tags.

    The owning (Sentry system) org is never exposed, and the tags carry an internal
    incident id. The serializer already strips the tags; this also swaps the org id.
    """
    item["organizationId"] = str(reader_organization_id)
