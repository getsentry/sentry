import posixpath
from collections.abc import Iterator
from typing import Any, cast

import sentry_sdk
from django.http import HttpResponseRedirect, StreamingHttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.api.serializers import serialize
from sentry.api.serializers.models.eventattachment import EventAttachmentSerializerResponse
from sentry.api.utils import to_valid_int_id
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.examples.event_attachment_examples import EventAttachmentExamples
from sentry.apidocs.parameters import EventParams, GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.auth.superuser import superuser_has_permission
from sentry.auth.system import is_system_auth
from sentry.issues.action_log import (
    action_context_scope,
)
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.models.activity import Activity
from sentry.models.eventattachment import EventAttachment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.objectstore import parse_accept_encoding
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.service_accounts.auth import is_service_account_auth
from sentry.services import eventstore
from sentry.types.activity import ActivityType

ATTACHMENT_ID_PARAM = OpenApiParameter(
    name="attachment_id",
    location="path",
    required=True,
    type=str,
    description="The numeric ID of the attachment, as returned from the attachments list endpoint.",
)

DOWNLOAD_PARAM = OpenApiParameter(
    name="download",
    location="query",
    required=False,
    type=str,
    description=(
        "If this parameter is present, the response will be a binary file download "
        "instead of JSON metadata. The value does not matter — any value (including "
        "empty) triggers the download. Depending on where the attachment is stored, "
        "the response may be a redirect to the storage service, so clients must follow "
        "redirects."
    ),
)


class EventAttachmentDetailsPermission(ProjectPermission):
    scope_map = {
        "GET": ["project:read", "project:write", "project:admin", "attachment:read"],
        "DELETE": ["project:admin", "attachment:write"],
    }

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        project: Project | Organization | RpcOrganization | RpcUserOrganizationContext,
    ) -> bool:
        project = cast(Project, project)
        result = super().has_object_permission(request, view, project)

        if not result:
            return result

        # The attachments role gates reading attachments. Deleting is gated by scope alone.
        if request.method not in SAFE_METHODS:
            return True

        if is_system_auth(request.auth) or superuser_has_permission(request):
            return True

        if not request.user.is_authenticated:
            return False

        organization = project.organization
        role = request.access.role
        if role is None:
            # A caller with no role can read attachments only where any member can.
            return organization.can_role_read_attachments(None) and (
                is_service_account_auth(request.auth) or request.access.has_scope("attachment:read")
            )

        # Members hold attachment:read only when their role meets the attachments role, see
        # Organization.get_scopes. The role check covers roles that don't grant the scope yet.
        return request.access.has_scope(
            "attachment:read"
        ) or organization.can_role_read_attachments(role)


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class EventAttachmentDetailsEndpoint(ProjectEndpoint):
    owner = ApiOwner.FOUNDATIONAL_STORAGE
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (EventAttachmentDetailsPermission,)

    def convert_args(
        self, request: Request, attachment_id: str, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        args, kwargs = super().convert_args(request, *args, **kwargs)
        kwargs["attachment_id"] = to_valid_int_id("attachment_id", attachment_id, raise_404=True)
        return args, kwargs

    def download(
        self, attachment: EventAttachment, request: Request
    ) -> HttpResponseRedirect | StreamingHttpResponse:
        if attachment.uses_objectstore():
            return HttpResponseRedirect(attachment.get_objectstore_presigned_url(request))

        name = posixpath.basename(" ".join(attachment.name.split()))
        accept_encoding = parse_accept_encoding(request.headers.get("Accept-Encoding", ""))
        blob_stream = attachment.get_blob_stream(accept_encoding)

        def stream_attachment() -> Iterator[bytes]:
            with blob_stream.payload as payload:
                while chunk := payload.read(4096):
                    yield chunk

        response = StreamingHttpResponse(stream_attachment(), content_type=attachment.content_type)
        if blob_stream.encoding:
            response["Content-Encoding"] = blob_stream.encoding
        elif attachment.size is not None:
            response["Content-Length"] = attachment.size
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response

    @extend_schema(
        operation_id="getProjectEventAttachment",
        summary="Retrieve an Event Attachment",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            EventParams.EVENT_ID,
            ATTACHMENT_ID_PARAM,
            DOWNLOAD_PARAM,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "EventAttachmentDetailsResponse", EventAttachmentSerializerResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventAttachmentExamples.EVENT_ATTACHMENT_DETAILS,
    )
    def get(
        self, request: Request, project: Project, event_id: str, attachment_id: int
    ) -> (
        Response[EventAttachmentSerializerResponse]
        | Response[None]
        | Response[DetailResponse]
        | HttpResponseRedirect
        | StreamingHttpResponse
    ):
        """
        Retrieve metadata for a single attachment on an event, or download its
        contents by passing the `download` query parameter.

        Requires the `event-attachments` organization feature.
        """
        if not features.has(
            "organizations:event-attachments", project.organization, actor=request.user
        ):
            return self.respond(status=404)

        event = eventstore.backend.get_event_by_id(project.id, event_id)
        if event is None:
            return self.respond({"detail": "Event not found"}, status=404)

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        try:
            attachment = EventAttachment.objects.filter(
                project_id=project.id, event_id=event.event_id, id=attachment_id
            ).get()
        except EventAttachment.DoesNotExist:
            return self.respond({"detail": "Attachment not found"}, status=404)

        if request.GET.get("download") is not None:
            return self.download(attachment, request)

        return self.respond(serialize(attachment, request.user))

    def delete(
        self, request: Request, project: Project, event_id: str, attachment_id: int
    ) -> Response:
        """
        Delete an Event Attachment by ID
        ````````````````````````````````

        Delete an attachment on the given event.

        :pparam string event_id: the identifier of the event.
        :pparam string attachment_id: the identifier of the attachment.
        :auth: required
        """
        if not features.has(
            "organizations:event-attachments", project.organization, actor=request.user
        ):
            return self.respond(status=404)

        try:
            attachment = EventAttachment.objects.filter(
                project_id=project.id, event_id=event_id, id=attachment_id
            ).get()
        except EventAttachment.DoesNotExist:
            return self.respond({"detail": "Attachment not found"}, status=404)

        # an activity with no group cannot be associated with an issue or displayed in an issue details page
        if attachment.group_id is not None:
            with action_context_scope(
                source=resolve_action_source(request), actor=resolve_action_actor(request)
            ):
                Activity.objects.create(
                    group_id=attachment.group_id,
                    project=project,
                    type=ActivityType.DELETED_ATTACHMENT.value,
                    user_id=acting_user_id(request.user),
                    data={},
                )
        attachment.delete()
        return self.respond(status=204)
