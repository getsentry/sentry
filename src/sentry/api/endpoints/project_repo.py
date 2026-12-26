from typing import Any, TypedDict

from django.db import router, transaction
from django.db.models import Count
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission, ProjectSettingPermission
from sentry.api.client_kind import ClientKind, get_client_kind
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.project_repository import (
    ProjectRepositorySerializer,
    ProjectRepositorySerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_CONFLICT,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ObjectStatus
from sentry.integrations.models.repository_project_path_config import (
    RepositoryProjectPathConfig,
)
from sentry.models.project import Project
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.models.repository import Repository
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.scm_connect import mark_no_scm_integration


class _ProjectRepoLinkResponse(TypedDict):
    id: str
    projectId: str
    repositoryId: str
    source: str
    created: bool


_SOURCE_BY_LABEL = {source.label: source for source in ProjectRepositorySource}


class ProjectRepoLinkRequestSerializer(serializers.Serializer[ProjectRepository]):
    repositoryId = serializers.IntegerField(
        required=True, help_text="The ID of the repository to link."
    )

    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = super().get_fields()
        # Added here, not as a class attribute: that would shadow `Field.source`.
        fields["source"] = serializers.ChoiceField(
            choices=[
                ProjectRepositorySource.SCM_ONBOARDING.label,
                ProjectRepositorySource.CLI.label,
            ],
            default=ProjectRepositorySource.SCM_ONBOARDING.label,
            help_text=(
                "How the link was found: `scm_onboarding` (default) or `cli`, for the "
                "Sentry CLI. An existing link keeps its source unless this one is stronger."
            ),
        )
        return fields

    @property
    def project(self) -> Project:
        return self.context["project"]

    def validate_repositoryId(self, value: int) -> int:
        if not Repository.objects.filter(
            id=value,
            organization_id=self.project.organization_id,
            status=ObjectStatus.ACTIVE,
        ).exists():
            raise serializers.ValidationError("Repository not found.")
        return value

    def create(self, validated_data: dict[str, Any]) -> ProjectRepository:
        project_repo, created = ProjectRepository.objects.get_or_create_with_source(
            project_id=self.project.id,
            repository_id=validated_data["repositoryId"],
            source=_SOURCE_BY_LABEL[validated_data["source"]],
        )
        self._created = created
        return project_repo


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ProjectRepoEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset({"POST"})
    permission_classes = (ProjectPermission,)

    @extend_schema(
        operation_id="listProjectRepositories",
        summary="List Repositories Linked to a Project",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            OpenApiParameter(
                name="includeMappingCount",
                location="query",
                required=False,
                type=str,
                description=(
                    "When set to `1`, each row includes a `mappingCount` field "
                    "with the number of code path mappings for that repository. "
                    "Omitted by default to keep the response lightweight."
                ),
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ProjectRepoListResponse",
                list[ProjectRepositorySerializerResponse],
            ),
        },
    )
    def get(
        self, request: Request, project: Project
    ) -> Response[list[ProjectRepositorySerializerResponse]]:
        """
        List all repositories linked to a project.

        Pass `?includeMappingCount=1` to include the number of code path mappings
        per repository. Omitting it keeps the query cheaper for callers that
        only need the list of connections.
        """
        include_mapping_count = request.GET.get("includeMappingCount") == "1"

        qs = (
            ProjectRepository.objects.filter(
                project=project,
                repository__status=ObjectStatus.ACTIVE,
            )
            .select_related("repository")
            .order_by("repository__name", "id")
        )
        if get_client_kind(request) == ClientKind.SEER:
            qs = qs.filter(repository__integration_id__isnull=False)

        if include_mapping_count:
            qs = qs.annotate(mapping_count=Count("repositoryprojectpathconfig"))

        response = self.paginate(
            request=request,
            queryset=qs,
            paginator_cls=OffsetPaginator,
            on_results=lambda items: serialize(
                items,
                request.user,
                ProjectRepositorySerializer(include_mapping_count=include_mapping_count),
            ),
        )
        return mark_no_scm_integration(request, response, project.organization)

    @extend_schema(
        operation_id="linkProjectRepository",
        summary="Link a Repository to a Project",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
        ],
        request=ProjectRepoLinkRequestSerializer,
        responses={
            201: inline_serializer(
                "ProjectRepoLinkResponse",
                fields={
                    "id": serializers.CharField(
                        help_text="ID of the link between the project and the repository."
                    ),
                    "projectId": serializers.CharField(help_text="ID of the project."),
                    "repositoryId": serializers.CharField(help_text="ID of the repository."),
                    "source": serializers.CharField(
                        help_text="How the link was made: manual, scm_onboarding, auto_event, auto_name_match, seer_preference or cli."
                    ),
                    "created": serializers.BooleanField(
                        help_text="Whether the request created the link. False when it already existed."
                    ),
                },
            ),
            400: RESPONSE_BAD_REQUEST,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, project: Project
    ) -> (
        Response[_ProjectRepoLinkResponse]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Link a repository to a project. The repository must already exist
        in the organization (connected via a VCS integration). Idempotent:
        returns 200 if the link already exists, 201 if created.
        """
        serializer = ProjectRepoLinkRequestSerializer(
            data=request.data, context={"project": project}
        )
        if not serializer.is_valid():
            errors = serializer.errors
            repo_errors = errors.get("repositoryId", [])
            if any("not found" in str(e).lower() for e in repo_errors):
                return Response(
                    {"detail": repo_errors[0]},
                    status=status.HTTP_404_NOT_FOUND,
                )
            return Response(as_validation_errors(serializer), status=status.HTTP_400_BAD_REQUEST)

        project_repo = serializer.save()
        created = serializer._created

        body: _ProjectRepoLinkResponse = {
            "id": str(project_repo.id),
            "projectId": str(project.id),
            "repositoryId": str(project_repo.repository_id),
            "source": project_repo.get_source_display(),
            "created": created,
        }
        return Response(
            body,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ProjectRepoDetailsEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset()
    # Whoever can link a repository (`project:write`) can also undo it.
    permission_classes = (ProjectSettingPermission,)

    @extend_schema(
        operation_id="unlinkProjectRepository",
        summary="Unlink a Repository from a Project",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            OpenApiParameter(
                name="repo_id",
                location="path",
                required=True,
                type=int,
                description="The ID of the linked repository.",
            ),
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: RESPONSE_CONFLICT,
        },
    )
    def delete(
        self, request: Request, project: Project, repo_id: int
    ) -> Response[None] | Response[DetailResponse]:
        """
        Remove the link between a project and a repository. The repository stays
        in the organization.

        Returns 409 when the link is in use: when it has code mappings or Seer
        settings, which would be deleted with it.
        """
        with transaction.atomic(router.db_for_write(ProjectRepository)):
            # The lock keeps a code mapping or Seer settings from being added
            # between the checks and the delete, which would cascade to them.
            try:
                project_repo = ProjectRepository.objects.select_for_update().get(
                    project_id=project.id, repository_id=repo_id
                )
            except ProjectRepository.DoesNotExist:
                return Response(
                    {"detail": "The repository is not linked to this project."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if RepositoryProjectPathConfig.objects.filter(project_repository=project_repo).exists():
                return Response(
                    {"detail": "The link has code mappings. Delete them first."},
                    status=status.HTTP_409_CONFLICT,
                )
            if SeerProjectRepository.objects.filter(project_repository=project_repo).exists():
                return Response(
                    {"detail": "Seer has settings for this repository in the project."},
                    status=status.HTTP_409_CONFLICT,
                )
            project_repo.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)
