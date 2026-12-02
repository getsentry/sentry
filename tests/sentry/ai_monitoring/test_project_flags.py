from unittest import mock

from sentry.ai_monitoring.project_flags import record_ai_project_flags
from sentry.signals import first_ai_agent_span_received, first_ai_conversation_received
from sentry.testutils.cases import TestCase


class RecordAiProjectFlagsTest(TestCase):
    def test_llm_only_spans_set_no_flags(self) -> None:
        record_ai_project_flags(
            self.project,
            [
                {"gen_ai.operation.type": {"type": "string", "value": "ai_client"}},
                {"gen_ai.conversation.id": {"type": "string", "value": "   "}},
            ],
        )

        self.project.refresh_from_db()
        assert not self.project.flags.has_ai_agent_spans
        assert not self.project.flags.has_ai_conversations

    def test_span_attributes_set_flags(self) -> None:
        record_ai_project_flags(
            self.project,
            [
                {"gen_ai.operation.type": {"type": "string", "value": "agent"}},
                {"gen_ai.conversation.id": {"type": "string", "value": "conv-1"}},
            ],
        )

        self.project.refresh_from_db()
        assert self.project.flags.has_ai_agent_spans
        assert self.project.flags.has_ai_conversations

    def test_transaction_span_data_sets_flags(self) -> None:
        record_ai_project_flags(
            self.project,
            [{"gen_ai.operation.type": "agent", "gen_ai.conversation.id": "conv-1"}],
        )

        self.project.refresh_from_db()
        assert self.project.flags.has_ai_agent_spans
        assert self.project.flags.has_ai_conversations

    def test_signals_are_sent_once(self) -> None:
        agent_receiver = mock.Mock()
        conversation_receiver = mock.Mock()
        first_ai_agent_span_received.connect(agent_receiver, weak=False)
        first_ai_conversation_received.connect(conversation_receiver, weak=False)
        self.addCleanup(first_ai_agent_span_received.disconnect, agent_receiver)
        self.addCleanup(first_ai_conversation_received.disconnect, conversation_receiver)
        spans = [{"gen_ai.operation.type": "agent", "gen_ai.conversation.id": "conv-1"}]

        record_ai_project_flags(self.project, spans)
        record_ai_project_flags(self.project, spans)

        assert agent_receiver.call_count == 1
        assert conversation_receiver.call_count == 1
