from datetime import datetime
from functools import partial
from typing import Any, Collection, Sequence

from django.db import router, transaction
from django.db.models import (
    Case,
    Count,
    Exists,
    IntegerField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationEndpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.event_search import SearchConfig, SearchFilter, SearchKey, default_config
from sentry.api.event_search import parse_search_query as base_parse_search_query
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework.error_codes import validation_error_with_code
from sentry.api.utils import to_valid_int_id, to_valid_int_id_list
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_SUCCESS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.workflow_engine_examples import WorkflowEngineExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    GlobalParams,
    OrganizationParams,
    VisibilityParams,
    WorkflowParams,
)
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.utils import parse_user_value
from sentry.signals import alert_rule_created
from sentry.utils.audit import create_audit_entry
from sentry.utils.dates import ensure_aware
from sentry.workflow_engine.endpoints.serializers.workflow_serializer import (
    WorkflowSerializer,
    WorkflowSerializerResponse,
)
from sentry.workflow_engine.endpoints.utils.filters import apply_filter
from sentry.workflow_engine.endpoints.utils.permissions import enforce_workflow_creation_permissions
from sentry.workflow_engine.endpoints.utils.sortby import SortByParam
from sentry.workflow_engine.endpoints.utils.workflow_filters import get_excluded_workflow_types
from sentry.workflow_engine.endpoints.validators.base.workflow import WorkflowValidator
from sentry.workflow_engine.endpoints.validators.detector_workflow_mutation import (
    DetectorWorkflowMutationValidator,
)
from sentry.workflow_engine.endpoints.validators.error_codes import WORKFLOW_ERROR_CODES
from sentry.workflow_engine.endpoints.validators.utils import (
    enforce_workflow_access,
    enforce_workflow_edit_permissions,
    should_include_all_projects_detector_workflows,
    should_include_all_projects_detector_workflows_or_raise,
)
from sentry.workflow_engine.models import Detector, DetectorWorkflow, Workflow
from sentry.workflow_engine.models.workflow_fire_history import WorkflowFireHistory
from sentry.workflow_engine.processors.detector import get_all_projects_detector
from sentry.workflow_engine.types import (
    DetectorId,
    DetectorType,
    WorkflowEngineAPIOperation,
    WorkflowType,
)

# Maps API field name to database field name, with synthetic aggregate fields keeping
# to our field naming scheme for consistency.
SORT_COL_MAP = {
    "name": "name",
    "id": "id",
    "dateCreated": "date_added",
    "dateUpdated": "date_updated",
    "connectedDetectors": "connected_detectors",
    "actions": "actions",
    "lastTriggered": "last_triggered",
}

workflow_search_config = SearchConfig.create_from(
    default_config,
    text_operator_keys={"name", "action"},
    allowed_keys={"name", "action", "created_by"},
    allow_boolean=False,
    free_text_key="query",
)
parse_workflow_query = partial(base_parse_search_query, config=workflow_search_config)


def parse_requested_workflow_types(
    raw_types: Sequence[str], excluded_types: Collection[str]
) -> frozenset[WorkflowType]:
    """
    Handle the requested `type` values
    - If none are specified, return an empty set so the caller applies no type filter
    - Reject any value that is not a workflow type available for the operation
    """
    invalid_types = [
        raw_type
        for raw_type in raw_types
        if raw_type not in WorkflowType or raw_type in excluded_types
    ]

    if invalid_types:
        raise serializers.ValidationError(
            {"type": [f"Invalid workflow type(s): {', '.join(invalid_types)}"]}
        )

    return frozenset(WorkflowType(raw_type) for raw_type in raw_types)


class OrganizationWorkflowPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin", "alerts:read"],
        "POST": ["org:read", "org:write", "org:admin", "alerts:write"],
        "PUT": ["org:read", "org:write", "org:admin", "alerts:write"],
        "DELETE": ["org:read", "org:write", "org:admin", "alerts:write"],
    }


class OrganizationWorkflowEndpoint(OrganizationEndpoint):
    permission_classes = (OrganizationWorkflowPermission,)

    def convert_args(
        self, request: Request, workflow_id: str, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Organization | Workflow]]:
        args, kwargs = super().convert_args(request, *args, **kwargs)

        organization = kwargs["organization"]

        validated_workflow_id = to_valid_int_id("workflow_id", workflow_id, raise_404=True)

        try:
            kwargs["workflow"] = Workflow.objects.exclude(
                type__in=get_excluded_workflow_types(
                    request.method, organization, actor=request.user
                )
            ).get(organization=organization, id=validated_workflow_id)
        except Workflow.DoesNotExist:
            raise ResourceDoesNotExist

        enforce_workflow_access(kwargs["workflow"], kwargs["organization"], request)

        return args, kwargs


class BulkUpdateAlertsSerializer(DetectorWorkflowMutationValidator):
    # Redeclared for this endpoint's wording.
    enabled = serializers.BooleanField(help_text="Whether to enable or disable the alerts")


@cell_silo_endpoint
@extend_schema(tags=["Monitors"])
class OrganizationWorkflowIndexEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
        "DELETE": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset({"PUT"})
    owner = ApiOwner.ISSUES
    permission_classes = (OrganizationWorkflowPermission,)

    def filter_workflows(
        self,
        request: Request,
        organization: Organization,
        operation: WorkflowEngineAPIOperation,
    ) -> QuerySet[Workflow]:
        """
        Helper function to filter workflows based on request parameters.
        Project filtering is ALWAYS applied to ensure users can only
        access workflows connected to projects they have access to.
        Workflow types that do not allow the operation are never returned.
        """
        excluded_types = get_excluded_workflow_types(operation, organization, actor=request.user)

        requested_types = parse_requested_workflow_types(
            request.GET.getlist("type"), excluded_types
        )

        queryset: QuerySet[Workflow] = Workflow.objects.filter(
            organization_id=organization.id
        ).exclude(type__in=excluded_types)

        if requested_types:
            queryset = queryset.filter(type__in=requested_types)

        if raw_idlist := request.GET.getlist("id"):
            ids = to_valid_int_id_list("id", raw_idlist)
            queryset = queryset.filter(id__in=ids)

        if raw_detectorlist := request.GET.getlist("detector"):
            detector_ids = to_valid_int_id_list("detector", raw_detectorlist)
            queryset = queryset.filter(detectorworkflow__detector_id__in=detector_ids).distinct()

        if raw_query := request.GET.get("query"):
            try:
                parsed_query = parse_workflow_query(raw_query)
            except InvalidSearchQuery as e:
                raise serializers.ValidationError({"query": [str(e)]})
            for filter in parsed_query:
                assert isinstance(filter, SearchFilter)
                match filter:
                    case SearchFilter(key=SearchKey("name"), operator=("=" | "IN" | "!=")):
                        queryset = apply_filter(queryset, filter, "name")
                    case SearchFilter(key=SearchKey("action"), operator=("=" | "IN" | "!=")):
                        queryset = apply_filter(
                            queryset,
                            filter,
                            "workflowdataconditiongroup__condition_group__dataconditiongroupaction__action__type",
                            distinct=True,
                        )
                    case SearchFilter(
                        key=SearchKey("created_by"),
                        operator=("=" | "IN" | "!=" | "NOT IN"),
                    ):
                        values = (
                            filter.value.value
                            if isinstance(filter.value.value, list)
                            else [filter.value.value]
                        )
                        user_ids = [parse_user_value(v, request.user).id for v in values]
                        created_by_q = Q(created_by_id__in=user_ids)
                        if filter.operator in ("!=", "NOT IN"):
                            queryset = queryset.exclude(created_by_q)
                        else:
                            queryset = queryset.filter(created_by_q)
                    case SearchFilter(key=SearchKey("query"), operator="="):
                        # 'query' is our free text key; all free text gets returned here
                        # as '=', and we search any relevant fields for it.
                        queryset = queryset.filter(
                            Q(name__icontains=filter.value.value)
                            | Q(
                                workflowdataconditiongroup__condition_group__dataconditiongroupaction__action__type__icontains=filter.value.value,
                            )
                        ).distinct()
                    case _:
                        # TODO: What about unrecognized keys?
                        pass

        # This filter is ALWAYS applied so users with no project access only see
        # org-level workflows. A request without project params means "My Projects",
        # so it is scoped to the user's member projects like other organization
        # endpoints. ID and detector lookups target specific workflows, so they
        # search every project the user can access.
        requested_projects = self.get_requested_project_params_unchecked(request)
        include_all_accessible = (
            requested_projects.has_values
            or bool(request.GET.getlist("id"))
            or bool(request.GET.getlist("detector"))
        )
        projects = self.get_projects(
            request, organization, include_all_accessible=include_all_accessible
        )
        accessible_workflows = Q(detectorworkflow__detector__project__in=projects)
        # Detached workflows aren't connected to any project, so they only match
        # requests that aren't scoped to projects: ID lookups and the all-projects
        # sentinels. A request without project params is scoped to member projects.
        if request.GET.getlist("id") or requested_projects.has_all_projects_sentinel:
            accessible_workflows |= Q(detectorworkflow__isnull=True)
        all_projects_detector = get_all_projects_detector(organization.id)
        if all_projects_detector:
            all_projects_workflows_q = Q(detectorworkflow__detector_id=all_projects_detector.id)
            if should_include_all_projects_detector_workflows(request, organization):
                accessible_workflows |= all_projects_workflows_q
            else:
                queryset = queryset.exclude(all_projects_workflows_q)
        queryset = queryset.filter(accessible_workflows).distinct()

        return queryset

    def _get_workflows_for_mutation(
        self,
        request: Request,
        organization: Organization,
        operation: WorkflowEngineAPIOperation,
    ) -> tuple[QuerySet[Workflow], list[Workflow]]:
        """Return the complete set of workflows that the request is allowed to mutate."""
        queryset = self.filter_workflows(request, organization, operation)

        workflows = list(queryset)

        if raw_idlist := request.GET.getlist("id"):
            requested_ids = set(to_valid_int_id_list("id", raw_idlist))
            missing_workflow_ids = requested_ids - {workflow.id for workflow in workflows}
            if missing_workflow_ids:
                all_projects_detector = get_all_projects_detector(organization.id)
                if (
                    all_projects_detector
                    and DetectorWorkflow.objects.filter(
                        detector_id=all_projects_detector.id,
                        workflow_id__in=missing_workflow_ids,
                    ).exists()
                ):
                    should_include_all_projects_detector_workflows_or_raise(request, organization)
                if not workflows:
                    return queryset, workflows
                raise PermissionDenied

        if not workflows:
            return queryset, workflows

        enforce_workflow_edit_permissions(request=request, workflows=workflows)

        return queryset, workflows

    @extend_schema(
        operation_id="listOrganizationWorkflows",
        summary="Fetch Alerts",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            WorkflowParams.SORT_BY,
            WorkflowParams.QUERY,
            WorkflowParams.ID,
            WorkflowParams.DETECTOR,
            WorkflowParams.TYPE,
            OrganizationParams.PROJECT,
            VisibilityParams.PER_PAGE,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListWorkflowSerializer", list[WorkflowSerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=WorkflowEngineExamples.LIST_WORKFLOWS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[WorkflowSerializerResponse]] | Response[DetailResponse]:
        """
        Returns a list of alerts for a given organization
        """
        sort_by = SortByParam.parse(request.GET.get("sortBy", "id"), SORT_COL_MAP)

        queryset = self.filter_workflows(request, organization, WorkflowEngineAPIOperation.LIST)

        # When the `priorityDetector` query param is provided, workflows connected to this detector are sorted first
        priority_detector_id: DetectorId | None = None
        if raw_priority := request.GET.get("priorityDetector"):
            priority_detector_id = to_valid_int_id("priorityDetector", raw_priority)

            is_priority = Exists(
                DetectorWorkflow.objects.filter(
                    workflow=OuterRef("pk"),
                    detector_id=priority_detector_id,
                )
            )
            queryset = queryset.annotate(
                priority_detector_id=Case(
                    When(condition=is_priority, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )

        # Add synthetic fields to the queryset if needed.
        match sort_by.db_field_name:
            case "connected_detectors":
                queryset = queryset.annotate(connected_detectors=Count("detectorworkflow"))
            case "actions":
                queryset = queryset.annotate(
                    actions=Count(
                        "workflowdataconditiongroup__condition_group__dataconditiongroupaction__action",
                    )
                )
            case "last_triggered":
                long_ago = ensure_aware(datetime(1970, 1, 1))

                # We've got an index on (workflow, date_added) which allows a subquery
                # to be more efficient than a Max() aggregation, because it lets us look at ~1
                # workflow fire history row per workflow.
                latest_fire_subquery = Subquery(
                    WorkflowFireHistory.objects.filter(workflow=OuterRef("pk"))
                    .order_by("-date_added")
                    .values("date_added")[:1]
                )

                queryset = queryset.annotate(
                    last_triggered=Coalesce(latest_fire_subquery, long_ago)
                )

        order_by = sort_by.db_order_by
        if priority_detector_id is not None:
            order_by = ("priority_detector_id", *sort_by.db_order_by)

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=order_by,
            paginator_cls=OffsetPaginator,
            on_results=lambda x: serialize(x, request.user),
            count_hits=True,
        )

    @extend_schema(
        operation_id="createOrganizationWorkflow",
        summary="Create an Alert for an Organization",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
        ],
        request=WorkflowValidator,
        responses={
            201: WorkflowSerializer,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=WorkflowEngineExamples.CREATE_WORKFLOW,
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[WorkflowSerializerResponse]:
        """
        Creates an alert for an organization
        """
        validator = WorkflowValidator(
            data=request.data,
            context={"organization": organization, "request": request},
        )
        if not validator.is_valid():
            raise validation_error_with_code(validator.errors, WORKFLOW_ERROR_CODES)
        enforce_workflow_creation_permissions(
            request,
            organization,
            validator.validated_data.get("detector_ids"),
        )
        workflow = validator.create(validator.validated_data)

        if workflow.type == WorkflowType.ALERT:
            detectors = list(
                Detector.objects.filter(detectorworkflow__workflow=workflow)
                .values_list("type", "project_id")
                .distinct()
            )
            detector_types = {detector_type for detector_type, _ in detectors}
            # The signal takes at most one project. The all-projects monitor has a null project_id,
            # so connecting it along with one project's monitor counts as more than one.
            project_ids = {project_id for _, project_id in detectors}
            project_id = project_ids.pop() if len(project_ids) == 1 else None
            alert_rule_created.send_robust(
                sender=type(self),
                user=acting_user(request.user),
                organization=organization,
                project=Project.objects.get_from_cache(id=project_id) if project_id else None,
                rule_id=workflow.id,
                rule_type="metric" if detector_types == {DetectorType.METRIC_ISSUE} else "issue",
                is_api_token=request.auth is not None,
            )

        return Response(
            serialize(workflow, request.user, WorkflowSerializer()),
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        operation_id="updateOrganizationWorkflows",
        summary="Mutate an Organization's Alerts",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            WorkflowParams.QUERY,
            WorkflowParams.ID,
            OrganizationParams.PROJECT,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListWorkflowSerializer", list[WorkflowSerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        request=BulkUpdateAlertsSerializer,
        examples=WorkflowEngineExamples.LIST_WORKFLOWS,
    )
    def put(
        self, request: Request, organization: Organization
    ) -> Response[list[WorkflowSerializerResponse]] | Response[DetailResponse]:
        """
        Bulk enable or disable alerts for a given Organization
        """
        raw_idlist = request.GET.getlist("id")
        if not (
            raw_idlist
            or request.GET.get("query")
            or request.GET.getlist("project")
            or request.GET.getlist("projectSlug")
        ):
            return Response(
                {
                    "detail": "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validator = BulkUpdateAlertsSerializer(data=request.data)
        validator.is_valid(raise_exception=True)
        enabled = validator.validated_data["enabled"]

        queryset, workflows = self._get_workflows_for_mutation(
            request, organization, WorkflowEngineAPIOperation.PUT
        )

        if not workflows:
            return Response(
                {"detail": "No workflows found."},
                status=status.HTTP_200_OK,
            )

        with transaction.atomic(router.db_for_write(Workflow)):
            # We update workflows individually to ensure post_save signals are called
            for workflow in workflows:
                workflow.update(enabled=enabled)

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="id",
            paginator_cls=OffsetPaginator,
            on_results=lambda x: serialize(x, request.user),
        )

    @extend_schema(
        operation_id="deleteOrganizationWorkflows",
        summary="Bulk Delete Alerts",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            WorkflowParams.QUERY,
            WorkflowParams.ID,
            OrganizationParams.PROJECT,
        ],
        responses={
            200: RESPONSE_SUCCESS,
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, organization: Organization
    ) -> Response[None] | Response[DetailResponse]:
        """
        Bulk delete alerts for a given organization
        """
        raw_idlist = request.GET.getlist("id")
        if not (
            raw_idlist
            or request.GET.get("query")
            or request.GET.getlist("project")
            or request.GET.getlist("projectSlug")
        ):
            return Response(
                {
                    "detail": "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        _, workflows = self._get_workflows_for_mutation(
            request, organization, WorkflowEngineAPIOperation.DELETE
        )

        if not workflows:
            return Response(
                {"detail": "No workflows found."},
                status=status.HTTP_200_OK,
            )

        for workflow in workflows:
            with transaction.atomic(router.db_for_write(Workflow)):
                CellScheduledDeletion.schedule(workflow, days=0, actor=request.user)
                create_audit_entry(
                    request=request,
                    organization=organization,
                    target_object=workflow.id,
                    event=audit_log.get_event_id("WORKFLOW_REMOVE"),
                    data=workflow.get_audit_log_data(),
                )
                workflow.update(status=ObjectStatus.PENDING_DELETION)

        return Response(status=status.HTTP_204_NO_CONTENT)
