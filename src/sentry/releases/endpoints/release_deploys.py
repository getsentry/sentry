import logging
from datetime import datetime

import msgspec
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.db.models import F, Q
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
from sentry.api.inputs import InputValidationError, parse_input
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import DeploySerializer as DeployModelSerializer
from sentry.api.serializers.models.deploy import DeploySerializerResponse
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, ReleaseParams
from sentry.apidocs.response_types import ValidationErrorResponse
from sentry.auth.access import Access
from sentry.auth.principal import acting_user_id, has_user
from sentry.constants import ALL_ACCESS_PROJECT_ID, ALL_ACCESS_PROJECTS_SLUG
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.signals import deploy_created
from sentry.utils.slug import MIXED_SLUG_REGEX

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


class DeployInput(msgspec.Struct, rename="camel"):
    environment: str
    name: str | None = None
    url: str | None = None
    date_started: datetime | None = None
    date_finished: datetime | None = None
    projects: list[int | str] | msgspec.UnsetType = msgspec.UNSET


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


def _parse_project_identifier(value: int | str) -> int | str:
    if isinstance(value, str):
        if value == ALL_ACCESS_PROJECTS_SLUG:
            return value
        if value.isdecimal() or value == str(ALL_ACCESS_PROJECT_ID):
            return int(value)
        if MIXED_SLUG_REGEX.match(value) is None:
            raise ValueError("invalid project identifier")
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise ValueError("invalid project identifier")


def _resolve_projects(
    identifiers: list[int | str], organization: Organization, access: Access
) -> list[Project]:
    parsed: list[int | str] = []
    for identifier in identifiers:
        try:
            parsed.append(_parse_project_identifier(identifier))
        except (ValueError, TypeError):
            raise InputValidationError({"projects": ["Invalid project"]}) from None
    ids = {value for value in parsed if isinstance(value, int)}
    slugs = {value for value in parsed if isinstance(value, str)}
    query = Q()
    if ids:
        query |= Q(id__in=ids)
    if slugs:
        query |= Q(slug__in=slugs)
    projects = (
        list(Project.objects.filter(organization=organization).filter(query)) if query else []
    )
    by_id = {project.id: project for project in projects}
    by_slug = {project.slug: project for project in projects}
    resolved: list[Project] = []
    scopes = ("project:read", "project:releases", "release:write")
    for identifier in parsed:
        project = by_id.get(identifier) if isinstance(identifier, int) else by_slug.get(identifier)
        if project is None:
            raise InputValidationError({"projects": ["Invalid project"]})
        if not access.has_any_project_scope(project, scopes):
            raise InputValidationError({"projects": ["Insufficient access to project"]})
        resolved.append(project)
    return resolved


def create_deploy(
    organization: Organization,
    release: Release,
    payload: DeployInput,
    projects: list[Project] | None = None,
    user_agent: str | None = None,
) -> Deploy:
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
            projects = (
                _resolve_projects(payload.projects, organization, request.access)
                if not isinstance(payload.projects, msgspec.UnsetType)
                else None
            )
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
