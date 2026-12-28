"""Health markers: saved session queries that flag sessions.

The platform defaults are defined here in code and returned before an organization's own
markers. They have string ids (`crashed`, `anr`, ...) and can't be changed or deleted. Saved
markers are `HealthMarker` rows, identified by their numeric id as a string.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NotRequired, TypedDict

from sentry.api.serializers import Serializer, register
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.users.services.user.service import user_service


@dataclass(frozen=True)
class DefaultHealthMarker:
    id: str
    name: str
    query: str
    kind: HealthMarkerKind = HealthMarkerKind.SESSION


DEFAULT_HEALTH_MARKERS: tuple[DefaultHealthMarker, ...] = (
    DefaultHealthMarker(id="crashed", name="Crashed", query="session.status:crashed"),
    DefaultHealthMarker(id="anr", name="ANR", query="session.status:abnormal"),
    DefaultHealthMarker(id="errored", name="Errored", query="session.status:errored"),
    DefaultHealthMarker(id="unhandled", name="Unhandled", query="session.status:unhandled"),
)
DEFAULT_HEALTH_MARKER_IDS = frozenset(marker.id for marker in DEFAULT_HEALTH_MARKERS)


class HealthMarkerCreator(TypedDict):
    id: str
    name: str


class HealthMarkerResponse(TypedDict):
    id: str
    name: str
    query: str
    kind: str
    projectId: int | None
    isDefault: bool
    createdBy: HealthMarkerCreator | None
    dateCreated: datetime | None
    # Where it comes from: `default`, `saved`, or `classifier` (an enabled classifier).
    source: NotRequired[str]
    # Classifier markers only: what decides its verdicts, `seer` or `local-rules`.
    model: NotRequired[str]


def serialize_classifier_markers(project_ids: Sequence[int]) -> list[HealthMarkerResponse]:
    """A read-only marker per enabled classifier of these projects: a classifier's verdicts are
    rows of the sessions they are about, so it marks sessions like any session marker."""
    from sentry import options
    from sentry.sessions_v2.marker_evaluation import classifier_markers
    from sentry.telemetry_classifiers.sessions import MODEL_LOCAL_RULES, MODEL_SEER

    model = (
        MODEL_LOCAL_RULES
        if options.get("telemetry-classifiers.fake-inference.enabled")
        else MODEL_SEER
    )
    return [
        {
            "id": marker.id,
            "name": marker.name,
            "query": marker.query,
            "kind": marker.kind,
            "projectId": marker.project_id,
            "isDefault": True,
            "createdBy": None,
            "dateCreated": None,
            "source": "classifier",
            "model": model,
        }
        for marker in classifier_markers(project_ids)
    ]


def serialize_default_marker(marker: DefaultHealthMarker) -> HealthMarkerResponse:
    return {
        "id": marker.id,
        "name": marker.name,
        "query": marker.query,
        "kind": marker.kind.value,
        "projectId": None,
        "isDefault": True,
        "createdBy": None,
        "dateCreated": None,
    }


@register(HealthMarker)
class HealthMarkerSerializer(Serializer[HealthMarkerResponse]):
    def get_attrs(
        self, item_list: Sequence[HealthMarker], user: Any, **kwargs: Any
    ) -> dict[HealthMarker, dict[str, Any]]:
        user_ids = {item.created_by_id for item in item_list if item.created_by_id is not None}
        users = {u.id: u for u in user_service.get_many_by_id(ids=list(user_ids))}
        return {
            item: {
                "created_by": (
                    users.get(item.created_by_id) if item.created_by_id is not None else None
                )
            }
            for item in item_list
        }

    def serialize(
        self, obj: HealthMarker, attrs: Mapping[str, Any], user: Any, **kwargs: Any
    ) -> HealthMarkerResponse:
        creator = attrs.get("created_by")
        return {
            "id": str(obj.id),
            "name": obj.name,
            "query": obj.query,
            "kind": obj.kind,
            "projectId": obj.project_id,
            "isDefault": False,
            "createdBy": (
                {"id": str(creator.id), "name": creator.get_display_name()} if creator else None
            ),
            "dateCreated": obj.date_added,
        }
