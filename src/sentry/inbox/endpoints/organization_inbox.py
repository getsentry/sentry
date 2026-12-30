from datetime import datetime
from functools import partial
from typing import TypedDict

from django.db import router, transaction
from django.db.models import Q, QuerySet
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
from sentry.inbox.endpoints.base import PAGINATION_PARAMETERS, OrganizationInboxEndpoint
from sentry.inbox.filters import UNREAD_ITEMS, InboxFilterSerializer, filter_inbox_items
from sentry.inbox.paginator import InboxPaginator
from sentry.inbox.response_types import InboxItemResponse, InboxUpdateResponse
from sentry.inbox.serializers import InboxItemSerializer
from sentry.models.organization import Organization
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.platform.push.tasks import (
    MAX_INBOX_ITEM_IDS_PER_PUSH,
    queue_inbox_read_push,
)
from sentry.utils.auth import AuthenticatedHttpRequest
from sentry.utils.cursors import StringCursor


class InboxUpdateRequest(TypedDict, total=False):
    isRead: bool
    isArchived: bool


class InboxUpdate(TypedDict, total=False):
    last_read_at: datetime | None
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

    def validate(self, attrs: InboxUpdateRequest) -> InboxUpdate:
        if not attrs:
            raise serializers.ValidationError("Provide isRead or isArchived.")
        updates: InboxUpdate = {}
        if "isRead" in attrs:
            updates["last_read_at"] = timezone.now() if attrs["isRead"] else None
        if "isArchived" in attrs:
            updates["is_archived"] = attrs["isArchived"]
        return updates


@cell_silo_endpoint
@extend_schema(tags=["Organizations"])
class OrganizationInboxIndexEndpoint(OrganizationInboxEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    # Retries can mark newer activity read or archive newly matching items.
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
        """Update the read or archive state of inbox items.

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
            status=ObjectStatus.ACTIVE,
        )
        item_filters = filters.validated_data
        if updates.get("is_archived") is False:
            item_filters.setdefault("is_archived", "true")
        items = filter_inbox_items(items, item_filters)
        # The items this update clears from the user's phones: newly read or newly archived.
        cleared = Q()
        if updates.get("last_read_at") is not None:
            cleared |= UNREAD_ITEMS
        if updates.get("is_archived") is True:
            cleared |= Q(is_archived=False)
        cleared_ids = (
            list(
                items.filter(cleared)
                .order_by("-last_activity_at", "-id")
                .values_list("id", flat=True)[:MAX_INBOX_ITEM_IDS_PER_PUSH]
            )
            if cleared
            else []
        )
        updated_count = items.update(**updates)
        if cleared_ids:
            transaction.on_commit(
                partial(
                    queue_inbox_read_push,
                    organization=organization,
                    user_id=require_user(request).id,
                    inbox_item_ids=cleared_ids,
                ),
                using=router.db_for_write(InboxItem),
            )
        return Response({"updatedCount": updated_count})
