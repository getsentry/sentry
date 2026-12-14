from datetime import datetime, timedelta
from typing import TypedDict

from django.db import router, transaction
from django.db.models import QuerySet
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.serializers import serialize
from sentry.apidocs import constants
from sentry.apidocs.examples.inbox_examples import InboxExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import require_user
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.inbox.endpoints.base import PAGINATION_PARAMETERS, OrganizationInboxEndpoint
from sentry.inbox.filters import InboxFilterSerializer, filter_inbox_items
from sentry.inbox.paginator import InboxPaginator
from sentry.inbox.response_types import InboxItemResponse, InboxUpdateResponse
from sentry.inbox.serializers import InboxItemSerializer
from sentry.models.organization import Organization
from sentry.notifications.models.inboxitem import InboxItem
from sentry.utils.auth import AuthenticatedHttpRequest
from sentry.utils.cursors import StringCursor


class InboxUpdateRequest(TypedDict, total=False):
    isRead: bool
    isArchived: bool
    undoRemoval: bool


class InboxUpdate(TypedDict, total=False):
    last_read_at: datetime | None
    status: int
    is_archived: bool


class InboxUpdateSerializer(serializers.Serializer[None, InboxUpdate]):
    isRead = serializers.BooleanField(
        required=False,
        help_text="Set to `true` to mark items as read, or `false` to mark them as unread.",
    )
    isArchived = serializers.BooleanField(
        required=False,
        help_text="Set to `true` to archive items, or `false` to return them to the inbox.",
    )
    undoRemoval = serializers.BooleanField(
        required=False, help_text="Set to `true` to restore recently removed items."
    )

    def validate(self, attrs: InboxUpdateRequest) -> InboxUpdate:
        if not attrs:
            raise serializers.ValidationError("Provide isRead, isArchived, or undoRemoval.")
        updates: InboxUpdate = {}
        if "isRead" in attrs:
            updates["last_read_at"] = timezone.now() if attrs["isRead"] else None
        if "isArchived" in attrs:
            updates["is_archived"] = attrs["isArchived"]
        if attrs.get("undoRemoval"):
            updates["status"] = ObjectStatus.ACTIVE
        return updates


@cell_silo_endpoint
@extend_schema(tags=["Organizations"])
class OrganizationInboxIndexEndpoint(OrganizationInboxEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "DELETE": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    # Retries can mark newer activity read or remove newly matching items.
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="List Personal Inbox Items",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            *PAGINATION_PARAMETERS,
            InboxFilterSerializer,
        ],
        responses={
            200: inline_sentry_response_serializer("InboxItems", list[InboxItemResponse]),
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
        examples=InboxExamples.LIST_ITEMS,
    )
    def get(
        self, request: AuthenticatedHttpRequest, organization: Organization
    ) -> Response[list[InboxItemResponse]]:
        """Return inbox items for the authenticated user, ordered by most recent activity.

        Each item groups activity for an issue or investigation.
        Use `is_archived=true` to list archived items.
        """
        filters = InboxFilterSerializer(data=request.GET)
        if not filters.is_valid():
            raise ParseError({"detail": filters.errors})
        user = request.user
        items: QuerySet[InboxItem] = InboxItem.objects.filter(
            organization=organization, user_id=user.id, status=ObjectStatus.ACTIVE
        )
        items = filter_inbox_items(items, filters.validated_data).select_related("organization")
        return self.paginate(
            request,
            queryset=items,
            order_by="-last_activity_at",
            paginator_cls=InboxPaginator,
            cursor_cls=StringCursor,
            default_per_page=25,
            max_per_page=100,
            # Subject deletion removes its inbox items, so a missing subject is rare and
            # short-lived. Drop it rather than filter every query.
            on_results=lambda page: [
                item for item in serialize(page, user, InboxItemSerializer()) if item is not None
            ],
        )

    @extend_schema(
        operation_id="Update Personal Inbox Items",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, InboxFilterSerializer],
        request=InboxUpdateSerializer,
        responses={
            200: inline_sentry_response_serializer("InboxUpdateResponse", InboxUpdateResponse),
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
        examples=InboxExamples.UPDATE_ITEMS,
    )
    def put(
        self, request: AuthenticatedHttpRequest, organization: Organization
    ) -> Response[InboxUpdateResponse]:
        """Update the read or archive state of inbox items, or undo a recent removal.

        Updates select unarchived items by default. Unarchiving (`isArchived: false`)
        selects archived items by default. Use `is_archived` to select either set explicitly.

        Archiving preserves read state and event history. A new event for the same
        subject returns the item to the inbox.
        """
        filters = InboxFilterSerializer(data=request.GET)
        if not filters.is_valid():
            raise ParseError({"detail": filters.errors})
        serializer = InboxUpdateSerializer(data=request.data, partial=True)
        if not serializer.is_valid():
            raise ParseError({"detail": serializer.errors})
        updates = serializer.validated_data
        items: QuerySet[InboxItem] = InboxItem.objects.filter(
            organization=organization,
            user_id=require_user(request).id,
        )
        item_filters = filters.validated_data
        if updates.get("is_archived") is False:
            item_filters.setdefault("is_archived", "true")
        items = filter_inbox_items(items, item_filters)
        if "status" in updates:
            items = items.filter(status__in=[ObjectStatus.ACTIVE, ObjectStatus.PENDING_DELETION])
        else:
            items = items.filter(status=ObjectStatus.ACTIVE)
        return Response({"updatedCount": items.update(**updates)})

    @extend_schema(
        operation_id="Remove Personal Inbox Items",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, InboxFilterSerializer],
        request=None,
        responses={
            204: None,
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: AuthenticatedHttpRequest, organization: Organization
    ) -> Response[None]:
        """Remove inbox items from the authenticated user's inbox.

        By default, this removes matching unarchived items. Use `is_archived=true`
        to remove archived items. To undo a removal within one hour, use the same
        archive filter and set `undoRemoval` to `true`.
        """
        filters = InboxFilterSerializer(data=request.GET)
        if not filters.is_valid():
            raise ParseError({"detail": filters.errors})
        user = require_user(request)
        items = InboxItem.objects.filter(organization=organization, user_id=user.id)
        matching_items = filter_inbox_items(
            items.filter(status=ObjectStatus.ACTIVE), filters.validated_data
        )
        with transaction.atomic(using=router.db_for_write(InboxItem)):
            item_ids = list(
                matching_items.order_by("id").select_for_update().values_list("id", flat=True)
            )
            if item_ids:
                items.filter(id__in=item_ids).update(status=ObjectStatus.PENDING_DELETION)
                # Replace old schedules so queued jobs cannot act on a renewed removal.
                CellScheduledDeletion.objects.filter(
                    app_label=InboxItem._meta.app_label,
                    model_name=InboxItem.__name__,
                    object_id__in=item_ids,
                ).delete()
                scheduled_at = timezone.now() + timedelta(hours=1)
                CellScheduledDeletion.objects.bulk_create(
                    [
                        CellScheduledDeletion(
                            app_label=InboxItem._meta.app_label,
                            model_name=InboxItem.__name__,
                            object_id=item_id,
                            date_scheduled=scheduled_at,
                            actor_id=user.id,
                        )
                        for item_id in item_ids
                    ]
                )
        return Response(status=204)
