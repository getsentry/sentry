from copy import copy
from typing import Any, Literal, Never

from django.db import router, transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType as ProtoTraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.bases.organization import OrganizationEventPermission
from sentry.api.endpoints.organization_trace_item_attribute_details import is_editable_in_dataset
from sentry.api.endpoints.organization_trace_item_attributes import (
    SUPPORTED_DATASETS,
    OrganizationTraceItemAttributesEndpointBase,
    full_retention_window,
    get_column_definitions,
    resolve_attribute_referrer,
)
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.serializers import serialize
from sentry.api.serializers.models.trace_item_attribute_context import (
    TraceItemAttributeContextDeleteResponse,
    TraceItemAttributeContextListResponse,
    TraceItemAttributeContextResponse,
    TraceItemAttributeContextSerializer,
)
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.trace_item_attribute_examples import TraceItemAttributeExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import (
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.exceptions import InvalidSearchQuery
from sentry.explore.models import (
    TraceItemAttributeContext,
    TraceItemAttributeTypes,
    TraceItemTypes,
)
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.eap import constants
from sentry.search.eap.columns import ResolvedAttribute
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.types import (
    AttributeSourceType,
    SearchResolverConfig,
    SupportedTraceItemType,
)
from sentry.search.eap.utils import attribute_name_exists, translate_internal_to_public_alias
from sentry.search.events.types import SnubaParams

AttributeType = Literal["string", "number", "boolean"]


class OrganizationTraceItemAttributeContextPutSerializer(serializers.Serializer[Never]):
    dataset = serializers.ChoiceField(
        SUPPORTED_DATASETS,
        required=False,
        help_text="The trace item dataset the attribute belongs to. Send this or `datasets`.",
    )
    datasets = serializers.ListField(
        child=serializers.ChoiceField(SUPPORTED_DATASETS),
        required=False,
        allow_empty=False,
        help_text=(
            "The trace item datasets to save the same context for, all at once. Send this "
            "or `dataset`."
        ),
    )
    attributeType = serializers.ChoiceField(
        TraceItemAttributeTypes.TYPE_NAMES,
        source="attribute_type",
        help_text="The stored type of the attribute.",
    )
    brief = serializers.CharField(
        max_length=280,
        required=False,
        help_text=(
            "A short description of what the attribute represents. Required when creating "
            "context. Omit to keep the stored value."
        ),
    )
    additionalContext = serializers.CharField(
        source="additional_context",
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Longer free-form notes about the attribute. Omit to keep the stored value.",
    )
    examples = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="Example values of the attribute. Omit to keep the stored value.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if ("dataset" in attrs) == ("datasets" in attrs):
            raise serializers.ValidationError({"dataset": "Send either `dataset` or `datasets`."})
        return attrs


class OrganizationTraceItemAttributeContextDeleteSerializer(serializers.Serializer[Never]):
    dataset = serializers.MultipleChoiceField(
        choices=SUPPORTED_DATASETS,
        allow_empty=False,
        help_text="The trace item datasets to delete the context from. Repeat for several.",
    )
    attributeType = serializers.ChoiceField(
        TraceItemAttributeTypes.TYPE_NAMES,
        source="attribute_type",
        help_text="The stored type of the attribute.",
    )


def attribute_exists_in_storage(
    resolver: SearchResolver,
    item_type: SupportedTraceItemType,
    internal_name: str,
    attr_type: AttributeKey.Type.ValueType,
) -> bool:
    """Whether the internal name exists in storage for the resolver's params and type."""
    meta = resolver.resolve_meta(referrer=resolve_attribute_referrer(item_type.value).value)
    meta.trace_item_type = constants.SUPPORTED_TRACE_ITEM_TYPE_MAP.get(
        item_type, ProtoTraceItemType.TRACE_ITEM_TYPE_SPAN
    )

    with handle_query_errors():
        return attribute_name_exists(meta, attr_type, internal_name)


def resolve_context_attribute(
    snuba_params: SnubaParams,
    trace_item_type: SupportedTraceItemType,
    key: str,
    attribute_type: AttributeType,
) -> tuple[SearchResolver, ResolvedAttribute]:
    resolver = SearchResolver(
        params=snuba_params,
        config=SearchResolverConfig(),
        definitions=get_column_definitions(trace_item_type),
    )

    # Canonicalize the key to its internal name so every check and write
    # share one identity and equivalent key forms collapse to a single row.
    try:
        resolved_attribute, _ = resolver.resolve_attribute(key)
    except InvalidSearchQuery:
        raise ParseError("Invalid attribute query.")

    internal_name = resolved_attribute.internal_name
    _, _, source = translate_internal_to_public_alias(
        internal_name, attribute_type, trace_item_type
    )
    if source["source_type"] != AttributeSourceType.USER or not is_editable_in_dataset(
        internal_name, trace_item_type, snuba_params
    ):
        raise ParseError(
            f"`{resolved_attribute.public_alias}` is a reserved sentry attribute in "
            f"{trace_item_type.value}, therefore its context cannot be changed."
        )

    return resolver, resolved_attribute


def resolve_custom_attribute(
    snuba_params: SnubaParams, dataset: str, key: str, attribute_type: AttributeType
) -> str:
    trace_item_type = SupportedTraceItemType(dataset)

    # Existence is a property of all the org's data, so always check against
    # the full retention window and ignore any time range filters
    # (`statsPeriod`/`start`/`end`) on the request.
    params = copy(snuba_params)
    params.start, params.end = full_retention_window(trace_item_type)

    resolver, resolved_attribute = resolve_context_attribute(
        params, trace_item_type, key, attribute_type
    )

    internal_name = resolved_attribute.internal_name
    public_alias = resolved_attribute.public_alias

    attr_type = constants.ATTRIBUTES_QUERY_PARAM_TO_ATTRIBUTE_TYPE_MAP.get(
        attribute_type, AttributeKey.Type.TYPE_STRING
    )
    if not attribute_exists_in_storage(resolver, trace_item_type, internal_name, attr_type):
        raise ParseError(f"Attribute `{public_alias}` was not found in {dataset}.")

    return internal_name


def get_context_lookup(
    organization: Organization,
    project: Project | None,
    dataset: str,
    internal_name: str,
    attribute_type: str,
) -> dict[str, Any]:
    return {
        "organization": organization,
        "project": project,
        "item_type": TraceItemTypes.get_id_for_type_name(dataset),
        "attribute_key": internal_name,
        "attribute_type": TraceItemAttributeTypes.get_id_for_type_name(attribute_type),
    }


CONTEXT_PROJECT_PARAM = OpenApiParameter(
    name="project",
    location="query",
    required=False,
    type=str,
    description=(
        "The ID or slug of the single project to scope the context to, or `-1` "
        "for organization-wide context. May only be omitted when the "
        "organization has exactly one accessible project."
    ),
)


class OrganizationTraceItemAttributeContextPermission(OrganizationEventPermission):
    scope_map = {
        **OrganizationEventPermission.scope_map,
        "DELETE": ["event:write", "event:admin"],
    }


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationTraceItemAttributeContextEndpoint(OrganizationTraceItemAttributesEndpointBase):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset()
    owner = ApiOwner.DATA_BROWSING
    permission_classes = (OrganizationTraceItemAttributeContextPermission,)

    def get_context_scope(
        self, request: Request, organization: Organization
    ) -> tuple[SnubaParams, Project | None]:
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            raise ParseError("No projects available.")

        # Scope to a single project, or org-wide for the all-projects sentinel
        # (`-1`/`$all`); no subset in between.
        if self.get_requested_project_params_unchecked(request).has_all_projects_sentinel:
            return snuba_params, None
        if len(snuba_params.projects) == 1:
            return snuba_params, snuba_params.projects[0]
        raise ParseError(
            "Pass a single `project`, or all projects (`-1`/`$all`) for organization-wide context."
        )

    @extend_schema(
        operation_id="updateOrganizationTraceItemAttributeContext",
        summary="Create or Update a Trace Item Attribute's Context",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="key",
                location="path",
                required=True,
                type=str,
                description="The custom attribute key to set context for.",
            ),
            CONTEXT_PROJECT_PARAM,
        ],
        request=OrganizationTraceItemAttributeContextPutSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "TraceItemAttributeContextPutResponse",
                TraceItemAttributeContextResponse | TraceItemAttributeContextListResponse,
            ),
            201: inline_sentry_response_serializer(
                "TraceItemAttributeContextPutResponse",
                TraceItemAttributeContextResponse | TraceItemAttributeContextListResponse,
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=TraceItemAttributeExamples.UPDATE_TRACE_ITEM_ATTRIBUTE_CONTEXT,
    )
    def put(
        self, request: Request, organization: Organization, key: str
    ) -> (
        Response[TraceItemAttributeContextResponse | TraceItemAttributeContextListResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Create or update the authored context (a brief description, notes, and example
        values) for a custom trace item attribute. Context is scoped to a single project,
        or to the whole organization when all projects (`-1`) are requested. Attributes that
        Sentry defines or renames cannot be given custom context, and the attribute must have
        been seen in stored data. `brief` is required when creating context; omit it, or any
        other optional field, on update to keep the stored value. Send `datasets` to save the
        same context for several datasets at once; it returns them all as `contexts`, and
        saves none if any dataset is rejected. Returns `201` when any new context is created
        and `200` when only existing context is updated.
        """
        if not self.has_feature(organization, request):
            return Response(status=404)

        serializer = OrganizationTraceItemAttributeContextPutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        data = serializer.validated_data

        attribute_type = data["attribute_type"]
        datasets: list[str] = (
            list(dict.fromkeys(data["datasets"])) if "datasets" in data else [data["dataset"]]
        )

        snuba_params, scope_project = self.get_context_scope(request, organization)

        internal_names = {
            dataset: resolve_custom_attribute(snuba_params, dataset, key, attribute_type)
            for dataset in datasets
        }

        # Only persist optional fields that were provided, so a partial update
        # doesn't clear previously stored context.
        optional_fields = {
            field: data[field]
            for field in ("brief", "additional_context", "examples")
            if field in data
        }
        if "additional_context" in optional_fields:
            optional_fields["additional_context"] = optional_fields["additional_context"] or None
        defaults = {
            "updated_by_id": acting_user_id(request.user),
            **optional_fields,
        }
        saved: dict[str, tuple[TraceItemAttributeContext, bool]] = {}
        with transaction.atomic(router.db_for_write(TraceItemAttributeContext)):
            # Lock rows in one fixed order, so concurrent saves can't deadlock.
            for dataset in sorted(internal_names):
                # The lookup kwargs match the unique constraints, so a losing
                # concurrent INSERT normally becomes an update.
                context, created = TraceItemAttributeContext.objects.update_or_create(
                    **get_context_lookup(
                        organization,
                        scope_project,
                        dataset,
                        internal_names[dataset],
                        attribute_type,
                    ),
                    defaults=defaults,
                    create_defaults={
                        "additional_context": None,
                        "examples": [],
                        **defaults,
                        **get_creator_reference(request),
                    },
                )
                # New context always needs a brief
                if created and "brief" not in data:
                    raise serializers.ValidationError(
                        {"brief": [f"A brief is required to create context for {dataset}."]}
                    )
                saved[dataset] = (context, created)

        contexts = [saved[dataset][0] for dataset in datasets]
        status = 201 if any(created for _, created in saved.values()) else 200
        response_serializer = TraceItemAttributeContextSerializer()
        body: TraceItemAttributeContextResponse | TraceItemAttributeContextListResponse
        if "datasets" in data:
            body = {"contexts": serialize(contexts, request.user, response_serializer)}
        else:
            body = serialize(contexts[0], request.user, response_serializer)
        return Response(body, status=status)

    @extend_schema(
        operation_id="deleteOrganizationTraceItemAttributeContext",
        summary="Delete a Trace Item Attribute's Context",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="key",
                location="path",
                required=True,
                type=str,
                description="The custom attribute key to delete context for.",
            ),
            CONTEXT_PROJECT_PARAM,
            OrganizationTraceItemAttributeContextDeleteSerializer,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "TraceItemAttributeContextDeleteResponse",
                TraceItemAttributeContextDeleteResponse,
            ),
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=TraceItemAttributeExamples.DELETE_TRACE_ITEM_ATTRIBUTE_CONTEXT,
    )
    def delete(
        self, request: Request, organization: Organization, key: str
    ) -> (
        Response[None]
        | Response[TraceItemAttributeContextDeleteResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Delete the authored context for a custom trace item attribute, from a single
        project or from the whole organization when all projects (`-1`) are requested.
        Deleting a project's context makes it go back to any organization-wide context.
        Attributes that Sentry defines or renames are rejected. The attribute doesn't need to
        be in stored data. Returns `404` when no context matches the requested datasets,
        attribute type, and project. Otherwise deletes the context of every requested dataset
        that has one, and returns `204`, or `200` listing the datasets that had no context.
        """
        if not self.has_feature(organization, request):
            return Response(status=404)

        serializer = OrganizationTraceItemAttributeContextDeleteSerializer(data=request.GET)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        data = serializer.validated_data

        snuba_params, scope_project = self.get_context_scope(request, organization)

        internal_names: dict[str, str] = {}
        for dataset in data["dataset"]:
            _, attribute = resolve_context_attribute(
                snuba_params, SupportedTraceItemType(dataset), key, data["attribute_type"]
            )
            internal_names[dataset] = attribute.internal_name

        missing_datasets: list[str] = []
        with transaction.atomic(router.db_for_write(TraceItemAttributeContext)):
            for dataset in sorted(internal_names):
                count, _ = TraceItemAttributeContext.objects.filter(
                    **get_context_lookup(
                        organization,
                        scope_project,
                        dataset,
                        internal_names[dataset],
                        data["attribute_type"],
                    )
                ).delete()
                if not count:
                    missing_datasets.append(dataset)

        # A wrong attribute type or project scope matches nothing, so tell the
        # caller instead of reporting a delete that never happened.
        if len(missing_datasets) == len(internal_names):
            datasets = ", ".join(f"`{dataset}`" for dataset in sorted(internal_names))
            scope = f"project `{scope_project.slug}`" if scope_project else "all projects"
            raise NotFound(
                f"No context found for `{key}` in {datasets} with attributeType "
                f"`{data['attribute_type']}` for {scope}."
            )

        if missing_datasets:
            return Response({"missingDatasets": missing_datasets})
        return Response(status=204)
