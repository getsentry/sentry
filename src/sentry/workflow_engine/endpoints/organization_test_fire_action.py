import logging
from typing import Any, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.status import HTTP_400_BAD_REQUEST

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationEndpoint
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.apidocs.constants import RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ObjectStatus
from sentry.issues.action_log import (
    action_context_scope,
)
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notifications.notification_action.grouptype import get_test_notification_event_data
from sentry.notifications.types import TEST_NOTIFICATION_ID
from sentry.plugins import HIDDEN_PLUGINS
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.workflow_engine.endpoints.organization_workflow_index import (
    OrganizationWorkflowPermission,
)
from sentry.workflow_engine.endpoints.utils.test_fire_action import test_fire_action
from sentry.workflow_engine.endpoints.validators.base.action import BaseActionValidator
from sentry.workflow_engine.endpoints.validators.utils import ORGANIZATION_WORKFLOW_WRITE_SCOPES
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.types import WorkflowEventData

logger = logging.getLogger(__name__)


class TestActionsValidator(CamelSnakeSerializer[Any]):
    actions = serializers.ListField(required=True)
    project_slug = serializers.CharField(required=False)

    def validate_actions(self, value: Any) -> Any:
        validated_actions = []
        for action in value:
            action_validator = BaseActionValidator(data=action, context=self.context)
            action_validator.is_valid(raise_exception=True)

            action.update(action_validator.validated_data)
            validated_actions.append(action)

        return validated_actions


class TestFireActionErrorsResponse(TypedDict):
    actions: list[str]


@cell_silo_endpoint
class OrganizationTestFireActionsEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.EXPERIMENTAL,
    }
    owner = ApiOwner.ALERTS_MONITORS
    permission_classes = (OrganizationWorkflowPermission,)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.USER: RateLimit(limit=10, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=50, window=60),
            }
        }
    )

    @extend_schema(
        operation_id="Test Fire Actions",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
        ],
        responses={
            200: None,
            400: inline_sentry_response_serializer(
                "TestFireActionErrorsResponse", TestFireActionErrorsResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """
        Test fires a list of actions without saving them to the database.

        The actions will be fired against a sample event in the given project, or in the first
        project that the user can edit alerts for.
        """
        serializer = TestActionsValidator(data=request.data, context={"organization": organization})

        if not serializer.is_valid():
            return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)

        data = serializer.validated_data

        # Alerts are shared across the organization, so which projects can be used follows
        # the requester's access rather than their team membership.
        projects = (
            Project.objects.filter(organization=organization, status=ObjectStatus.ACTIVE)
            .prefetch_related("teams")
            .order_by("slug")
        )

        project_slug = data.get("project_slug")
        if project_slug:
            projects = projects.filter(slug=project_slug)

        accessible_projects = [p for p in projects if request.access.has_project_access(p)]
        if not accessible_projects:
            return Response(
                {"detail": "No projects found for this organization that the user has access to"},
                status=HTTP_400_BAD_REQUEST,
            )

        # Test firing sends real notifications, so require the same write access as editing alerts.
        project = next(
            (
                p
                for p in accessible_projects
                if request.access.has_any_project_scope(p, ORGANIZATION_WORKFLOW_WRITE_SCOPES)
            ),
            None,
        )
        if not project:
            raise PermissionDenied

        with action_context_scope(
            source=resolve_action_source(request), actor=resolve_action_actor(request)
        ):
            status, response_data = test_fire_actions(data.get("actions", []), project)

        return Response(status=status, data=response_data)


def test_fire_actions(actions: list[dict[str, Any]], project: Project) -> tuple[Any, Any]:
    action_exceptions = []

    test_event = get_test_notification_event_data(project)
    if test_event is None:
        # This can happen if the user is rate limited
        return HTTP_400_BAD_REQUEST, {"detail": "No test event was generated"}

    workflow_id = TEST_NOTIFICATION_ID
    workflow_event_data = WorkflowEventData(
        event=test_event,
        group=test_event.group,
        organization=project.organization,
    )

    for action_data in actions:
        target_identifier = action_data.get("config", {}).get("target_identifier")
        if action_data.get("type") == Action.Type.WEBHOOK and target_identifier in HIDDEN_PLUGINS:
            action_exceptions.append(
                f"The {target_identifier} plugin has been deprecated and cannot send notifications."
            )
            continue

        # Create a temporary Action object (not saved to database)
        action = Action(
            id=TEST_NOTIFICATION_ID,
            type=action_data["type"],
            integration_id=action_data.get("integration_id"),
            data=action_data.get("data", {}),
            config=action_data.get("config", {}),
        )

        # Test fire the action and collect any exceptions
        exceptions = test_fire_action(action, workflow_event_data, workflow_id=workflow_id)
        if exceptions:
            action_exceptions.extend(exceptions)

    # Return any exceptions that occurred
    status = None
    response_data = None
    if len(action_exceptions) > 0:
        status = HTTP_400_BAD_REQUEST
        response_data = {"actions": action_exceptions}

    return status, response_data
