import functools
from typing import Any, cast

from django.http import StreamingHttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectPermission
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_TOO_MANY_REQUESTS,
)
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, ReplayParams, VisibilityParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.project import Project
from sentry.replays.endpoints.project_replay_endpoint import ProjectReplayEndpoint
from sentry.replays.lib.storage import storage
from sentry.replays.usecases.reader import download_segments, fetch_segments_metadata


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class ProjectReplayRecordingSegmentIndexEndpoint(ProjectReplayEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(ProjectPermission),)

    def __init__(self, **options: object) -> None:
        storage.initialize_client()
        super().__init__(**options)

    @extend_schema(
        operation_id="listProjectReplayRecordingSegments",
        summary="List Recording Segments",
        parameters=[
            CursorQueryParam,
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ReplayParams.REPLAY_ID,
            VisibilityParams.PER_PAGE,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListReplayRecordingSegments", list[list[dict[str, Any]]]
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            429: RESPONSE_TOO_MANY_REQUESTS,
        },
        examples=ReplayExamples.GET_REPLAY_SEGMENTS,
    )
    def get(
        self, request: Request, project: Project, replay_id: str
    ) -> Response[list[list[dict[str, Any]]]]:
        """Return a collection of replay recording segments."""
        self.check_replay_access(request, project)

        with handle_query_errors():
            return self.paginate(
                request=request,
                response_cls=cast("type[Response[Any]]", StreamingHttpResponse),
                response_kwargs={"content_type": "application/json"},
                paginator_cls=GenericOffsetPaginator,
                data_fn=functools.partial(fetch_segments_metadata, project.id, replay_id),
                on_results=download_segments,
            )
