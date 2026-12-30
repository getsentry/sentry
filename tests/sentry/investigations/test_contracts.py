from __future__ import annotations

from collections.abc import Generator, Sequence
from typing import Any
from unittest.mock import patch

import pytest

from sentry.auth.access import Access
from sentry.auth.principal import RequestPrincipal
from sentry.investigations.contracts import ActionSuggestionSerializer, trim_action_request
from sentry.investigations.services.action_kinds.connect_telemetry import (
    ConnectTelemetryAppliedDetails,
)
from sentry.notebooks.contracts import ActionPayloadSerializer, StrictCharField
from sentry.notebooks.models import Notebook, NotebookActionRequest
from sentry.notebooks.services.action_kinds import ACTION_KINDS
from sentry.notebooks.services.action_kinds.base import (
    ActionKind,
    ApplyContext,
    CannotApplyReason,
)


class _Payload(ActionPayloadSerializer):
    target = StrictCharField(max_length=8)

    @classmethod
    def trim(cls, action: dict[str, Any]) -> dict[str, Any] | None:
        return None if action.get("target") == "advice" else action


class RecordingKind(ActionKind[ConnectTelemetryAppliedDetails]):
    kind = "test_kind"
    payload_serializer = _Payload
    applied_details = ConnectTelemetryAppliedDetails

    def __init__(self) -> None:
        # The requests after_upsert ran for, in order.
        self.upserted: list[NotebookActionRequest] = []
        # The arguments from each cannot_apply_reasons call.
        self.checked: list[tuple[list[int], list[int], Access, RequestPrincipal]] = []
        # Which of check_remote, check and apply ran, in order.
        self.calls: list[str] = []
        # What check and apply raise, if anything.
        self.raises: Exception | None = None
        # A title for check to write on the request.
        self.check_title: str | None = None
        # What check_remote raises, if anything.
        self.remote_raises: Exception | None = None
        # Why cannot_apply_reasons says the viewer can't apply, if they can't.
        self.reason: CannotApplyReason | None = None

    def after_upsert(self, action_request: NotebookActionRequest) -> None:
        self.upserted.append(action_request)

    def cannot_apply_reasons(
        self,
        action_requests: Sequence[NotebookActionRequest],
        *,
        notebooks: dict[int, Notebook],
        access: Access,
        user: RequestPrincipal,
    ) -> dict[int, CannotApplyReason | None]:
        self.checked.append(
            ([item.id for item in action_requests], sorted(notebooks), access, user)
        )
        return {item.id: self.reason for item in action_requests}

    def check_remote(self, investigation: Notebook, action_request: NotebookActionRequest) -> None:
        self.calls.append("check_remote")
        if self.remote_raises is not None:
            raise self.remote_raises

    def check(self, context: ApplyContext) -> None:
        self.calls.append("check")
        if self.check_title is not None:
            context.action_request.update(title=self.check_title)
        if self.raises is not None:
            raise self.raises

    def apply(self, context: ApplyContext) -> ConnectTelemetryAppliedDetails:
        self.calls.append("apply")
        if self.raises is not None:
            raise self.raises
        # A real kind's details, since the API schema only lists those
        return {"provider": "datadog"}


def fake_action(target: str = "a") -> dict[str, Any]:
    return {"kind": "test_kind", "target": target}


def fake_action_kind() -> Any:
    """Register the test-only kind, for tests of the shared action request code."""
    return patch.dict(ACTION_KINDS, {"test_kind": RecordingKind()})


@pytest.fixture(autouse=True)
def test_kind() -> Generator[None]:
    with patch.dict(ACTION_KINDS, {"test_kind": RecordingKind()}):
        yield


def action_request(**overrides: Any) -> dict[str, Any]:
    return {
        "key": "widen-time-window",
        "title": "Widen the time window",
        "rationale": "The window fires on short spikes.",
        "impact": None,
        "primary": True,
        "anchor": None,
        "action": {"kind": "test_kind", "target": "a"},
        **overrides,
    }


def requested(item: Any) -> dict[str, Any] | None:
    validator = ActionSuggestionSerializer(data=trim_action_request(item))
    return dict(validator.validated_data) if validator.is_valid() else None


def test_action_requested_accepts_the_wire_shape() -> None:
    result = requested(action_request(seerAddedThisLater=True))

    assert result is not None
    assert result["seerAddedThisLater"] is True
    assert result["primary"] is True
    assert result["action"] == {"kind": "test_kind", "target": "a"}


def test_action_requests_default_to_unanchored_advice() -> None:
    item = action_request(action=None)
    del item["primary"], item["anchor"], item["action"]

    result = requested(item)

    assert result is not None
    assert (result["primary"], result["anchor"], result["action"]) == (False, None, None)


def test_action_requests_accept_anchors() -> None:
    result = requested(action_request(primary=False, anchor={"type": "hypothesis", "id": "h-2"}))

    assert result is not None
    assert result["anchor"] == {"type": "hypothesis", "id": "h-2"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"key": "Widen"},
        {"key": "-widen"},
        {"key": "a" * 65},
        {"title": ""},
        {"title": "x" * 201},
        {"rationale": "x" * 1_001},
        {"impact": "x" * 1_001},
        {"primary": "true"},
        {"anchor": {"type": "chart", "id": "b-1"}},
        {"anchor": {"type": "block", "id": "x" * 129}},
        {"anchor": {"type": "block", "id": "b-1", "extra": True}},
        {"action": {"kind": "seer_task", "prompt": "Add retry spans"}},
        {"action": {"kind": "test_kind", "target": "x" * 9}},
        {"action": "test_kind"},
    ],
)
def test_malformed_action_requests_are_dropped(overrides: dict[str, Any]) -> None:
    assert requested(action_request(**overrides)) is None
    assert requested("not an object") is None


def test_a_trimmed_away_action_keeps_the_request_as_advice() -> None:
    result = requested(action_request(action={"kind": "test_kind", "target": "advice"}))

    assert result is not None
    assert result["action"] is None
    assert result["title"] == "Widen the time window"


@pytest.mark.parametrize(
    "action",
    [
        {
            "kind": "update_detector",
            "detectorId": "4821",
            "before": {"timeWindowSeconds": 300},
            "changes": {"timeWindowSeconds": 900},
        },
        {"kind": "connect_telemetry", "provider": "datadog"},
    ],
)
def test_registered_kinds_validate_their_actions(action: dict[str, Any]) -> None:
    result = requested(action_request(action=action))

    assert result is not None
    assert result["action"] == action
