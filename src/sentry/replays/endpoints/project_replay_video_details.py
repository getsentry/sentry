from __future__ import annotations

import logging
from io import BytesIO

from django.http import HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.parameters import GlobalParams, ReplayParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.project import Project
from sentry.replays.endpoints.project_replay_endpoint import ProjectReplayEndpoint
from sentry.replays.lib.http import (
    MalformedRangeHeader,
    UnsatisfiableRange,
    content_length,
    content_range,
    parse_range_header,
)
from sentry.replays.lib.storage import make_video_filename
from sentry.replays.usecases.reader import (
    download_video,
    fetch_segment_metadata,
    has_bounded_segment_reads,
)

logger = logging.getLogger()


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class ProjectReplayVideoDetailsEndpoint(ProjectReplayEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    @extend_schema(
        operation_id="Fetch Replay Video",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ReplayParams.REPLAY_ID,
            ReplayParams.SEGMENT_ID,
        ],
        responses={
            200: inline_sentry_response_serializer("GetReplayVideo", bytes),
            206: inline_sentry_response_serializer("GetReplayVideoRange", bytes),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReplayExamples.GET_REPLAY_VIDEO,
    )
    def get(
        self, request: Request, project: Project, replay_id: str, segment_id: str
    ) -> Response[DetailResponse] | HttpResponseBase:
        """Return a replay video."""
        self.check_replay_access(request, project)

        with handle_query_errors():
            segment = fetch_segment_metadata(project.id, replay_id, int(segment_id))
        if not segment:
            return self.respond({"detail": "Replay recording segment not found."}, status=404)

        video = download_video(segment, bounded=has_bounded_segment_reads(project.organization))
        if video is None:
            return self.respond({"detail": "Replay recording segment not found."}, status=404)

        if range_header := request.headers.get("Range"):
            video_response = handle_range_response(range_header, video, replay_id, segment_id)
        else:
            video_io = BytesIO(video)
            iterator = iter(lambda: video_io.read(4096), b"")
            video_response = StreamingHttpResponse(
                iterator, content_type="application/octet-stream"
            )
            video_response["Content-Length"] = len(video)

        video_response["Accept-Ranges"] = "bytes"
        video_response["Content-Disposition"] = (
            f'attachment; filename="{make_video_filename(segment)}"'
        )
        return video_response


def handle_range_response(
    range_header: str, video: bytes, replay_id: str, segment_id: str
) -> HttpResponseBase:
    try:
        ranges = parse_range_header(range_header)
        offsets = [range.make_range(len(video) - 1) for range in ranges]

        # For now we're going to raise an exception if more than one range is specified. This
        # stackoverflow post shows how to use a multi-part response to enable multiple byte
        # range responses.
        #
        # https://stackoverflow.com/questions/18315787/http-1-1-response-to-multiple-range
        if len(ranges) > 1:
            raise MalformedRangeHeader("Too many ranges specified.")
    except (MalformedRangeHeader, UnsatisfiableRange):
        logger.warning(
            "Replay malformed range request.",
            extra={
                "replay_id": replay_id,
                "segment_id": segment_id,
                "range_header": range_header,
                "video_size": len(video),
            },
        )

        # Malformed ranges receive an empty 416 status response which includes a
        # header to demonstrate the correct range format.
        response = HttpResponse(b"", content_type="application/octet-stream", status=416)
        response["Content-Range"] = f"bytes */{len(video)}"
        return response

    # Hard-coded single byte-range handling. These assertions should be impossible to fail
    # due to the validation above.
    assert len(ranges) == 1
    assert len(offsets) == 1

    video_range = BytesIO(ranges[0].read_range(BytesIO(video)))
    response_iterator = iter(lambda: video_range.read(4096), b"")

    range_response = StreamingHttpResponse(
        response_iterator,
        content_type="application/octet-stream",
        status=206,
    )
    range_response["Content-Length"] = content_length(offsets)
    range_response["Content-Range"] = content_range(offsets[0], resource_size=len(video))
    return range_response
