import logging

from django.db import router, transaction
from django.db.models import F
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationReleasesBaseEndpoint
from sentry.api.exceptions import ParameterValidationError, ResourceDoesNotExist
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import DeploySerializer as DeployModelSerializer
from sentry.api.serializers.models.deploy import DeploySerializerResponse
from sentry.api.serializers.rest_framework.project import ProjectField
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, ReleaseParams
from sentry.apidocs.response_types import ValidationErrorResponse, as_validation_errors
from sentry.auth.principal import acting_user_id, has_user
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.signals import deploy_created

logger = logging.getLogger(__name__)


class DeployResponseSerializer(serializers.Serializer):
    """Serializer for Deploy response objects"""

    id = serializers.CharField(help_text="The ID of the deploy")
    environment = serializers.CharField(help_text="The environment name")
    dateStarted = serializers.DateTimeField(
        allow_null=True, help_text="An optional date that indicates when the deploy started"
    )
    dateFinished = serializers.DateTimeField(
        help_text="An optional date that indicates when the deploy ended"
    )
    name = serializers.CharField(allow_null=True, help_text="The optional name of the deploy")
    url = serializers.URLField(
        allow_null=True, help_text="The optional URL that points to the deploy"
    )


class DeploySerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="The optional name of the deploy",
    )
    environment = serializers.CharField(
        max_length=64, help_text="The environment you're deploying to"
    )
    url = serializers.URLField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="The optional URL that points to the deploy",
    )
    dateStarted = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="An optional date that indicates when the deploy started",
    )
    dateFinished = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="An optional date that indicates when the deploy ended. If not provided, the current time is used.",
    )
    projects = serializers.ListField(
        child=ProjectField(
            scope=("project:read", "project:releases", "release:write"), id_allowed=True
        ),
        required=False,
        allow_empty=False,
        help_text="The optional list of project slugs to create a deploy within. If not provided, deploys are created for all of the release's projects.",
    )

    def validate_environment(self, value: str) -> str:
        if not Environment.is_valid_name(value):
            raise serializers.ValidationError("Invalid value for environment")
        return value


def create_deploy(
    organization: Organization,
    release: Release,
    serializer: DeploySerializer,
    user_agent: str | None = None,
) -> Deploy:
    result = serializer.validated_data
    release_projects = list(release.projects.all())
    # A request can name the same project twice.
    projects = list(dict.fromkeys(result.get("projects", release_projects)))
    invalid_projects = {project.slug for project in projects} - {
        project.slug for project in release_projects
    }
    if len(invalid_projects) > 0:
        raise ParameterValidationError(
            f"Invalid projects ({', '.join(invalid_projects)}) for release {release.version}"
        )

    env = Environment.objects.get_or_create(
        name=result["environment"], organization_id=organization.id
    )[0]
    for project in projects:
        env.add_project(project)

    # A deploy that the release doesn't know about can't be repaired by a retry:
    # the client either finds it and stops, or creates a second one.
    with transaction.atomic(router.db_for_write(Deploy)):
        deploy = Deploy.objects.create(
            organization_id=organization.id,
            release=release,
            environment_id=env.id,
            date_finished=result.get("dateFinished") or timezone.now(),
            date_started=result.get("dateStarted"),
            name=result.get("name"),
            url=result.get("url"),
            user_agent=user_agent,
        )

        # XXX(dcramer): this has a race for most recent deploy, but
        # should be unlikely to hit in the real world
        Release.objects.filter(id=release.id).update(
            total_deploys=F("total_deploys") + 1,
            last_deploy_id=deploy.id,
        )

        # One statement for all projects: a savepoint per project would add up in
        # this transaction, and a release can have any number of them.
        ReleaseProjectEnvironment.objects.bulk_create(
            [
                ReleaseProjectEnvironment(
                    release=release,
                    environment=env,
                    project=project,
                    last_deploy_id=deploy.id,
                )
                for project in projects
            ],
            update_conflicts=True,
            unique_fields=["project", "release", "environment"],
            update_fields=["last_deploy_id"],
        )

    deploy_created.send_robust(deploy=deploy, sender=create_deploy)
    Deploy.notify_if_ready(deploy.id)

    return deploy


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class ReleaseDeploysEndpoint(OrganizationReleasesBaseEndpoint):
    owner = ApiOwner.COMMUNITY
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="listOrganizationReleaseDeploys",
        summary="List a Release's Deploys",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReleaseParams.VERSION, CursorQueryParam],
        responses={200: DeployResponseSerializer(many=True)},
    )
    def get(
        self, request: Request, organization: Organization, version: str
    ) -> Response[list[DeploySerializerResponse]]:
        """
        Returns a list of deploys based on the organization, version, and project.
        """
        try:
            release = Release.objects.get(version=version, organization=organization)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(request, organization, release):
            raise ResourceDoesNotExist

        release_project_envs = ReleaseProjectEnvironment.objects.select_related("release").filter(
            release__organization_id=organization.id,
            release__version=version,
        )

        projects = self.get_projects(request, organization)
        project_id = [p.id for p in projects]

        if project_id:
            release_project_envs = release_project_envs.filter(project_id__in=project_id)

        deploy_ids = release_project_envs.values_list("last_deploy_id", flat=True)
        queryset = Deploy.objects.filter(id__in=deploy_ids)

        return self.paginate(
            request=request,
            paginator_cls=OffsetPaginator,
            queryset=queryset,
            order_by="-date_finished",
            on_results=lambda x: serialize(x, request.user),
        )

    @extend_schema(
        operation_id="createOrganizationReleaseDeploy",
        summary="Create a Deploy",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReleaseParams.VERSION],
        request=DeploySerializer,
        responses={201: DeployResponseSerializer, 400: RESPONSE_BAD_REQUEST},
    )
    def post(
        self, request: Request, organization: Organization, version: str
    ) -> Response[DeploySerializerResponse] | Response[ValidationErrorResponse]:
        """
        Create a deploy for a given release.
        """
        logging_info = {
            "org_slug": organization.slug,
            "org_id": organization.id,
            "version": version,
        }

        try:
            release = Release.objects.get(version=version, organization=organization)
        except Release.DoesNotExist:
            logger.info(
                "create_release_deploy.release_not_found",
                extra=logging_info,
            )
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            if has_user(request.user):
                auth = f"user.id: {acting_user_id(request.user)}"
            elif request.auth is not None:
                auth = f"auth.entity_id: {request.auth.entity_id}"
            else:
                auth = None
            if auth is not None:
                logging_info.update({"auth": auth})
                logger.info(
                    "create_release_deploy.no_release_permission",
                    extra=logging_info,
                )
            raise ResourceDoesNotExist

        serializer = DeploySerializer(
            data=request.data, context={"organization": organization, "access": request.access}
        )

        if serializer.is_valid():
            deploy = create_deploy(
                organization,
                release,
                serializer,
                user_agent=request.META.get("HTTP_USER_AGENT", "")[:256],
            )
            return Response(serialize(deploy, request.user, DeployModelSerializer()), status=201)

        return Response(as_validation_errors(serializer), status=400)
