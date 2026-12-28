from unittest.mock import patch

import pytest

from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.seer.signed_seer_api import MissingViewerContextError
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
