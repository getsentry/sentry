import uuid

from django.db import router
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectReleasePermission
from sentry.api.exceptions import ResourceDoesNotExist, SentryAPIException
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.artifactbundle import (
    ArtifactBundlesSerializer,
    ArtifactBundlesSerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.artifact_bundle_examples import ArtifactBundleExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.artifactbundle import ArtifactBundle, ProjectArtifactBundle
from sentry.models.project import Project
from sentry.utils.db import atomic_transaction

# We want to keep a mapping of the fields that the frontend uses for filtering since we want to align the UI names and
# restrict the number of order by fields that are possible in the API.
ORDER_BY_FIELDS_MAPPING = {"date_added": "date_uploaded", "date_modified": "date_last_modified"}


class InvalidSortByParameter(SentryAPIException):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "invalid_sort_by_parameter"
    message = "You can either sort via 'date_added' or 'date_modified'"


class ArtifactBundlesMixin:
    @classmethod
    def derive_order_by(cls, sort_by: str) -> str | None:
        is_desc = sort_by.startswith("-")
        sort_by = sort_by.strip("-")

        order_by = ORDER_BY_FIELDS_MAPPING.get(sort_by)
        if order_by is not None:
            return f"-{order_by}" if is_desc else order_by

        raise InvalidSortByParameter

    @classmethod
    def is_valid_uuid(cls, value: object) -> bool:
        try:
            uuid.UUID(str(value))
            return True
        except ValueError:
            return False


class ArtifactBundlesListQuerySerializer(serializers.Serializer[dict[str, object]]):
    query = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        help_text=(
            "Exact release or dist name to match. A UUID also matches the bundle ID or a debug ID"
            " in the bundle. Not a substring match."
        ),
    )
    sortBy = serializers.ChoiceField(
        choices=["date_added", "-date_added", "date_modified", "-date_modified"],
        required=False,
        default="-date_added",
        help_text="Field to sort by. A leading `-` sorts in descending order.",
    )


ARTIFACT_BUNDLE_PER_PAGE_PARAM = OpenApiParameter(
    name="per_page",
    location="query",
    required=False,
    type=int,
    description="Maximum number of bundles per page, up to 100. Defaults to 10.",
)


class ArtifactBundleDeleteQuerySerializer(serializers.Serializer[dict[str, object]]):
    bundleId = serializers.UUIDField(help_text="The UUID of the artifact bundle to delete.")


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ArtifactBundlesEndpoint(ProjectEndpoint, ArtifactBundlesMixin):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
    }
    # A resent DELETE returns 404 once the bundle is gone.
    idempotent_methods = frozenset()
    owner = ApiOwner.COMMUNITY
    permission_classes = (ProjectReleasePermission,)

    @extend_schema(
        operation_id="listProjectArtifactBundles",
        summary="List a Project's Artifact Bundles",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ArtifactBundlesListQuerySerializer,
            ARTIFACT_BUNDLE_PER_PAGE_PARAM,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListProjectArtifactBundlesResponse", list[ArtifactBundlesSerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ArtifactBundleExamples.LIST_PROJECT_ARTIFACT_BUNDLES,
    )
    def get(
        self, request: Request, project: Project
    ) -> Response[list[ArtifactBundlesSerializerResponse]]:
        """
        Return the artifact bundles uploaded to a project, such as source maps and their
        minified files. Each bundle lists the releases and dists it is associated with.

        Returns 400 when `sortBy` isn't one of the allowed values or `query` isn't valid text.
        """
        params = ArtifactBundlesListQuerySerializer(data=request.GET)
        if not params.is_valid():
            if "sortBy" in params.errors:
                raise InvalidSortByParameter
            raise ValidationError(params.errors)
        query = params.validated_data.get("query")
        sort_by = params.validated_data["sortBy"]
        assert isinstance(sort_by, str)

        try:
            queryset = (
                ArtifactBundle.objects.filter(
                    organization_id=project.organization_id,
                    projectartifactbundle__project_id=project.id,
                )
                .values_list(
                    "id", "bundle_id", "artifact_count", "date_last_modified", "date_uploaded"
                )
                # We want to use the more efficient DISTINCT ON.
                .distinct(
                    "id", "bundle_id", "artifact_count", "date_last_modified", "date_uploaded"
                )
            )
        except ProjectArtifactBundle.DoesNotExist:
            raise ResourceDoesNotExist

        if query:
            org_id = project.organization_id
            # Include organization_id in each Q so the composite index on
            # releaseartifactbundle, which leads with organization_id, can be used.
            # Debug IDs are looked up through debugidartifactbundle's
            # (debug_id, artifact_bundle_id) index.
            query_q = Q(
                releaseartifactbundle__organization_id=org_id,
                releaseartifactbundle__release_name=query,
            ) | Q(
                releaseartifactbundle__organization_id=org_id,
                releaseartifactbundle__dist_name=query,
            )

            # In case the query contains an actual UUID, we will also try to match the bundle id or debug id. Checking
            # for the type before making the query saves us one join when not needed.
            if self.is_valid_uuid(query):
                query_q |= Q(bundle_id=query) | Q(
                    debugidartifactbundle__organization_id=org_id,
                    debugidartifactbundle__debug_id=query,
                )

            # At the end we apply the chain of OR filters to the query. In case both the release and debug ids tables
            # are used, we will make two left outer joins.
            queryset = queryset.filter(query_q)

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=self.derive_order_by(sort_by=sort_by),
            paginator_cls=OffsetPaginator,
            default_per_page=10,
            on_results=lambda r: serialize(r, request.user, ArtifactBundlesSerializer()),
        )

    @extend_schema(
        operation_id="deleteProjectArtifactBundle",
        summary="Delete a Project's Artifact Bundle",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ArtifactBundleDeleteQuerySerializer,
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(self, request: Request, project: Project) -> Response[None]:
        """
        Delete an artifact bundle from a project. A bundle that other projects also use
        stays for those projects; only its link to this project is removed.

        Returns 400 when `bundleId` is missing or isn't a UUID, and 404 when no bundle with
        that ID is connected to this project.
        """
        params = ArtifactBundleDeleteQuerySerializer(data=request.GET)
        params.is_valid(raise_exception=True)
        bundle_id = params.validated_data["bundleId"]

        # There can be multiple bundles with the same bundle_id due to a problem that was fixed in
        # https://github.com/getsentry/sentry/pull/49836. Only the ones linked to this project count.
        artifact_bundles = list(
            ArtifactBundle.objects.filter(
                organization_id=project.organization_id,
                bundle_id=bundle_id,
                projectartifactbundle__project_id=project.id,
            ).distinct()
        )
        if not artifact_bundles:
            raise NotFound(f"No artifact bundle {bundle_id} is connected to this project.")

        for artifact_bundle in artifact_bundles:
            with atomic_transaction(
                using=(
                    router.db_for_write(ArtifactBundle),
                    router.db_for_write(ProjectArtifactBundle),
                )
            ):
                project_links = ProjectArtifactBundle.objects.filter(
                    artifact_bundle=artifact_bundle
                )
                if project_links.exclude(project_id=project.id).exists():
                    project_links.filter(project_id=project.id).delete()
                else:
                    # This deletion cascades to every connected entity.
                    artifact_bundle.delete()

        return Response(status=204)
