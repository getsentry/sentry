from typing import Any
from unittest.mock import patch

import pytest

from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.models.organization import Organization
from sentry.seer.signed_seer_api import MissingViewerContextError
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope


@pytest.mark.parametrize(
    "viewer",
    [None, ViewerContext(actor=Actor(type=ActorType.USER, actor_id=1))],
    ids=["no_viewer", "no_organization"],
)
def test_start_needs_an_organization_viewer(viewer: ViewerContext | None) -> None:
    with (
        viewer_context_scope(viewer),
        patch("sentry.investigations.services.workflow_client.forward_workflow_request") as forward,
        pytest.raises(MissingViewerContextError),
    ):
        start_workflow_run({"workflow": "breached_metrics", "requestId": "request-1", "input": {}})

    forward.assert_not_called()


@django_db_all
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [({}, False), ({"user_org_context_kwargs": {"include_projects_and_teams": True}}, True)],
    ids=["default", "override"],
)
def test_start_passes_user_org_context_kwargs(
    default_organization: Organization, kwargs: dict[str, Any], expected: bool
) -> None:
    viewer = ViewerContext(
        organization_id=default_organization.id, actor=Actor(type=ActorType.SYSTEM)
    )
    with (
        viewer_context_scope(viewer),
        patch("sentry.investigations.services.workflow_client.forward_workflow_request"),
        patch("sentry.investigations.services.workflow_client.viewer_monitoring_providers"),
        patch("sentry.investigations.services.workflow_client.collect_user_org_context") as collect,
    ):
        start_workflow_run(
            {"workflow": "breached_metrics", "requestId": "request-1", "input": {}}, **kwargs
        )

    collect.assert_called_once_with(None, default_organization, include_projects_and_teams=expected)
