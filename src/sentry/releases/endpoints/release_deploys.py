import logging
from datetime import datetime
from typing import Annotated

import msgspec
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.db.models import F
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_serializer
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationReleasesBaseEndpoint
from sentry.api.exceptions import ParameterValidationError, ResourceDoesNotExist
from sentry.api.helpers.projects import (
    ProjectResolutionError,
    resolve_projects_by_identifiers,
)
from sentry.api.inputs import InputValidationError, parse_input
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import DeploySerializer as DeployModelSerializer
from sentry.api.serializers.models.deploy import DeploySerializerResponse
from sentry.api.serializers.rest_framework.project import ProjectField
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, ReleaseParams
from sentry.apidocs.response_types import ValidationErrorResponse
from sentry.auth.principal import acting_user_id, has_user
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.project import Project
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


# TODO: remove once getsentry passes a DeployInput to create_deploy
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


@extend_schema_serializer(component_name="Deploy")
class DeployInput(msgspec.Struct, rename="camel"):
    environment: Annotated[str, msgspec.Meta(description="The environment you're deploying to")]
    name: Annotated[str | None, msgspec.Meta(description="The optional name of the deploy")] = None
    url: Annotated[
        str | None, msgspec.Meta(description="The optional URL that points to the deploy")
    ] = None
    date_started: Annotated[
        datetime | None,
        msgspec.Meta(description="An optional date that indicates when the deploy started"),
    ] = None
    date_finished: Annotated[
        datetime | None,
        msgspec.Meta(
            description="An optional date that indicates when the deploy ended. If not provided, the current time is used."
        ),
    ] = None
    projects: Annotated[
        list[int | str] | msgspec.UnsetType,
        msgspec.Meta(
            description="The optional list of project slugs to create a deploy within. If not provided, deploys are created for all of the release's projects."
        ),
    ] = msgspec.UNSET


def parse_deploy_input(data: object) -> DeployInput:
    payload = parse_input(data, DeployInput)
    errors: dict[str, list[str]] = {}
    environment = payload.environment.strip()
    if not environment:
        errors["environment"] = ["This field may not be blank."]
    elif len(environment) > 64:
        errors["environment"] = ["Ensure this field has no more than 64 characters."]
    elif not Environment.is_valid_name(environment):
        errors["environment"] = ["Invalid value for environment"]
    name = payload.name.strip() if isinstance(payload.name, str) else payload.name
    if name is not None and len(name) > 64:
        errors["name"] = ["Ensure this field has no more than 64 characters."]
    url = payload.url.strip() if isinstance(payload.url, str) else payload.url
    if url not in (None, ""):
        try:
            URLValidator()(url)
        except DjangoValidationError:
            errors["url"] = ["Enter a valid URL."]
    if errors:
        raise InputValidationError(errors)
    payload.environment = environment
    payload.name = name
    payload.url = url
    return payload


def create_deploy(
    organization: Organization,
    release: Release,
    payload: DeployInput | DeploySerializer,
    projects: list[Project] | None = None,
    user_agent: str | None = None,
) -> Deploy:
    if isinstance(payload, DeploySerializer):
        result = payload.validated_data
        projects = result.get("projects")
        payload = DeployInput(
            environment=result["environment"],
            name=result.get("name"),
            url=result.get("url"),
            date_started=result.get("dateStarted"),
            date_finished=result.get("dateFinished"),
        )
    release_projects = list(release.projects.all())
    if projects is None:
        projects = release_projects
    invalid_projects = {project.slug for project in projects} - {
        project.slug for project in release_projects
    }
    if len(invalid_projects) > 0:
        raise ParameterValidationError(
            f"Invalid projects ({', '.join(invalid_projects)}) for release {release.version}"
        )

    env = Environment.objects.get_or_create(
        name=payload.environment, organization_id=organization.id
    )[0]
    for project in projects:
        env.add_project(project)

    deploy = Deploy.objects.create(
        organization_id=organization.id,
        release=release,
        environment_id=env.id,
        date_finished=payload.date_finished or timezone.now(),
        date_started=payload.date_started,
        name=payload.name,
        url=payload.url,
        user_agent=user_agent,
    )
    deploy_created.send_robust(deploy=deploy, sender=create_deploy)

    # XXX(dcramer): this has a race for most recent deploy, but
    # should be unlikely to hit in the real world
    Release.objects.filter(id=release.id).update(
        total_deploys=F("total_deploys") + 1,
        last_deploy_id=deploy.id,
    )

    for project in projects:
        ReleaseProjectEnvironment.objects.update_or_create(
            release=release,
            environment=env,
            project=project,
            defaults={"last_deploy_id": deploy.id},
        )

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
        request=DeployInput,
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

        try:
            payload = parse_deploy_input(request.data)
            projects = None
            if not isinstance(payload.projects, msgspec.UnsetType):
                try:
                    projects = resolve_projects_by_identifiers(
                        payload.projects,
                        organization,
                        request.access,
                        scopes=("project:read", "project:releases", "release:write"),
                    )
                except ProjectResolutionError as error:
                    raise InputValidationError({"projects": [str(error)]}) from None
        except InputValidationError as error:
            return Response(error.errors, status=400)

        deploy = create_deploy(
            organization,
            release,
            payload,
            projects=projects,
            user_agent=request.META.get("HTTP_USER_AGENT", "")[:256],
        )
        return Response(serialize(deploy, request.user, DeployModelSerializer()), status=201)
