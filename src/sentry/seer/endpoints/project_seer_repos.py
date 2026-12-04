from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial
from typing import Annotated, Any, TypedDict

from django.db import router, transaction
from django.db.models import QuerySet, Value
from django.db.models.functions import Replace
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log, features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint
from sentry.api.client_kind import ClientKind, get_client_kind
from sentry.api.event_search import QueryToken, SearchConfig, SearchFilter
from sentry.api.event_search import parse_search_query as base_parse_search_query
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.omissions import DeprecatedField, sentry_schema_serializer
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ObjectStatus
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectrepository import ProjectRepository
from sentry.models.repository import Repository
from sentry.seer.autofix.utils import (
    add_seer_project_repos,
    get_seer_project_repo,
    get_token_based_billing_project_repos,
    get_token_based_billing_repo_filter,
    replace_all_seer_project_repos,
    update_seer_project_repo,
)
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.scm_connect import mark_no_scm_integration
from sentry.seer.seer_setup import get_supported_scm_providers

SORT_FIELDS_MAPPING: dict[str, str] = {
    "name": "repository__name",
    "-name": "-repository__name",
    "provider": "provider_normalized",
    "-provider": "-provider_normalized",
}

search_config = SearchConfig.create_from(
    SearchConfig(), allowed_keys={"name", "provider"}, allow_boolean=False, free_text_key="name"
)
parse_search_query = partial(base_parse_search_query, config=search_config)


class BranchOverrideResponse(TypedDict):
    id: Annotated[str, ApiDescription("ID of the branch override")]
    tagName: Annotated[str, ApiDescription("Event tag key to match")]
    tagValue: Annotated[str, ApiDescription("Event tag value to match")]
    branchName: Annotated[
        str, ApiDescription("Branch Seer uses for issues whose events have this tag value")
    ]


class ProjectRepoResponse(TypedDict):
    id: Annotated[str, ApiDescription("ID of the link between the project and the repository")]
    repositoryId: Annotated[str, ApiDescription("ID of the repository")]
    organizationId: Annotated[str, ApiDescription("ID of the organization")]
    provider: Annotated[
        str, ApiDescription("Provider of the repository, such as integrations:github")
    ]
    owner: Annotated[str, ApiDescription("Owner of the repository")]
    name: Annotated[str, ApiDescription("Name of the repository, without the owner")]
    externalId: Annotated[str, ApiDescription("ID of the repository in the provider")]
    integrationId: Annotated[str | None, ApiDescription("ID of the repository's integration")]
    branchName: Annotated[
        str | None,
        ApiDescription("Branch Seer uses instead of the default branch. Null when not set"),
    ]
    branchOverrides: Annotated[
        list[BranchOverrideResponse],
        ApiDescription("Deprecated. Branches Seer uses for issues with matching event tags"),
    ]
    instructions: Annotated[
        str | None, ApiDescription("Instructions Seer follows when working with the repository")
    ]


def _serialize_project_repo(
    project_repo: ProjectRepository, seer_project_repo: SeerProjectRepository | None
) -> ProjectRepoResponse:
    repo = project_repo.repository
    name_parts = repo.name.split("/", 1)
    owner = name_parts[0] if len(name_parts) > 1 else ""
    name = name_parts[1] if len(name_parts) > 1 else repo.name

    return ProjectRepoResponse(
        id=str(project_repo.id),
        repositoryId=str(repo.id),
        organizationId=str(repo.organization_id),
        provider=repo.provider or "",
        owner=owner,
        name=name,
        externalId=repo.external_id or "",
        integrationId=str(repo.integration_id) if repo.integration_id is not None else None,
        branchName=seer_project_repo.branch_name if seer_project_repo else None,
        branchOverrides=(
            [
                BranchOverrideResponse(
                    id=str(bo.id),
                    tagName=bo.tag_name,
                    tagValue=bo.tag_value,
                    branchName=bo.branch_name,
                )
                for bo in seer_project_repo.branch_overrides.all()
            ]
            if seer_project_repo
            else []
        ),
        instructions=seer_project_repo.instructions if seer_project_repo else None,
    )


def _get_seat_based_billing_seer_project_repos(project: Project) -> QuerySet[SeerProjectRepository]:
    """SeerProjectRepository Seer can use under seat-based billing."""
    return SeerProjectRepository.objects.filter(
        project_repository__project=project,
        project_repository__repository__status=ObjectStatus.ACTIVE,
        project_repository__repository__provider__in=get_supported_scm_providers(
            project.organization
        ),
    ).select_related("project_repository", "project_repository__repository")


def _get_seat_based_billing_project_repos(project: Project) -> QuerySet[ProjectRepository]:
    """ProjectRepository Seer can use under seat-based billing."""
    return (
        ProjectRepository.objects.filter(
            project=project,
            seerprojectrepository__isnull=False,
            repository__status=ObjectStatus.ACTIVE,
            repository__provider__in=get_supported_scm_providers(project.organization),
        )
        .select_related("repository", "seerprojectrepository")
        .prefetch_related("seerprojectrepository__branch_overrides")
    )


def _get_seat_based_billing_repos(organization: Organization) -> QuerySet[Repository]:
    """Repos Seer can use under seat-based billing."""
    return Repository.objects.filter(
        organization_id=organization.id,
        status=ObjectStatus.ACTIVE,
        provider__in=get_supported_scm_providers(organization),
    )


def _get_token_based_billing_repos(organization: Organization) -> QuerySet[Repository]:
    """Repos Seer can use under token-based billing."""
    return Repository.objects.filter(get_token_based_billing_repo_filter(organization))


def _validate_repo_ids(project: Project, repo_ids: list[int]) -> None:
    """Raise ValueError if any repo IDs are invalid, inactive, or have providers not supported by Seer."""
    organization = project.organization
    repos = (
        _get_token_based_billing_repos(organization)
        if features.has("organizations:token-billed-seer-enabled", organization)
        else _get_seat_based_billing_repos(organization)
    )
    valid_ids = set(repos.filter(id__in=repo_ids).values_list("id", flat=True))
    invalid_ids = set(repo_ids) - valid_ids
    if invalid_ids:
        raise ValueError(sorted(invalid_ids))


def _apply_search_filters(queryset: Any, filters: Sequence[QueryToken]) -> Any:
    for f in filters:
        if not isinstance(f, SearchFilter):
            continue

        key = f.key.name
        op = f.operator
        value = f.value.value

        if key == "name":
            if op not in ("=", "!="):
                raise InvalidSearchQuery(f"name does not support the {op} operator.")
            if op == "=":
                queryset = queryset.filter(repository__name__icontains=value)
            elif op == "!=":
                queryset = queryset.exclude(repository__name__icontains=value)

        elif key == "provider":
            if op not in ("=", "!=", "IN", "NOT IN"):
                raise InvalidSearchQuery(f"provider does not support the {op} operator.")

            def normalize(provider: str) -> str:
                return provider.removeprefix("integrations:")

            if op == "=":
                queryset = queryset.filter(provider_normalized=normalize(value))
            elif op == "!=":
                queryset = queryset.exclude(provider_normalized=normalize(value))
            elif op == "IN":
                queryset = queryset.filter(provider_normalized__in=[normalize(v) for v in value])
            elif op == "NOT IN":
                queryset = queryset.exclude(provider_normalized__in=[normalize(v) for v in value])

    return queryset


def _validate_branch_overrides(
    value: Sequence[Mapping[str, str]],
) -> Sequence[Mapping[str, str]]:
    if not value:
        return value
    seen: set[tuple[str, str]] = set()
    for override in value:
        key = (override["tag_name"], override["tag_value"])
        if key in seen:
            raise serializers.ValidationError(
                f"Duplicate branch override for tag {key[0]}={key[1]}"
            )
        seen.add(key)
    return value


BRANCH_OVERRIDES_DEPRECATION = DeprecatedField(
    "Tag-based branch overrides are deprecated.",
    replacement=None,
    no_replacement_reason=(
        "Tag-based branch overrides don't work with agent-based autofix, so the feature is "
        "being removed."
    ),
)


class BranchOverrideSerializer(CamelSnakeSerializer[dict[str, Any]]):
    tag_name = serializers.CharField(required=True, help_text="Event tag key to match.")
    tag_value = serializers.CharField(required=True, help_text="Event tag value to match.")
    branch_name = serializers.CharField(
        required=True,
        help_text="The repository branch Seer uses for issues whose events have this tag value.",
    )


@sentry_schema_serializer(deprecate={"branch_overrides": BRANCH_OVERRIDES_DEPRECATION})
class SeerProjectRepoUpdateSerializer(CamelSnakeSerializer[dict[str, Any]]):
    branch_name = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Override the default branch for this repository.",
    )
    instructions = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Instructions Seer should follow when working with this repository.",
    )
    branch_overrides = BranchOverrideSerializer(
        many=True,
        required=False,
        allow_null=False,
        help_text="Deprecated. Branch overrides selected by matching tags.",
    )

    def validate_branch_overrides(
        self, value: Sequence[Mapping[str, str]]
    ) -> Sequence[Mapping[str, str]]:
        return _validate_branch_overrides(value)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if not data:
            raise serializers.ValidationError("At least one field must be provided.")
        return data


@sentry_schema_serializer(deprecate={"branch_overrides": BRANCH_OVERRIDES_DEPRECATION})
class SeerProjectRepoCreateSerializer(CamelSnakeSerializer[dict[str, Any]]):
    repository_id = serializers.IntegerField(
        required=True, help_text="The ID of an active, supported repository in the organization."
    )
    branch_name = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="The branch Seer works from in this repository. Leave empty to use the repository's default branch.",
    )
    instructions = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Extra context Seer should use when working with this repository.",
    )
    branch_overrides = BranchOverrideSerializer(
        many=True,
        required=False,
        allow_null=False,
        help_text="Deprecated. Branch overrides selected by matching tags.",
    )

    def validate_branch_overrides(
        self, value: Sequence[Mapping[str, str]]
    ) -> Sequence[Mapping[str, str]]:
        return _validate_branch_overrides(value)


class SeerProjectReposBulkSerializer(CamelSnakeSerializer[dict[str, Any]]):
    repos = SeerProjectRepoCreateSerializer(
        many=True,
        required=True,
        allow_empty=True,
        help_text="Repositories to link and configure for Seer in this project.",
    )

    def validate_repos(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        repo_ids = [r["repository_id"] for r in value]
        if len(repo_ids) != len(set(repo_ids)):
            raise serializers.ValidationError("Duplicate repository IDs are not allowed.")
        return value


@cell_silo_endpoint
class ProjectSeerRepoEndpoint(ProjectEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
        "DELETE": ApiPublishStatus.EXPERIMENTAL,
    }

    def get(self, request: Request, project: Project, repo_id: int) -> Response:
        project_repos_qs = (
            get_token_based_billing_project_repos(project.organization, [project.id])
            if features.has("organizations:token-billed-seer-enabled", project.organization)
            else _get_seat_based_billing_project_repos(project)
        )
        project_repo = project_repos_qs.filter(repository_id=repo_id).first()  # noqa: S035
        if project_repo is None:
            return Response(status=404)

        return Response(_serialize_project_repo(project_repo, get_seer_project_repo(project_repo)))

    def put(self, request: Request, project: Project, repo_id: int) -> Response:
        serializer = SeerProjectRepoUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        data = serializer.validated_data

        seer_project_repo: SeerProjectRepository | None
        with transaction.atomic(router.db_for_write(SeerProjectRepository)):
            if features.has("organizations:token-billed-seer-enabled", project.organization):
                project_repo = (
                    get_token_based_billing_project_repos(project.organization, [project.id])
                    .filter(repository_id=repo_id)
                    .first()
                )
                if project_repo is None:
                    return Response(status=404)

                seer_project_repo, _ = (
                    SeerProjectRepository.objects.select_for_update().get_or_create(
                        project_repository=project_repo
                    )
                )
            else:
                seer_project_repo = (
                    _get_seat_based_billing_seer_project_repos(project)
                    .select_for_update()
                    .filter(project_repository__repository_id=repo_id)
                    .first()
                )
                if seer_project_repo is None:
                    return Response(status=404)
                project_repo = seer_project_repo.project_repository

            update_seer_project_repo(seer_project_repo, data)

        return Response(_serialize_project_repo(project_repo, seer_project_repo))

    def delete(self, request: Request, project: Project, repo_id: int) -> Response:
        if features.has("organizations:token-billed-seer-enabled", project.organization):
            # Under token-based billing Seer uses every linked project repo,
            # so there's nothing to remove.
            return Response({"detail": "Repositories can't be removed from Seer."}, status=400)

        with transaction.atomic(router.db_for_write(SeerProjectRepository)):
            deleted_count, _ = (
                _get_seat_based_billing_seer_project_repos(project)
                .filter(project_repository__repository_id=repo_id)
                .delete()
            )

        if deleted_count == 0:
            return Response(status=404)

        return Response(status=204)


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ProjectSeerReposEndpoint(ProjectEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "POST": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="listProjectSeerRepositories",
        summary="List Repositories Configured for Seer",
        description="List repositories connected to Seer for the project.",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            OpenApiParameter(
                "query",
                type=str,
                description=(
                    "Filter repositories using Sentry search syntax. `name` supports substring "
                    "matching and is also the free-text key. `provider` supports `=`, `!=`, `IN`, "
                    "and `NOT IN` operators, and matches with or without the `integrations:` prefix."
                ),
            ),
            OpenApiParameter(
                "sortBy",
                type=str,
                enum=["name", "-name", "provider", "-provider"],
                description="Sort by repository name or provider. Defaults to `name`.",
            ),
            CursorQueryParam,
            OpenApiParameter(
                "per_page", type=int, description="The maximum number of results per page."
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ProjectSeerRepositoriesResponse", list[ProjectRepoResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, project: Project
    ) -> Response[list[ProjectRepoResponse]] | Response[DetailResponse]:
        queryset = (
            get_token_based_billing_project_repos(project.organization, [project.id])
            if features.has("organizations:token-billed-seer-enabled", project.organization)
            else _get_seat_based_billing_project_repos(project)
        ).annotate(
            provider_normalized=Replace("repository__provider", Value("integrations:"), Value(""))
        )
        if get_client_kind(request) == ClientKind.SEER:
            queryset = queryset.filter(repository__integration_id__isnull=False)

        search_query = request.GET.get("query", "")
        if search_query:
            try:
                filters = parse_search_query(search_query)
                queryset = _apply_search_filters(queryset, filters)
            except (InvalidSearchQuery, ValueError):
                return Response({"detail": "Invalid search query"}, status=400)

        sort_by = request.GET.get("sortBy", "name")
        order_by = SORT_FIELDS_MAPPING.get(sort_by)
        if order_by is None:
            return Response({"detail": f"Invalid sortBy: {sort_by}"}, status=400)

        response = self.paginate(
            request=request,
            queryset=queryset,
            order_by=order_by,
            on_results=lambda results: [
                _serialize_project_repo(r, get_seer_project_repo(r)) for r in results
            ],
            paginator_cls=OffsetPaginator,
        )
        return mark_no_scm_integration(request, response, project.organization)

    @extend_schema(
        operation_id="addProjectSeerRepositories",
        summary="Add Repositories to Seer for a Project",
        description=(
            "Add the specified repositories to Seer without removing other repositories. "
            "At least one repository is required. Re-submitting a repository replaces its "
            "branchName, instructions, and branchOverrides; omitted values are cleared."
        ),
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request=SeerProjectReposBulkSerializer,
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, project: Project
    ) -> Response[None] | Response[DetailResponse] | Response[ValidationErrorResponse]:
        serializer = SeerProjectReposBulkSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        repos_data = serializer.validated_data["repos"]
        if not repos_data:
            return Response({"detail": "repos must not be empty."}, status=400)

        try:
            _validate_repo_ids(project, [d["repository_id"] for d in repos_data])
        except ValueError as e:
            return Response({"detail": f"Invalid repository IDs: {e.args[0]}"}, status=400)

        add_seer_project_repos(project, repos_data)

        return Response(status=204)

    @extend_schema(
        operation_id="replaceProjectSeerRepositories",
        summary="Replace Repositories Configured for Seer",
        description=(
            "Replace the project's active Seer repository configurations with the submitted "
            "repositories. An empty `repos` list removes all active Seer repository "
            "configurations. Inactive repository configurations are retained and become "
            "available again if the repositories are reactivated."
        ),
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request=SeerProjectReposBulkSerializer,
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def put(
        self, request: Request, project: Project
    ) -> Response[None] | Response[DetailResponse] | Response[ValidationErrorResponse]:
        serializer = SeerProjectReposBulkSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        repos_data = serializer.validated_data["repos"]

        if repos_data:
            try:
                _validate_repo_ids(project, [d["repository_id"] for d in repos_data])
            except ValueError as e:
                return Response({"detail": f"Invalid repository IDs: {e.args[0]}"}, status=400)

        if features.has("organizations:token-billed-seer-enabled", project.organization):
            # Every linked repo is a Seer repo, so leaving one out shouldn't drop its config.
            add_seer_project_repos(project, repos_data)
            audit_event = "SEER_PROJECT_REPOSITORIES_UPDATE"
        else:
            replace_all_seer_project_repos(project, repos_data)
            audit_event = "SEER_PROJECT_REPOSITORIES_REPLACE"

        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=project.id,
            event=audit_log.get_event_id(audit_event),
            data={
                "project_id": project.id,
                "project_slug": project.slug,
                "repos": repos_data,
            },
        )

        return Response(status=204)
