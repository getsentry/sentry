from typing import Any, cast

from django.db import router, transaction
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationEndpoint,
    OrganizationIntegrationsLoosePermission,
)
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework.base import (
    CamelSnakeModelSerializer,
    camel_to_snake_case,
    convert_dict_key_case,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.integrations.api.serializers.models.repository_project_path_config import (
    RepositoryProjectPathConfigSerializerResponse,
)
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcOrganizationIntegration
from sentry.integrations.source_code_management.path import normalize_repository_source_root
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.models.repository import Repository

INVALID_SOURCE_ROOT_ERROR_MESSAGE = "Source root cannot point outside the repository"


def validate_source_root(path: str) -> None:
    if "\x00" in path:
        return

    if normalize_repository_source_root(path) is None:
        raise serializers.ValidationError(_(INVALID_SOURCE_ROOT_ERROR_MESSAGE))


def gen_path_regex_field(
    *, validate_source: bool = False, help_text: str | None = None
) -> serializers.RegexField:
    return serializers.RegexField(
        r"^[^\s'\"]+$",  # may need to add more characters to prevent in the future
        required=True,
        allow_blank=True,
        help_text=help_text,
        validators=[validate_source_root] if validate_source else [],
        error_messages={"invalid": _("Path may not contain spaces or quotations")},
    )


BRANCH_NAME_ERROR_MESSAGE = "Branch name may only have letters, numbers, underscores, forward slashes, dashes, and periods. Branch name may not start or end with a forward slash."


class RepositoryProjectPathConfigSerializer(CamelSnakeModelSerializer[RepositoryProjectPathConfig]):
    repository_id = serializers.IntegerField(
        required=True, help_text="The ID of a repository belonging to the installed integration."
    )
    project_id = serializers.IntegerField(
        required=True, help_text="The ID of the project to associate with the code mapping."
    )
    stack_root = gen_path_regex_field(
        help_text="The path prefix to replace in stack trace filenames."
    )
    source_root = gen_path_regex_field(
        validate_source=True,
        help_text="The repository path prefix to substitute for the stack trace prefix.",
    )
    default_branch = serializers.RegexField(
        r"^(^(?![\/]))([\w\.\/-]+)(?<![\/])$",
        required=False,  # Validated in validate_default_branch based on integration type
        allow_blank=True,  # Perforce allows empty streams
        help_text="The default branch to use when resolving source files. May be empty for Perforce.",
        error_messages={"invalid": _(BRANCH_NAME_ERROR_MESSAGE)},
    )
    instance: RepositoryProjectPathConfig | None

    class Meta:
        model = RepositoryProjectPathConfig
        fields = [
            "repository_id",
            "project_id",
            "stack_root",
            "source_root",
            "default_branch",
        ]
        extra_kwargs: dict[str, Any] = {}

    @property
    def org_integration(self) -> RpcOrganizationIntegration:
        return self.context["organization_integration"]

    @property
    def organization(self) -> Organization:
        return self.context["organization"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # The uniqueness constraint is on (project_repository, stack_root,
        # source_root), so the same prefixes may exist for the same project
        # in different repositories (automatic code mapping creation
        # produces exactly that). Scope the duplicate check to the
        # repository as well, otherwise those mappings block each other's
        # edits (e.g. changing only the default branch).
        query = RepositoryProjectPathConfig.objects.filter(
            project_repository__project_id=cast("str | int", attrs.get("project_id")),
            project_repository__repository_id=cast(
                "str | int", attrs.get("repository_id")
            ),
            stack_root=attrs.get("stack_root"),
            source_root=attrs.get("source_root"),
        )
        if self.instance:
            query = query.exclude(id=self.instance.id)
        if query.exists():
            raise serializers.ValidationError(
                "Code path config already exists with this project, repository, "
                "stack trace root, and source root"
            )
        return attrs

    def validate_repository_id(self, repository_id: int) -> int:
        # validate repo exists on this org
        repo_query = Repository.objects.filter(
            id=repository_id, organization_id=self.organization.id
        )
        # validate that repo exists on integration
        repo_query = repo_query.filter(
            integration_id=self.org_integration.integration_id,
        )
        if not repo_query.exists():
            raise serializers.ValidationError("Repository does not exist")
        return repository_id

    def validate_project_id(self, project_id: int) -> int:
        # validate project exists on this org
        project_query = Project.objects.filter(id=project_id, organization_id=self.organization.id)
        if not project_query.exists():
            raise serializers.ValidationError("Project does not exist")
        return project_id

    def validate_default_branch(self, default_branch: str | None) -> str | None:
        # Get the integration to check if it's Perforce
        integration = integration_service.get_integration(
            integration_id=self.org_integration.integration_id,
            using_replica=options.get("integration_service.get_integration.using_replica"),
        )

        # For Perforce, allow empty branch (streams are part of depot path)
        # For other integrations, branch is required
        if (
            not default_branch
            and integration
            and integration.provider != IntegrationProviderSlug.PERFORCE
        ):
            raise serializers.ValidationError("This field is required.")

        return default_branch

    def create(self, validated_data: dict[str, Any]) -> RepositoryProjectPathConfig:
        with transaction.atomic(using=router.db_for_write(RepositoryProjectPathConfig)):
            project_repo, _ = ProjectRepository.objects.get_or_create_with_source(
                project_id=validated_data.pop("project_id"),
                repository_id=validated_data.pop("repository_id"),
                source=ProjectRepositorySource.MANUAL,
            )
            return RepositoryProjectPathConfig.objects.create(
                organization_integration_id=self.org_integration.id,
                organization_id=self.context["organization"].id,
                integration_id=self.context["organization_integration"].integration_id,
                project_repository=project_repo,
                **validated_data,
            )

    def update(
        self, instance: RepositoryProjectPathConfig, validated_data: dict[str, Any]
    ) -> RepositoryProjectPathConfig:
        if "id" in validated_data:
            validated_data.pop("id")
        if self.instance:
            with transaction.atomic(using=router.db_for_write(RepositoryProjectPathConfig)):
                project_repo, _ = ProjectRepository.objects.get_or_create_with_source(
                    project_id=validated_data.pop(
                        "project_id", self.instance.project_repository.project_id
                    ),
                    repository_id=validated_data.pop(
                        "repository_id", self.instance.project_repository.repository_id
                    ),
                    source=ProjectRepositorySource.MANUAL,
                )
                self.instance.project_repository = project_repo
                for key, value in validated_data.items():
                    setattr(self.instance, key, value)
                self.instance.save()
        return cast(RepositoryProjectPathConfig, self.instance)


class CreateOrganizationCodeMappingRequestSerializer(RepositoryProjectPathConfigSerializer):
    integration_id = serializers.IntegerField(
        help_text="The ID of the installed integration that provides the repository."
    )

    class Meta(RepositoryProjectPathConfigSerializer.Meta):
        fields = [*RepositoryProjectPathConfigSerializer.Meta.fields, "integration_id"]


class OrganizationIntegrationMixin:
    def get_organization_integration(
        self, organization: Organization, integration_id: object
    ) -> RpcOrganizationIntegration:
        org_integration = integration_service.get_organization_integration(
            integration_id=integration_id, organization_id=organization.id
        )
        if not org_integration:
            raise Http404
        return org_integration

    def get_project(self, organization: Organization, project_id: int | str) -> Project:
        try:
            return Project.objects.get(organization=organization, id=project_id)

        except Project.DoesNotExist:
            raise Http404


@extend_schema(tags=["Integrations"])
@cell_silo_endpoint
class OrganizationCodeMappingsEndpoint(OrganizationEndpoint, OrganizationIntegrationMixin):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    project_scope = {"GET": "org-metadata"}
    idempotent_methods = frozenset()
    permission_classes = (OrganizationIntegrationsLoosePermission,)

    @extend_schema(
        operation_id="listOrganizationCodeMappings",
        summary="List an Organization's Code Mappings",
        description="Return repository path mappings for projects the user can access.",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                "integrationId",
                type=str,
                description="Filter mappings to a specific installed integration.",
            ),
            OpenApiParameter(
                "project",
                type=str,
                many=True,
                description=(
                    "Filter by project ID or slug. Pass `-1` to include all projects the user can access. "
                    "When omitted, mappings include all projects the user can access."
                ),
            ),
            CursorQueryParam,
            OpenApiParameter(
                "per_page",
                type=int,
                description="The maximum number of mappings to return per page.",
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListOrganizationCodeMappingsResponse",
                list[RepositoryProjectPathConfigSerializerResponse],
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[RepositoryProjectPathConfigSerializerResponse]]:
        """
        Get the list of repository project path configs

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          team should be created for.
        :qparam int integrationId: the optional integration id.
        :qparam string project: Optional project ID or slug. Pass "-1" or omit to include all projects the user can access.
        :qparam int per_page: Pagination size.
        :qparam string cursor: Pagination cursor.
        :auth: required
        """

        integration_id = request.GET.get("integrationId")

        # When no explicit project IDs are in the request, include all projects the user can
        # access so open team membership is respected. When explicit IDs are present, get_projects
        # already uses has_project_access and validates the requested projects.
        has_explicit_projects = bool(request.GET.getlist("project"))
        projects = self.get_projects(
            request, organization, include_all_accessible=not has_explicit_projects
        )
        queryset = RepositoryProjectPathConfig.objects.filter(
            project_repository__project__in=projects
        ).select_related(
            "project_repository__project",
            "project_repository__repository",
        )

        if integration_id:
            # get_organization_integration will raise a 404 if no org_integration is found
            org_integration = self.get_organization_integration(organization, integration_id)
            queryset = queryset.filter(organization_integration_id=org_integration.id)

        return self.paginate(
            request=request,
            queryset=queryset,
            on_results=lambda x: serialize(x, request.user),
            paginator_cls=OffsetPaginator,
        )

    @extend_schema(
        operation_id="createOrganizationCodeMapping",
        summary="Create an Organization Code Mapping",
        description="Create a repository path mapping for a project and installed integration.",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=CreateOrganizationCodeMappingRequestSerializer,
        responses={
            201: inline_sentry_response_serializer(
                "OrganizationCodeMappingResponse", RepositoryProjectPathConfigSerializerResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[RepositoryProjectPathConfigSerializerResponse]:
        """
        Create a new repository project path config
        ``````````````````

        :pparam string organization_id_or_slug: the id or slug of the organization the
                                          team should be created for.
        :param int repositoryId:
        :param int projectId:
        :param string stackRoot:
        :param string sourceRoot:
        :param string defaultBranch:
        :param int required integrationId:
        :auth: required
        """
        # Normalize keys the way the serializer does first, so the snake_case body the schema
        # documents reaches these reads as the camelCase one does.
        data = convert_dict_key_case(request.data, camel_to_snake_case)
        integration_id = data.get("integration_id")

        if not integration_id:
            return self.respond("Missing param: integrationId", status=status.HTTP_400_BAD_REQUEST)

        try:
            project = Project.objects.get(id=data["project_id"])
        except ValueError as exc:
            if "invalid literal for int() with base 10" in str(exc):
                return self.respond(
                    "Invalid projectId param. Expected an integer.",
                    status=status.HTTP_400_BAD_REQUEST,
                )
            else:
                raise
        except (Project.DoesNotExist, KeyError):
            return self.respond("Could not find project", status=status.HTTP_404_NOT_FOUND)

        if not request.access.has_project_access(project):
            return self.respond(status=status.HTTP_403_FORBIDDEN)

        try:
            # We expect there to exist an org_integration
            org_integration = self.get_organization_integration(organization, integration_id)
        except Http404:
            # Human friendly error response.
            return self.respond(
                "Could not find this integration installed on your organization",
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = RepositoryProjectPathConfigSerializer(
            context={"organization": organization, "organization_integration": org_integration},
            data=request.data,
        )
        if serializer.is_valid():
            repository_project_path_config = serializer.save()
            return self.respond(
                serialize(repository_project_path_config, request.user),
                status=status.HTTP_201_CREATED,
            )

        return self.respond(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
