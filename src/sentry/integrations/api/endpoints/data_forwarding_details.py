from typing import Any, cast

from django.db import router, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.serializers import serialize
from sentry.api.utils import to_valid_int_id
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NO_CONTENT
from sentry.apidocs.examples.integration_examples import IntegrationExamples
from sentry.apidocs.parameters import DataForwarderParams, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.access import ServiceAccountAccess
from sentry.integrations.api.serializers.models.data_forwarder import (
    DataForwarderResponse,
    has_forwarder_config_access,
)
from sentry.integrations.api.serializers.rest_framework.data_forwarder import (
    DataForwarderProjectSerializer,
    DataForwarderSerializer,
)
from sentry.integrations.models.data_forwarder import DataForwarder
from sentry.integrations.models.data_forwarder_project import DataForwarderProject
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.organizations.services.organization.model import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.web.decorators import set_referrer_policy


class DataForwarderEnrollmentSerializer(serializers.Serializer):
    project_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=True)


class OrganizationDataForwardingDetailsPermission(OrganizationPermission):
    scope_map = {
        "PUT": ["org:write"],
        "DELETE": ["org:write"],
    }

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        organization: Organization | RpcOrganization | RpcUserOrganizationContext,
    ) -> bool:
        if super().has_object_permission(request, view, organization):
            return True

        if request.method == "PUT":
            self.determine_access(request, organization)
            return len(request.access.team_ids_with_membership) > 0

        return False


@cell_silo_endpoint
@extend_schema(tags=["Integrations"])
class DataForwardingDetailsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.INTEGRATION_PLATFORM
    publish_status = {
        "PUT": ApiPublishStatus.PUBLIC,
        "DELETE": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset({"PUT"})
    permission_classes = (OrganizationDataForwardingDetailsPermission,)

    def convert_args(
        self,
        request: Request,
        organization_id_or_slug: int | str,
        data_forwarder_id: str,
        *args: object,
        **kwargs: object,
    ) -> tuple[tuple[object, ...], dict[str, object]]:
        args, kwargs = super().convert_args(request, organization_id_or_slug, *args, **kwargs)

        organization = cast(Organization, kwargs["organization"])

        if request.method == "PUT" and not features.has(
            "organizations:data-forwarding", organization
        ):
            raise PermissionDenied

        try:
            data_forwarder = DataForwarder.objects.get(
                id=to_valid_int_id("data_forwarder_id", data_forwarder_id, raise_404=True),
                organization=organization,
            )
        except DataForwarder.DoesNotExist:
            raise ResourceDoesNotExist

        kwargs["data_forwarder"] = data_forwarder
        return args, kwargs

    def _update_data_forwarder_config(
        self, request: Request, organization: Organization, data_forwarder: DataForwarder
    ) -> Response | None:
        """
        Request body: {"is_enabled": true, "enroll_new_projects": true, "provider": "segment", "config": {...}, "project_ids": [1, 2, 3]}

        Returns:
            Response: 200 OK with serialized data forwarder on success
            None: If validation fails (signals caller to try other operations)
        """
        data: dict[str, Any] = request.data
        data["organization_id"] = organization.id

        serializer = DataForwarderSerializer(
            data_forwarder, data=data, context={"organization": organization}
        )
        if serializer.is_valid():
            if not (
                has_forwarder_config_access(
                    request.access,
                    data_forwarder.enroll_new_projects,
                    data_forwarder.projects.values_list("project_id", flat=True),
                )
                and has_forwarder_config_access(
                    request.access,
                    serializer.validated_data["enroll_new_projects"],
                    serializer.validated_data["project_ids"],
                )
            ):
                raise PermissionDenied
            data_forwarder = serializer.save()
            return Response(
                serialize(data_forwarder, request.user, access=request.access),
                status=status.HTTP_200_OK,
            )
        # Validation failed - return None to signal caller ddto try other operations
        return None

    def _validate_enrollment_changes(
        self,
        request: Request,
        organization: Organization,
        data_forwarder: DataForwarder,
    ) -> tuple[set[int], set[int]]:
        """
        Request body: {"project_ids": [1, 2, 3]}

        Validates enrollment changes:
        - project IDs to be enrolled exist in the organization
        - User has project:write on projects being enrolled
        - User has project:write on projects being unenrolled

        Returns:
            Tuple of (project_ids_to_enroll, project_ids_to_unenroll)
        """
        serializer = DataForwarderEnrollmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project_ids_new: set[int] = set(serializer.validated_data["project_ids"])
        project_ids_current: set[int] = set(
            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, is_enabled=True
            ).values_list("project_id", flat=True)
        )

        project_ids_to_enroll: set[int] = project_ids_new - project_ids_current
        project_ids_to_unenroll: set[int] = project_ids_current - project_ids_new

        all_project_ids: set[int] = project_ids_new | project_ids_to_unenroll
        all_projects_by_id: dict[int, Project] = {
            project.id: project
            for project in Project.objects.filter(
                organization_id=organization.id, id__in=all_project_ids
            )
        }

        # Validate new project IDs being enrolled exist in the organization
        missing_ids: set[int] = project_ids_to_enroll - all_projects_by_id.keys()
        if missing_ids:
            raise serializers.ValidationError(
                {
                    "project_ids": [
                        f"Invalid project IDs for this organization: {', '.join(map(str, missing_ids))}"
                    ]
                }
            )

        # Validate permissions on all projects
        # org:write users can enroll/unenroll any project in the organization
        # project:write users need explicit permission on each project
        # A service account limited to its linked projects holds org:write on those only
        limited_service_account = (
            isinstance(request.access, ServiceAccountAccess) and not request.access.has_all_projects
        )
        if limited_service_account or not request.access.has_scope("org:write"):
            project_scopes = (
                ["org:write", "project:write"] if limited_service_account else ["project:write"]
            )
            unauthorized_project_ids: set[int] = {
                project_id
                for project_id in all_projects_by_id.keys()
                if not request.access.has_any_project_scope(
                    all_projects_by_id[project_id], project_scopes
                )
            }
            if unauthorized_project_ids:
                raise PermissionDenied(
                    detail={
                        "project_ids": [
                            f"Insufficient access to projects: {', '.join(map(str, unauthorized_project_ids))}"
                        ]
                    }
                )

        return project_ids_to_enroll, project_ids_to_unenroll

    def _update_enrollment(
        self,
        request: Request,
        organization: Organization,
        data_forwarder: DataForwarder,
    ) -> Response:
        """
        Request body: {"project_ids": [1, 2, 3]}
        """
        project_ids_to_enroll, project_ids_to_unenroll = self._validate_enrollment_changes(
            request, organization, data_forwarder
        )

        with transaction.atomic(router.db_for_write(DataForwarderProject)):
            existing_data_forwarder_projects: set[int] = set(
                DataForwarderProject.objects.filter(
                    data_forwarder=data_forwarder, project_id__in=project_ids_to_enroll
                ).values_list("project_id", flat=True)
            )

            new_data_forwarder_projects: set[int] = (
                project_ids_to_enroll - existing_data_forwarder_projects
            )
            DataForwarderProject.objects.bulk_create(
                [
                    DataForwarderProject(
                        data_forwarder=data_forwarder,
                        project_id=project_id,
                        is_enabled=True,
                    )
                    for project_id in new_data_forwarder_projects
                ]
            )

            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, project_id__in=existing_data_forwarder_projects
            ).update(is_enabled=True)

            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, project_id__in=project_ids_to_unenroll
            ).update(is_enabled=False)

        return Response(
            serialize(data_forwarder, request.user, access=request.access),
            status=status.HTTP_200_OK,
        )

    def _update_single_project_configuration(
        self,
        request: Request,
        organization: Organization,
        data_forwarder: DataForwarder,
    ) -> Response:
        """
        Request body: {"project_id": 1, "overrides": {...}, "is_enabled": true}
        """
        project_id: int = request.data["project_id"]

        try:
            # Update existing configuration
            project_config = DataForwarderProject.objects.get(
                data_forwarder=data_forwarder,
                project_id=project_id,
            )
            serializer = DataForwarderProjectSerializer(
                project_config,
                data={
                    "data_forwarder_id": data_forwarder.id,
                    "project": project_id,
                    "overrides": request.data.get("overrides", {}),
                    "is_enabled": request.data.get("is_enabled", project_config.is_enabled),
                },
                context={"organization": organization, "access": request.access},
            )
        except DataForwarderProject.DoesNotExist:
            # Create new configuration
            serializer = DataForwarderProjectSerializer(
                data={
                    "data_forwarder_id": data_forwarder.id,
                    "project": project_id,
                    "overrides": request.data.get("overrides", {}),
                    "is_enabled": request.data.get("is_enabled", True),
                },
                context={"organization": organization, "access": request.access},
            )

        if serializer.is_valid():
            serializer.save()
            return Response(
                serialize(data_forwarder, request.user, access=request.access),
                status=status.HTTP_200_OK,
            )

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @set_referrer_policy("strict-origin-when-cross-origin")
    @method_decorator(never_cache)
    @extend_schema(
        operation_id="updateOrganizationForwarding",
        summary="Update a Data Forwarder for an Organization",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, DataForwarderParams.DATA_FORWARDER_ID],
        request=DataForwarderSerializer,
        responses={
            200: inline_sentry_response_serializer("DataForwarderResponse", DataForwarderResponse),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
        },
        examples=IntegrationExamples.SINGLE_DATA_FORWARDER,
    )
    def put(
        self, request: Request, organization: Organization, data_forwarder: DataForwarder
    ) -> Response[DataForwarderResponse]:
        """
        Updates a data forwarder for an organization or update a project-specific override.
        Updates to the data forwarder's configuration require `org:write` permissions, and the entire
        configuration to be provided, including the `project_ids` field.

        To configure project-specific overrides, specify only the following fields:

          - 'project_id': The ID of the project to create/modify the override for.
          - 'overrides': Follows the same format as `config` but all provider fields are optional, since only specified fields are overridden.
          - 'is_enabled': To enable/disable the forwarder for events on the specific project.

        Overrides can be performed with `project:write` permissions on the project being modified.
        Without `org:write`, overriding a destination (Splunk `instance_url`, or SQS `queue_url`,
        `region` or `s3_bucket`) also requires overriding that provider's credentials (Splunk
        `token`, or SQS `access_key` and `secret_key`).
        """
        # Determine operation type based on request body
        has_project_ids = "project_ids" in request.data
        has_project_id = "project_id" in request.data

        if has_project_ids and has_project_id:
            raise serializers.ValidationError(
                "Cannot specify both 'project_ids' and 'project_id'. "
                "Use 'project_ids' for bulk enrollment or 'project_id' with 'overrides' for single project update."
            )

        # org:write users can perform all operations
        # Try to update main config first - if serializer is valid, use that
        # Otherwise fall through to project-specific operations
        if request.access.has_scope("org:write"):
            response = self._update_data_forwarder_config(request, organization, data_forwarder)
            if response is not None:
                return response

        # Project-specific operations
        if has_project_ids:
            return self._update_enrollment(request, organization, data_forwarder)
        elif has_project_id:
            return self._update_single_project_configuration(request, organization, data_forwarder)
        else:
            raise serializers.ValidationError(
                "Must specify provider, config, project_ids, etc. for main config update, "
                "'project_ids' for bulk enrollment, or 'project_id' for single project update."
            )

    @extend_schema(
        operation_id="deleteOrganizationForwarding",
        summary="Delete a Data Forwarder for an Organization",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, DataForwarderParams.DATA_FORWARDER_ID],
        responses={
            204: RESPONSE_NO_CONTENT,
            403: RESPONSE_FORBIDDEN,
        },
    )
    def delete(
        self, request: Request, organization: Organization, data_forwarder: DataForwarder
    ) -> Response[None]:
        """
        Deletes a data forwarder for an organization. All project-specific overrides will be deleted as well.
        """
        if not has_forwarder_config_access(
            request.access,
            data_forwarder.enroll_new_projects,
            data_forwarder.projects.values_list("project_id", flat=True),
        ):
            raise PermissionDenied
        data_forwarder.delete()
        return self.respond(status=status.HTTP_204_NO_CONTENT)
