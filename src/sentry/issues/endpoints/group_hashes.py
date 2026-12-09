import logging
from collections.abc import Sequence
from functools import partial
from typing import Annotated, NotRequired, TypedDict

from django.contrib.auth.models import AnonymousUser
from django.db import router, transaction
from django.db.models.functions import Now
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.helpers.deprecation import deprecated
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.serializers import EventSerializer, SimpleEventSerializer, serialize
from sentry.api.serializers.models.event import (
    FULL_PAYLOAD_MAX_PER_PAGE,
    EventSerializerResponse,
    SimpleEventSerializerResponse,
)
from sentry.api.utils import ServiceUnavailable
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
    lock_groups_for_move,
    merge_conflict_checks_enabled,
    pending_fingerprints,
)
from sentry.issues.merge_logging import log_operation
from sentry.issues.merge_tracking import (
    create_unmerge_operation,
    uses_resumable_merge,
    uses_resumable_unmerge,
)
from sentry.issues.models.issuemergeoperation import IssueUnmergeOperation, OperationStatus
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.services import eventstore
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.tasks.unmerge import start_unmerge
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.utils import metrics
from sentry.utils.iterators import chunked
from sentry.utils.snuba import raw_query

logger = logging.getLogger(__name__)


def dispatch_new_unmerge(operation: IssueUnmergeOperation) -> None:
    log_operation(
        operation, "issue_unmerge.operation_created", fingerprint_count=len(operation.group_hashes)
    )
    try:
        run_unmerge_operation.delay(operation.project_id, operation.id)
    except Exception:
        logger.exception(
            "issue_unmerge.dispatch_failed",
            extra={"project_id": operation.project_id, "operation_id": operation.id},
        )
        if options.get("issues.merge-recovery.batch-size") > 0:
            return  # Maintenance retries queued operations after the dispatch grace period.
        # The broker may have accepted the task before reporting an error. Only close
        # the request if a worker has yet to claim it.
        if IssueUnmergeOperation.objects.filter(
            project_id=operation.project_id,
            id=operation.id,
            status=OperationStatus.QUEUED,
            worker_token__isnull=True,
            destination_group_id__isnull=True,
        ).update(status=OperationStatus.NEEDS_ATTENTION, date_updated=Now()):
            raise ServiceUnavailable() from None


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

        data_fn = partial(
            lambda *args, **kwargs: raw_query(*args, **kwargs)["data"],
            aggregations=[
                ("argMax(event_id, timestamp)", None, "event_id"),
                ("max", "timestamp", "latest_event_timestamp"),
            ],
            filter_keys={"project_id": [group.project_id], "group_id": [group.id]},
            groupby=["primary_hash"],
            referrer="api.group-hashes",
            orderby=["-latest_event_timestamp", "primary_hash"],
            tenant_ids={"organization_id": group.project.organization_id},
        )

        pending = (
            pending_fingerprints(group.project_id, group.id)
            if group.issue_category == GroupCategory.ERROR
            and (uses_resumable_merge(group.project) or uses_resumable_unmerge(group.project))
            else {}
        )

        def page_with_pending(offset: int, limit: int) -> list[dict[str, str]]:
            # Clients that only display hashes with events must be able to reach them
            # all before the eventless pending hashes start.
            page = data_fn(offset=offset, limit=limit)
            if len(page) == limit:
                return page
            missing = set(pending).difference(row["primary_hash"] for row in page)
            if offset:
                for hashes in chunked(sorted(missing), 500):
                    found = data_fn(
                        conditions=[["primary_hash", "IN", hashes]],
                        selected_columns=["primary_hash"],
                        aggregations=[],
                        orderby=[],
                        limit=len(hashes),
                    )
                    missing.difference_update(row["primary_hash"] for row in found)
            skip = 0
            if missing and offset and not page:
                # The cursor may already be partway through the eventless hashes.
                [total] = data_fn(
                    aggregations=[("uniqExact", "primary_hash", "total")], groupby=[], orderby=[]
                )
                skip = max(0, offset - total["total"])
            page.extend(
                {"primary_hash": h} for h in sorted(missing)[skip : skip + limit - len(page)]
            )
            return page

        handle_results = partial(
            self.__handle_results, group.project_id, group.id, request.user, full, pending
        )

        return self.paginate(
            request=request,
            on_results=handle_results,
            paginator=GenericOffsetPaginator(data_fn=page_with_pending if pending else data_fn),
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
            202: OpenApiResponse(
                description="The unmerge was accepted. When an operation is recorded, the response includes its kind and ID."
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: OpenApiResponse(
                description="The requested fingerprints are unavailable. With conflict checks enabled, this also covers a conflicting operation or a selection that would leave the source issue without a fingerprint."
            ),
            503: OpenApiResponse(
                description="The unmerge could not be queued. The request can be retried."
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

        if group.issue_category == GroupCategory.ERROR and merge_conflict_checks_enabled(
            group.project
        ):
            db = router.db_for_write(Group)
            with transaction.atomic(using=db):
                lock_groups_for_move(group.project_id, [group.id])
                check_move_conflicts(group.project_id, [group.id], unmerge_source=group.id)
                hashes = set(grouphash_ids)
                check_unmerge_selection(group.project_id, group.id, hashes)
                operation = create_unmerge_operation(
                    group, sorted(hashes), get_creator_reference(request)
                )
                transaction.on_commit(
                    partial(dispatch_new_unmerge, operation),
                    using=db,
                )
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

            operation = None
            if group.issue_category == GroupCategory.ERROR and uses_resumable_unmerge(
                group.project
            ):
                operation = create_unmerge_operation(
                    group, grouphashes, get_creator_reference(request)
                )
                dispatch_new_unmerge(operation)
            else:
                start_unmerge.delay(
                    group.project_id,
                    group.id,
                    None,
                    grouphashes,
                    acting_user_id(request.user),
                )

        response = (
            {"operation": OperationReceipt(kind="unmerge", id=str(operation.id))}
            if operation
            else None
        )
        metrics.incr(
            "grouping.unmerge_issues",
            sample_rate=1.0,
            # We assume that if someone's merged groups, they were all from the same platform
            tags={"platform": group.platform or "unknown", "sdk": group.sdk or "unknown"},
        )

        return Response(response, status=202)

    def __handle_results(
        self,
        project_id: int,
        group_id: int,
        user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
        full: str | bool,
        pending: dict[str, OperationReceipt],
        results: Sequence[dict[str, str]],
    ) -> list[GroupHashesResult]:
        primary_hashes = [result["primary_hash"] for result in results]
        grouphashes = {
            grouphash.hash: grouphash
            for grouphash in GroupHash.objects.filter(
                project_id=project_id, group_id=group_id, hash__in=primary_hashes
            ).select_related("_metadata")
        }

        rows = [
            self.__handle_result(
                user, project_id, group_id, full, result, grouphashes.get(result["primary_hash"])
            )
            for result in results
        ]

        for row in rows:
            if receipt := pending.get(row["id"]):
                row["pendingOperation"] = receipt
        return rows

    def __handle_result(
        self,
        user: User | RpcUser | AnonymousUser | ServiceAccountPrincipal | None,
        project_id: int,
        group_id: int,
        full: str | bool,
        result: dict[str, str],
        grouphash: GroupHash | None = None,
    ) -> GroupHashesResult:
        event = (
            eventstore.backend.get_event_by_id(project_id, result["event_id"])
            if "event_id" in result
            else None
        )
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
