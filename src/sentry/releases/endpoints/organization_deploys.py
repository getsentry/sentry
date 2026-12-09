from django.db.models import Exists, F, Model, OuterRef, QuerySet
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.bases.organization import OrganizationReleasesBaseEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import ChainPaginator, DateTimePaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import (
    OrganizationDeploySerializer,
    OrganizationDeploySerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.release_examples import ReleaseExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    DeployParams,
    GlobalParams,
    OrganizationParams,
    VisibilityParams,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.releases.release_project import ReleaseProject
from sentry.organizations.services.organization import RpcOrganization


class OrganizationDeploysQuerySerializer(serializers.Serializer[dict[str, list[str]]]):
    releaseEnvironment = serializers.ListField(
        # Any environment name `environment` takes, including the empty name of events that
        # report no environment.
        child=serializers.CharField(allow_blank=True, trim_whitespace=False),
        required=False,
        help_text="""Only return deploys of releases that are in these environments, whatever environment name each deploy was recorded under. A release is in an environment once an error, span or session of that release arrives from it, or a deploy of that release is recorded under that name. This is the same match as the `environment` parameter of "List an Organization's Releases", applied to the projects the request covers.

Use this to find the deploys of code running in the environment of an issue or alert. Every deploy of a matching release is returned, including a deploy to another environment, so read each deploy's `environment` to see where it was recorded. A release that has sent nothing from the environment yet is not matched.""",
    )


class DeployPaginator(DateTimePaginator):
    # Deploys can share a finish time. Break ties on id so the order is stable across pages.
    def build_queryset(self, value: object, is_prev: bool) -> QuerySet[Model]:
        queryset = super().build_queryset(value, is_prev)
        return queryset.order_by(*queryset.query.order_by, "id" if self._is_asc(is_prev) else "-id")


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationDeploysEndpoint(OrganizationReleasesBaseEndpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }

    def get_projects(
        self,
        request: Request,
        organization: Organization | RpcOrganization,
        *,
        force_global_perms: bool = False,
        include_all_accessible: bool = True,
        project_ids: set[int] | None = None,
        project_slugs: set[str] | None = None,
    ) -> list[Project]:
        # Without `project`, cover every project the caller can access. With it, the base
        # class checks each requested project and raises a 403 if one is missing or off limits.
        has_explicit_projects = bool(
            project_ids
            or project_slugs
            or self.get_requested_project_params_unchecked(request).has_values
        )
        return super().get_projects(
            request,
            organization,
            project_ids=project_ids,
            project_slugs=project_slugs,
            include_all_accessible=not has_explicit_projects,
        )

    @extend_schema(
        operation_id="listOrganizationDeploys",
        summary="List an Organization's Deploys",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            DeployParams.ENVIRONMENT,
            OrganizationDeploysQuerySerializer,
            DeployParams.START,
            DeployParams.END,
            DeployParams.STATS_PERIOD,
            VisibilityParams.PER_PAGE,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListOrganizationDeploysResponse", list[OrganizationDeploySerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReleaseExamples.LIST_ORGANIZATION_DEPLOYS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[OrganizationDeploySerializerResponse]]:
        """
        Return the deploys that finished in a time window, across all releases, most recent first.

        Every deploy is returned, including repeated deploys of the same release to the same
        environment, so redeploys and rollbacks are visible. To list the latest deploy of a
        single release per environment, use "List a Release's Deploys" instead.

        A deploy belongs to a release and is not stored per project. Filtering by `project`
        returns the deploys of every release that includes one of those projects, even if a
        deploy was created for only some of its release's projects. A `project` that does not
        exist, or that the requesting user cannot access, returns a 403.

        A deploy's environment is the name that was sent when the deploy was created. It can
        differ from the environment on the events of the same code, so filtering by
        `environment` can leave out deploys of code that runs there. `releaseEnvironment`
        matches on the release instead and returns the deploys of releases that are in an
        environment, under any deploy name. An `environment` or `releaseEnvironment` that does
        not exist returns a 404.
        """
        try:
            filter_params = self.get_filter_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))

        # The serializer reads `release_version`. Annotating joins the release for the one
        # column, so the rest of the release row is not loaded.
        queryset = Deploy.objects.annotate(release_version=F("release__version")).filter(
            Exists(
                ReleaseProject.objects.filter(
                    release_id=OuterRef("release_id"),
                    project_id__in=filter_params["project_id"],
                )
            ),
            organization_id=organization.id,
            date_finished__gte=filter_params["start"],
            date_finished__lt=filter_params["end"],
        )
        if "environment_objects" in filter_params:
            queryset = queryset.filter(
                environment_id__in=[
                    environment.id for environment in filter_params["environment_objects"]
                ]
            )

        query = OrganizationDeploysQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)
        release_environments = set(query.validated_data.get("releaseEnvironment", []))
        if release_environments:
            environment_ids = dict(
                Environment.objects.filter(
                    organization_id=organization.id, name__in=release_environments
                ).values_list("name", "id")
            )
            if set(environment_ids) != release_environments:
                raise ResourceDoesNotExist
            # The same link the releases list filters on. Events, spans and sessions tie a
            # release to the environment they arrive from, and creating a deploy ties its
            # release to the deploy's environment. The deploy's own environment is not checked.
            queryset = queryset.filter(
                Exists(
                    ReleaseProjectEnvironment.objects.filter(
                        release_id=OuterRef("release_id"),
                        project_id__in=filter_params["project_id"],
                        environment_id__in=list(environment_ids.values()),
                    )
                )
            )

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="-date_finished",
            paginator_cls=DeployPaginator,
            on_results=lambda deploys: serialize(
                deploys,
                request.user,
                OrganizationDeploySerializer(projects=filter_params["project_objects"]),
            ),
        )
