from enum import Enum

from rest_framework.response import Response

from sentry.lang.native.processing import MINIDUMP_ATTACHMENT_TYPE
from sentry.lang.native.symbolicator import (
    Symbolicator,
    SymbolicatorFunction,
    SymbolicatorTaskKind,
)
from sentry.models.eventattachment import V2_PREFIX, EventAttachment
from sentry.models.project import Project
from sentry.services import eventstore


class GetBlobPathError(Enum):
    EVENT_NOT_FOUND = "not_found"
    NO_MINIDUMP_ATTACHMENT = "no_minidump"
    NO_MINIDUMP_ACCESSIBLE = "no_minidump_accessible"

    def to_response(self) -> Response:
        if self == GetBlobPathError.EVENT_NOT_FOUND:
            return Response({"detail": "Event not found"}, status=404)
        elif self == GetBlobPathError.NO_MINIDUMP_ACCESSIBLE:
            return Response(
                {"detail": "Minidump is not stored in a location Symbolicator can read"}, status=400
            )
        elif self == GetBlobPathError.NO_MINIDUMP_ATTACHMENT:
            return Response({"detail": "Event has no minidump attachment"}, status=404)
        return Response({"detail": "Unknown blob path error"}, status=400)


def _get_blob_path(project_id, event_id) -> str | GetBlobPathError:
    event = eventstore.backend.get_event_by_id(project_id, event_id)
    if event is None:
        return GetBlobPathError.EVENT_NOT_FOUND

    attachment = EventAttachment.objects.filter(
        project_id=project_id,
        event_id=event.event_id,
        type=MINIDUMP_ATTACHMENT_TYPE,
    ).get_or_none()

    if attachment is None:
        return GetBlobPathError.NO_MINIDUMP_ATTACHMENT

    # `uses_objectstore()` implies a non-null `blob_path`, but doesn't narrow it.
    blob_path = attachment.blob_path
    if not attachment.uses_objectstore() or blob_path is None:
        return GetBlobPathError.NO_MINIDUMP_ACCESSIBLE
    return blob_path


def get_minidump_metadata(project: Project, event_id: str) -> Response:
    """
    Retrieve the metadata (system info) of an event's minidump.
    """
    blob_path = _get_blob_path(project.id, event_id)

    if isinstance(blob_path, GetBlobPathError):
        return blob_path.to_response()

    symbolicator = Symbolicator(
        task_kind=SymbolicatorTaskKind(function=SymbolicatorFunction.tool),
        on_request=lambda: None,
        project=project,
        event_id=event_id,
        require_pool=True,
    )

    response = symbolicator.get_minidump_metadata(blob_path.removeprefix(V2_PREFIX))

    if response is None or response.get("status") == "failed":
        return Response({"detail": "Symbolicator failed to read the minidump"}, status=502)

    return Response(response)
