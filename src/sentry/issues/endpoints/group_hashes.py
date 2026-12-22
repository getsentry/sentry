import logging
from collections.abc import Sequence
from functools import partial
from typing import Annotated, NotRequired, TypedDict

from django.contrib.auth.models import AnonymousUser
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.helpers.deprecation import deprecated
from sentry.api.paginator import MAX_LIMIT, BadPaginationError, GenericOffsetPaginator
from sentry.api.serializers import EventSerializer, SimpleEventSerializer, serialize
from sentry.api.serializers.models.event import (
    FULL_PAYLOAD_MAX_PER_PAGE,
    EventSerializerResponse,
    SimpleEventSerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.event_examples import EventExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, IssueParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.issues.endpoints.bases.group import GroupEndpoint
from sentry.issues.grouptype import GroupCategory
from sentry.issues.merge_conflicts import (
    OperationReceipt,
    check_move_conflicts,
    check_unmerge_selection,
    merge_conflict_checks_enabled,
    pending_fingerprints,
)
from sentry.issues.merge_tracking import create_unmerge_operation, uses_resumable_issue_operations
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.services import eventstore
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.tasks.unmerge import start_unmerge
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.utils import metrics
from sentry.utils.cursors import Cursor, CursorResult
from sentry.utils.snuba import raw_query

logger = logging.getLogger(__name__)


class GroupHashesResult(TypedDict):
    pendingOperation: NotRequired[
        Annotated[
            OperationReceipt,
            ApiDescription("Unfinished move affecting this fingerprint on this issue"),
        ]
    ]
    id: Annotated[str, ApiDescription("Fingerprint hash")]
    latestEvent: Annotated[
        EventSerializerResponse | SimpleEventSerializerResponse | None,
        ApiDescription("Latest event with the hash. Null when the event isn't found"),
    ]
    mergedBySeer: Annotated[
        bool, ApiDescription("Whether Seer merged the hash into the issue as a similar error")
    ]
    seerMatchDistance: Annotated[
        float | None,
        ApiDescription(
            "Distance between the hash's stack trace and the issue's when Seer merged them. Null when Seer didn't merge the hash"
        ),
    ]


type HashRow = tuple[dict[str, str], GroupHash | None]


class GroupHashesPaginator(GenericOffsetPaginator):
    """Page through Snuba rows that still belong to the issue or have a pending move."""

    MAX_SNUBA_QUERIES = 5

    def __init__(self, group: Group, pending: dict[str, OperationReceipt] | None) -> None:
        self.group = group
        self.pending = pending
        super().__init__(self.fetch_hashes)

    def fetch_hashes(self, offset: int, limit: int) -> list[HashRow]:
        rows = raw_query(
            aggregations=[
                ["argMax(event_id, timestamp)", None, "event_id"],
                ["max", "timestamp", "latest_event_timestamp"],
            ],
            filter_keys={"project_id": [self.group.project_id], "group_id": [self.group.id]},
            groupby=["primary_hash"],
            referrer="api.group-hashes",
            orderby=["-latest_event_timestamp", "primary_hash"],
            tenant_ids={"organization_id": self.group.project.organization_id},
            offset=offset,
            limit=limit,
        )["data"]
        hashes = {
            h.hash: h
            for h in GroupHash.objects.filter(
                project_id=self.group.project_id,
                group_id=self.group.id,
                hash__in=[row["primary_hash"] for row in rows],
            ).select_related("_metadata")
        }
        return [(row, hashes.get(row["primary_hash"])) for row in rows]

    def _fetch_visible_page(
        self, offset: int, limit: int, *, backwards: bool
    ) -> tuple[list[HashRow], int, bool]:
        """Return visible rows in scan order, the next Snuba offset and whether more rows remain."""
        assert self.pending is not None
        visible: list[HashRow] = []
        for query_number in range(1, self.MAX_SNUBA_QUERIES + 1):
            # Usually one extra fingerprint is enough to tell if there's another page.
            # When Snuba still lists moved fingerprints, scan larger batches to fill the page.
            batch_size = limit + 1 if query_number == 1 else MAX_LIMIT
            if backwards:
                batch_size = min(offset, batch_size)
                if not batch_size:
                    return visible, offset, False
                batch = self.fetch_hashes(offset - batch_size, batch_size)
                batch.reverse()
                has_more = len(batch) == batch_size and offset > batch_size
            else:
                # On the last query, ask for one extra row to tell whether Snuba has
                # more fingerprints after this batch. If we process the whole batch,
                # the next cursor points to that extra row.
                snuba_limit = (
                    batch_size + 1 if query_number == self.MAX_SNUBA_QUERIES else batch_size
                )
                batch = self.fetch_hashes(offset, snuba_limit)
                has_more = len(batch) == snuba_limit

            for row, group_hash in batch[:batch_size]:
                if group_hash is not None or row["primary_hash"] in self.pending:
                    if len(visible) == limit:
                        return visible, offset, True
                    visible.append((row, group_hash))
                # The cursor counts every Snuba row, including fingerprints we skipped.
                offset += -1 if backwards else 1

            if not has_more:
                return visible, offset, False

        return visible, offset, True

    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[object]:
        if self.pending is None:
            return super().get_result(limit, cursor)

        offset = cursor.offset if cursor is not None else 0
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")
        backwards = cursor is not None and cursor.is_prev
        results, boundary, more = self._fetch_visible_page(offset, limit, backwards=backwards)
        if backwards:
            return CursorResult(
                results[::-1],
                prev=Cursor(0, boundary, True, more),
                next=Cursor(0, offset, False, True),
            )
        return CursorResult(
            results,
            prev=Cursor(0, offset, True, offset > 0),
            next=Cursor(0, boundary, False, more),
        )


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupHashesEndpoint(GroupEndpoint):
    owner = ApiOwner.ISSUES
    max_acceptable_duration = DEFAULT_DURATION_BUDGET
    publish_status = {
        "PUT": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PUBLIC,
    }

    def get_per_page(
        self, request: Request, default_per_page: int | None = None, max_per_page: int | None = None
    ) -> int:
        per_page = super().get_per_page(request, default_per_page, max_per_page)
        if request.GET.get("full") not in ("0", "false"):
            return min(per_page, FULL_PAYLOAD_MAX_PER_PAGE)
        return per_page

    @extend_schema(
        operation_id="listOrganizationIssueHashes",
        summary="List an Issue's Hashes",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            # This endpoint defaults `full` to True, unlike the shared
            # EventParams.FULL_PAYLOAD which siblings use with default=False.
            OpenApiParameter(
                name="full",
                type=OpenApiTypes.BOOL,
                location=OpenApiParameter.QUERY,
                required=False,
                default=True,
                description="Specify true to include the full event body, including the stacktrace, in the event payload. When true, the page size is capped at 10.",
            ),
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer("GroupHashesResponse", list[GroupHashesResult]),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventExamples.GROUP_HASHES,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-hashes",
        url_names=["sentry-api-0-group-hashes"],
    )
    def get(self, request: Request, group: Group) -> Response[list[GroupHashesResult]]:
        """
        List the hashes that make up an issue. Each hash represents a grouping
        signature used to aggregate individual events into this issue.
        """
        full = request.GET.get("full") not in ("0", "false")

        pending = (
            pending_fingerprints(group.project_id, group.id)
            if group.issue_category == GroupCategory.ERROR
            and uses_resumable_issue_operations(group.project)
            else None
        )

        handle_results = partial(
            self.__handle_results, group.project_id, request.user, full, pending or {}
        )

        return self.paginate(
            request=request,
            on_results=handle_results,
            paginator=GroupHashesPaginator(group, pending),
        )

    @extend_schema(
        operation_id="unmergeOrganizationIssueHashes",
        summary="Unmerge Hashes From an Issue",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            OpenApiParameter(
                name="id",
                location=OpenApiParameter.QUERY,
                required=True,
                many=True,
                type=OpenApiTypes.STR,
                description="The hashes to split off, from the `id` field of the issue's hashes. When conflict checks are enabled, every selected hash must be available on the source and at least one must remain.",
            ),
        ],
        responses={
            202: OpenApiResponse(description="The unmerge was accepted."),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: OpenApiResponse(
                description="The requested fingerprints are unavailable. With conflict checks enabled, this also covers a conflicting operation or a selection that would leave the source issue without a fingerprint."
            ),
        },
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-hashes",
        url_names=["sentry-api-0-group-hashes"],
    )
    def put(self, request: Request, group: Group) -> Response:
        """
        Split hashes off an issue into a new issue. All hashes in one request end up in the
        same new issue, so send one request per issue you want to create.

        The new issue gets a new ID and short ID. Comments, assignee and linked tickets stay
        on the original issue. Events move to the new issue in the background, so it can look
        empty at first.
        """
        grouphash_ids = request.GET.getlist("id")
        if not grouphash_ids:
            return Response()

        use_resumable_worker = (
            group.issue_category == GroupCategory.ERROR
            and uses_resumable_issue_operations(group.project)
        )
        if use_resumable_worker and merge_conflict_checks_enabled(group.project):
            check_move_conflicts(group.project_id, [group.id], unmerge_source=group.id)
            hashes = set(grouphash_ids)
            check_unmerge_selection(group.project_id, group.id, hashes)
            grouphashes = sorted(hashes)
        else:
            grouphashes = list(
                GroupHash.objects.filter(
                    project_id=group.project_id, group=group.id, hash__in=grouphash_ids
                )
                .exclude(state=GroupHash.State.LOCKED_IN_MIGRATION)
                .values_list("hash", flat=True)
            )
            if not grouphashes:
                return Response({"detail": "Already being unmerged"}, status=409)

        if use_resumable_worker:
            operation = create_unmerge_operation(group, grouphashes, get_creator_reference(request))
            try:
                run_unmerge_operation.delay(group.project_id, operation.id)
            except Exception:
                # Maintenance retries queued operations if dispatch fails.
                logger.exception(
                    "issue_unmerge.dispatch_failed",
                    extra={"project_id": group.project_id, "operation_id": operation.id},
                )
        else:
            start_unmerge.delay(
                group.project_id, group.id, None, grouphashes, acting_user_id(request.user)
            )

        metrics.incr(
            "grouping.unmerge_issues",
            sample_rate=1.0,
            # We assume that if someone's merged groups, they were all from the same platform
            tags={"platform": group.platform or "unknown", "sdk": group.sdk or "unknown"},
        )

        return Response(status=202)

    def __handle_results(
        self,
        project_id: int,
        user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
        full: str | bool,
        pending: dict[str, OperationReceipt],
        results: Sequence[HashRow],
    ) -> list[GroupHashesResult]:
        rows = [
            self.__handle_result(user, project_id, full, result, group_hash)
            for result, group_hash in results
        ]

        for row in rows:
            if receipt := pending.get(row["id"]):
                row["pendingOperation"] = receipt
        return rows

    def __handle_result(
        self,
        user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
        project_id: int,
        full: str | bool,
        result: dict[str, str],
        grouphash: GroupHash | None = None,
    ) -> GroupHashesResult:
        event = eventstore.backend.get_event_by_id(project_id, result["event_id"])
        if grouphash and grouphash.metadata and grouphash.metadata.seer_matched_grouphash:
            merged_by_seer = True
            seer_match_distance = grouphash.metadata.seer_match_distance
        else:
            merged_by_seer = False
            seer_match_distance = None

        serializer = EventSerializer if full else SimpleEventSerializer
        response: GroupHashesResult = {
            "id": result["primary_hash"],
            "latestEvent": serialize(event, user, serializer()),
            "mergedBySeer": merged_by_seer,
            "seerMatchDistance": seer_match_distance,
        }

        return response
