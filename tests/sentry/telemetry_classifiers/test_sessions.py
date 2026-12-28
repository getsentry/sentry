"""Classifier verdicts written as session rows. The EAP producer and the session read are mocked:
these never touch Kafka, Snuba or ClickHouse."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType

from sentry.constants import SESSION_ITEM_DATA_CATEGORY
from sentry.telemetry_classifiers.definitions import resolve_prebuilt_definition
from sentry.telemetry_classifiers.sessions import (
    MODEL_LOCAL_RULES,
    MODEL_SEER,
    build_evidence,
    write_session_verdict,
)
from sentry.telemetry_classifiers.types import TelemetryInput
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.utils import json
from sentry.utils.outcomes import Outcome

MODULE = "sentry.telemetry_classifiers.sessions"
SESSION_ID = "6361289d-8b9b-49eb-ad8e-3dd10d34df7f"
NOW = datetime(2024, 12, 21, 12, 0, tzinfo=UTC)

SPANS: list[dict[str, Any]] = [
    {
        "span_id": "a1",
        "gen_ai.operation.type": "ai_client",
        "gen_ai.request.model": "gpt-4.1",
        "gen_ai.input.messages": json.dumps([{"role": "user", "content": "where is my refund"}]),
    },
    {
        "span_id": "t1",
        "gen_ai.operation.type": "tool",
        "gen_ai.tool.name": "refund_lookup",
        "span.status": "internal_error",
    },
    {
        "span_id": "t2",
        "gen_ai.operation.type": "tool",
        "gen_ai.tool.name": "refund_lookup",
        "span.status": "ok",
    },
    {
        "span_id": "t3",
        "gen_ai.operation.type": "tool",
        "gen_ai.tool.name": "order_status",
        "span.status": "unavailable",
    },
    {
        "span_id": "a2",
        "gen_ai.operation.type": "ai_client",
        "gen_ai.request.model": "claude-sonnet-4-5",
        "gen_ai.input.messages": json.dumps(
            [{"role": "user", "content": "this is useless, I want a human"}]
        ),
    },
]


def source(session_id: str | None = SESSION_ID) -> TelemetryInput:
    return TelemetryInput(
        events=SPANS,
        truncated=False,
        trace_id="1" * 32,
        timestamp=NOW,
        client_sample_rate=1.0,
        conversation_id="conv-1",
        copied_attributes={"sentry.release": "chat@3.1.0"},
        session_id=session_id,
    )


class BuildEvidenceTest(TestCase):
    def test_tool_failures_are_the_failed_spans(self) -> None:
        definition = resolve_prebuilt_definition("conversation_tool_failures", "conversation")

        evidence, span = build_evidence(source(), definition, True, None)

        assert evidence == {
            "kind": "tool_calls",
            "calls": [
                {"spanId": "t1", "tool": "refund_lookup", "status": "internal_error"},
                {"spanId": "t3", "tool": "order_status", "status": "unavailable"},
            ],
            "total": 2,
        }
        assert span is not None and span["span_id"] == "t3"

    def test_a_message_excerpt_goes_on_its_turn(self) -> None:
        definition = resolve_prebuilt_definition("conversation_frustrated_user", "conversation")
        model = {"kind": "message", "role": "user", "excerpt": "this is useless, I want a human"}

        evidence, span = build_evidence(source(), definition, True, model)

        assert evidence == {
            "kind": "message",
            "role": "user",
            "excerpt": "this is useless, I want a human",
        }
        assert span is not None and span["span_id"] == "a2"

    def test_without_an_excerpt_the_newest_user_turn(self) -> None:
        # Seer's binary models answer with a probability only.
        definition = resolve_prebuilt_definition("conversation_frustrated_user", "conversation")

        evidence, span = build_evidence(source(), definition, True, None)

        assert evidence == {"kind": "conversation"}
        assert span is not None and span["span_id"] == "a2"

    def test_no_match_no_evidence(self) -> None:
        definition = resolve_prebuilt_definition("conversation_frustrated_user", "conversation")
        evidence, _ = build_evidence(source(), definition, False, None)
        assert evidence is None


@patch(f"{MODULE}.produce_enrichment_attributes")
@patch(f"{MODULE}.fetch_session_attributes")
class WriteSessionVerdictTest(TestCase):
    def write(self, probability: float, key: str = "conversation_frustrated_user", **kwargs: Any):
        classifier = self.create_telemetry_classifier(
            project=self.project,
            name="User frustrated",
            result_attribute="user_frustrated",
            prebuilt_classifier_key=key,
        )
        definition = resolve_prebuilt_definition(key, "conversation")
        written = write_session_verdict(
            classifier, definition, "conv-1", kwargs.get("source", source()), probability
        )
        return classifier, written

    def test_writes_a_session_row(self, fetch: MagicMock, produce: MagicMock) -> None:
        fetch.return_value = (
            {"user.id": "cust-4217", "os.name": "Linux", "flags.beta": True},
            1797907165376.0,
        )

        with override_options({"telemetry-classifiers.fake-inference.enabled": False}):
            classifier, written = self.write(0.93)

        assert written is True
        kwargs = produce.call_args.kwargs
        assert kwargs["item_type"] == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION
        assert kwargs["session_id"] == SESSION_ID
        assert kwargs["conversation_id"] == "conv-1"
        assert kwargs["idempotency_key"] == f"{classifier.id}:conv-1:{NOW.isoformat()}"
        attributes = kwargs["attributes"]
        assert attributes["classifier.user_frustrated"] == "true"
        assert attributes["classifier.name"] == "user_frustrated"
        assert attributes["classifier.matched"] == "true"
        assert attributes["classifier.label"] == "User frustrated"
        assert attributes["classifier.probability"] == 0.93
        assert attributes["classifier.threshold"] == 0.8
        assert attributes["classifier.polarity"] == "negative"
        assert attributes["classifier.model"] == MODEL_SEER
        assert attributes["classifier.span_id"] == "a2"
        assert json.loads(attributes["classifier.evidence"]) == {"kind": "conversation"}
        assert attributes["gen_ai.request.model"] == "claude-sonnet-4-5"
        # The session's own attributes, so filters and per-user counts match on this row.
        assert attributes["user.id"] == "cust-4217"
        assert attributes["flags.beta"] is True
        assert attributes["sentry.release"] == "chat@3.1.0"
        # After the session's latest row, and never its status.
        assert attributes["session.sequence"] == 1797907165377.0
        assert "session.status" not in attributes

    def test_below_threshold_is_false(self, fetch: MagicMock, produce: MagicMock) -> None:
        fetch.return_value = None

        self.write(0.05)

        attributes = produce.call_args.kwargs["attributes"]
        assert attributes["classifier.user_frustrated"] == "false"
        assert attributes["classifier.matched"] == "false"
        assert "classifier.evidence" not in attributes

    def test_local_rules_say_so(self, fetch: MagicMock, produce: MagicMock) -> None:
        fetch.return_value = None
        with override_options({"telemetry-classifiers.fake-inference.enabled": True}):
            self.write(0.95)
        assert produce.call_args.kwargs["attributes"]["classifier.model"] == MODEL_LOCAL_RULES

    def test_praise_is_positive(self, fetch: MagicMock, produce: MagicMock) -> None:
        fetch.return_value = None
        self.write(0.95, key="conversation_user_praise")
        assert produce.call_args.kwargs["attributes"]["classifier.polarity"] == "positive"

    def test_no_session_no_row(self, fetch: MagicMock, produce: MagicMock) -> None:
        _, written = self.write(0.95, source=source(session_id=None))
        assert written is False
        fetch.assert_not_called()
        produce.assert_not_called()


@patch(f"{MODULE}.track_outcome")
@patch(f"{MODULE}.produce_enrichment_attributes")
@patch(f"{MODULE}.fetch_session_attributes", return_value=None)
class SessionVerdictBillingTest(TestCase):
    """With sessions-v2-ingest, a verdict row is one billed session item."""

    def write(self) -> bool:
        classifier = self.create_telemetry_classifier(
            project=self.project,
            name="User frustrated",
            result_attribute="user_frustrated",
            prebuilt_classifier_key="conversation_frustrated_user",
        )
        definition = resolve_prebuilt_definition("conversation_frustrated_user", "conversation")
        return write_session_verdict(classifier, definition, "conv-1", source(), 0.93)

    def test_not_billed_without_feature(
        self, fetch: MagicMock, produce: MagicMock, track: MagicMock
    ) -> None:
        with patch(f"{MODULE}.quotas.backend.consume") as consume:
            assert self.write() is True
        consume.assert_not_called()
        assert produce.call_args.kwargs["billed_category"] is None
        track.assert_not_called()

    def test_billed_as_session_item(
        self, fetch: MagicMock, produce: MagicMock, track: MagicMock
    ) -> None:
        with (
            self.feature("organizations:sessions-v2-ingest"),
            patch(f"{MODULE}.quotas.backend.consume", return_value=None) as consume,
        ):
            assert self.write() is True

        consume.assert_called_once_with(self.project, SESSION_ITEM_DATA_CATEGORY, quantity=1)
        # Snuba emits the accepted outcome from the item.
        assert produce.call_args.kwargs["billed_category"] == SESSION_ITEM_DATA_CATEGORY
        track.assert_not_called()

    def test_rate_limited_is_not_written(
        self, fetch: MagicMock, produce: MagicMock, track: MagicMock
    ) -> None:
        with (
            self.feature("organizations:sessions-v2-ingest"),
            patch(f"{MODULE}.quotas.backend.consume", return_value="project_abuse_limit"),
        ):
            assert self.write() is False

        produce.assert_not_called()
        fetch.assert_not_called()
        kwargs = track.call_args.kwargs
        assert kwargs["outcome"] == Outcome.RATE_LIMITED
        assert kwargs["reason"] == "project_abuse_limit"
        assert kwargs["category"] == SESSION_ITEM_DATA_CATEGORY
        assert kwargs["quantity"] == 1
        assert kwargs["org_id"] == self.organization.id
        assert kwargs["project_id"] == self.project.id
