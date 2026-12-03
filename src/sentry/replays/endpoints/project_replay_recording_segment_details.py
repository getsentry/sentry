from io import BytesIO
from typing import Annotated, TypedDict

from django.http import StreamingHttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectPermission
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.parameters import GlobalParams, ReplayParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.project import Project
from sentry.replays.endpoints.project_replay_endpoint import ProjectReplayEndpoint
from sentry.replays.lib.storage import RecordingSegmentStorageMeta, make_recording_filename
from sentry.replays.usecases.reader import download_segment, fetch_segment_metadata


class _SegmentMetadataResponse(TypedDict):
    replayId: Annotated[str, ApiDescription("ID of the replay the segment belongs to")]
    segmentId: Annotated[int, ApiDescription("ID of the segment within the replay")]
    projectId: Annotated[str, ApiDescription("ID of the project the replay belongs to")]
    dateAdded: Annotated[
        str | None, ApiDescription("When the segment was stored (ISO 8601), or null if unknown")
    ]


class _SegmentDetailsResponse(TypedDict):
    data: Annotated[_SegmentMetadataResponse, ApiDescription("Metadata of the recording segment")]


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class ProjectReplayRecordingSegmentDetailsEndpoint(ProjectReplayEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(ProjectPermission),)

    @extend_schema(
        operation_id="getProjectReplayRecordingSegment",
        summary="Retrieve a Recording Segment",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ReplayParams.REPLAY_ID,
            ReplayParams.SEGMENT_ID,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "GetReplayRecordingSegment", _SegmentDetailsResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReplayExamples.GET_REPLAY_SEGMENT,
    )
    def get(
        self, request: Request, project: Project, replay_id: str, segment_id: str
    ) -> Response[_SegmentDetailsResponse] | Response[DetailResponse] | StreamingHttpResponse:
        """Return a replay recording segment."""
        self.check_replay_access(request, project)

        with handle_query_errors():
            segment = fetch_segment_metadata(project.id, replay_id, int(segment_id))
        if not segment:
            return self.respond({"detail": "Replay recording segment not found."}, status=404)

        if request.GET.get("download") is not None:
            return self.download(segment)
        else:
            body: _SegmentDetailsResponse = {
                "data": {
                    "replayId": segment.replay_id,
                    "segmentId": segment.segment_id,
                    "projectId": str(segment.project_id),
                    "dateAdded": (
                        segment.date_added.replace(microsecond=0).isoformat()
                        if segment.date_added
                        else None
                    ),
                }
            }
            return self.respond(body)

    def download(self, segment: RecordingSegmentStorageMeta) -> StreamingHttpResponse:
        with traces.start_span(
            name="ProjectReplayRecordingSegmentDetailsEndpoint.download_segment",
            attributes={"sentry.op": "download_segment"},
        ) as child_span:
            segment_bytes = download_segment(segment, span=child_span)
            segment_reader = BytesIO(segment_bytes)

            response = StreamingHttpResponse(
                iter(lambda: segment_reader.read(4096), b""),
                content_type="application/json",
            )
            response["Content-Length"] = len(segment_bytes)
            response["Content-Disposition"] = (
                f'attachment; filename="{make_recording_filename(segment)}"'
            )
            return response
