from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
import responses
from django.db import IntegrityError, router, transaction
from django.test import override_settings
from redis.exceptions import RedisError
from requests.exceptions import HTTPError
from sentry_conventions.attributes import ATTRIBUTE
from sentry_protos.taskbroker.v1.taskbroker_pb2 import TaskActivation
from urllib3.response import HTTPResponse

from sentry.ai_monitoring.conversation_titles import (
    CONVERSATION_TITLE_ATTRIBUTE,
    MAX_USER_MESSAGE_CHARS,
    conversation_id_from_span,
    conversation_id_hash,
    custom_title_from_span,
    fallback_title_from_message,
    first_user_message_from_span,
    generate_conversation_title,
    generate_title_with_seer,
)
from sentry.ai_monitoring.grouptype import DeprecatedAIModelGroupType
from sentry.ai_monitoring.model_deprecations import (
    CACHE_KEY,
    LITELLM_URL,
    parse_litellm_deprecations,
)
from sentry.ai_monitoring.models import AIConversationMetadata, ConversationTitleSource
from sentry.ai_monitoring.tasks import (
    CONVERSATION_TITLE_ROLLOUT_RATE_OPTION,
    detect_deprecated_ai_models_for_organization,
    fetch_deprecated_ai_models,
    generate_ai_conversation_title,
    schedule_deprecated_ai_model_detection,
    spawn_conversation_title_generation,
    store_custom_ai_conversation_title,
)
from sentry.constants import ObjectStatus
from sentry.issues.json_schemas import validate_event_payload
from sentry.models.group import Group, GroupStatus
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.taskworker.adapters import ViewerContextHook
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.types.group import GroupSubStatus, PriorityLevel
from sentry.utils import json
from sentry.utils.cache import cache
from sentry.utils.cursored_scheduler import (
    BATCH_SIZE_CACHE_KEY_PREFIX,
    CURSOR_CACHE_KEY_PREFIX,
    CYCLE_START_CACHE_KEY_PREFIX,
    NEXT_CYCLE_START_CACHE_KEY_PREFIX,
    PK_LIST_CACHE_KEY_PREFIX,
    TICK_INTERVAL_CACHE_KEY_PREFIX,
)
from sentry.utils.redis import redis_clusters
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    decode_viewer_context,
    get_viewer_context,
)

TS = 1609455600.0


def _attr(value: Any) -> dict[str, Any]:
    return {"value": value, "type": "string"}


def make_gen_ai_span(
    *,
    project_id: int,
    conversation_id: str = "conv-1",
    start_timestamp: float = TS,
    messages: Any | None = None,
    omit_conversation_id: bool = False,
    omit_messages: bool = False,
    title: Any | None = None,
) -> dict[str, Any]:
    if messages is None:
        messages = json.dumps([{"role": "user", "content": "How do I reset my password?"}])

    attributes: dict[str, Any] = {}
    if not omit_conversation_id:
        attributes[ATTRIBUTE.GEN_AI_CONVERSATION_ID] = _attr(conversation_id)
    if not omit_messages:
        attributes[ATTRIBUTE.GEN_AI_INPUT_MESSAGES] = _attr(messages)
    if title is not None:
        attributes[CONVERSATION_TITLE_ATTRIBUTE] = _attr(title)

    return {
        "project_id": project_id,
        "start_timestamp": start_timestamp,
        "end_timestamp": start_timestamp + 1.0,
        "span_id": "abcdef0123456789",
        "trace_id": "d099bf9ad5a143cf8f83a98081d0ed3b",
        "attributes": attributes,
    }


def _ts(offset_seconds: float = 0.0) -> datetime:
    return datetime.fromtimestamp(TS + offset_seconds, tz=UTC)


class TitleHelpersTest(TestCase):
    def test_custom_title_from_span(self) -> None:
        for raw, expected in [
            ("  Support\n ticket\x00 ", "Support ticket"),
            ("a" * 300, "a" * 253 + "..."),
            (None, None),
            ("  ", None),
            ("[Filtered]", None),
            (42, None),
        ]:
            with self.subTest(raw=raw):
                span = make_gen_ai_span(project_id=1, title=raw)
                assert custom_title_from_span(span) == expected

    def test_conversation_id_from_span(self) -> None:
        assert (
            conversation_id_from_span(make_gen_ai_span(project_id=1, conversation_id="  abc  "))
            == "abc"
        )
        assert (
            conversation_id_from_span(make_gen_ai_span(project_id=1, omit_conversation_id=True))
            is None
        )
        assert (
            conversation_id_from_span(make_gen_ai_span(project_id=1, conversation_id="  ")) is None
        )

    def test_first_user_message_prefers_latest_input_message(self) -> None:
        span = make_gen_ai_span(
            project_id=1,
            messages=json.dumps(
                [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "earlier input"},
                    {"role": "user", "content": "latest input"},
                ]
            ),
        )
        assert first_user_message_from_span(span) == "latest input"

    def test_first_user_message_from_structured_messages(self) -> None:
        span = make_gen_ai_span(
            project_id=1,
            messages=[
                {"role": "system", "content": "System context"},
                {"role": "user", "content": "Help me"},
            ],
        )

        assert first_user_message_from_span(span) == "Help me"

    def test_first_user_message_missing(self) -> None:
        assert (
            first_user_message_from_span(make_gen_ai_span(project_id=1, omit_messages=True)) is None
        )

    def test_first_user_message_skips_privacy_filtered(self) -> None:
        assert (
            first_user_message_from_span(make_gen_ai_span(project_id=1, messages="[Filtered]"))
            is None
        )
        assert (
            first_user_message_from_span(
                make_gen_ai_span(
                    project_id=1,
                    messages=json.dumps([{"role": "user", "content": "[Filtered]"}]),
                )
            )
            is None
        )

    def test_fallback_title_truncates_words_and_length(self) -> None:
        assert fallback_title_from_message("hello world") == "hello world"

        long_words = " ".join(f"word{i}" for i in range(30))
        truncated = fallback_title_from_message(long_words)
        assert truncated.endswith("...")
        assert truncated.startswith("word0 word1")
        assert "word12" not in truncated

        clamped = fallback_title_from_message("x" * 500)
        assert len(clamped) <= 256
        assert clamped.endswith("...")

    @patch("sentry.ai_monitoring.conversation_titles.run_oneshot")
    def test_generate_title_with_seer_uses_oneshot(self, mock_run: MagicMock) -> None:
        mock_run.return_value = {"title": '  "Help me login"  '}

        assert generate_title_with_seer("I cannot log in", self.organization) == "Help me login"
        mock_run.assert_called_once_with(
            "conversation_title",
            {"first_user_message": "I cannot log in"},
            self.organization,
            timeout=20,
        )

    @patch("sentry.ai_monitoring.conversation_titles.run_oneshot", return_value={})
    def test_generate_title_with_seer_empty_result(self, mock_run: MagicMock) -> None:
        assert generate_title_with_seer("msg", self.organization) is None

    @patch("sentry.ai_monitoring.conversation_titles.run_oneshot")
    def test_generate_conversation_title_falls_back(self, mock_run: MagicMock) -> None:
        mock_run.side_effect = Exception("boom")
        assert (
            generate_conversation_title("How do I reset my password today?", self.organization)
            == "How do I reset my password today?"
        )

    @patch("sentry.ai_monitoring.conversation_titles.run_oneshot")
    def test_generate_conversation_title_caches_by_org_and_message(
        self, mock_run: MagicMock
    ) -> None:
        mock_run.side_effect = [{"title": "First"}, {"title": "Second"}, {"title": "Third"}]
        other_org = self.create_organization()

        assert generate_conversation_title("hello", self.organization) == "First"
        assert generate_conversation_title("hello", self.organization) == "First"
        assert generate_conversation_title("goodbye", self.organization) == "Second"
        assert generate_conversation_title("hello", other_org) == "Third"
        assert mock_run.call_count == 3

    @patch("sentry.ai_monitoring.conversation_titles.run_oneshot")
    def test_generate_conversation_title_does_not_cache_fallback(self, mock_run: MagicMock) -> None:
        mock_run.side_effect = [RuntimeError("down"), {"title": "From Seer"}]

        assert generate_conversation_title("hello there", self.organization) == "hello there"
        assert generate_conversation_title("hello there", self.organization) == "From Seer"

    @patch("sentry.ai_monitoring.conversation_titles.redis_clusters")
    @patch(
        "sentry.ai_monitoring.conversation_titles.run_oneshot", return_value={"title": "From Seer"}
    )
    def test_generate_conversation_title_survives_redis_failure(
        self, mock_run: MagicMock, mock_clusters: MagicMock
    ) -> None:
        mock_clusters.get.return_value.get.side_effect = RedisError("down")
        mock_clusters.get.return_value.set.side_effect = RedisError("down")

        assert generate_conversation_title("hello", self.organization) == "From Seer"


class GenerateAIConversationTitleTaskTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({CONVERSATION_TITLE_ROLLOUT_RATE_OPTION: 1.0}))
        self.project = self.create_project()

    def _task_kwargs(self, **kwargs: Any) -> dict[str, Any]:
        """Defaults for generate_ai_conversation_title; override per test."""
        return {
            "project_id": self.project.id,
            "conversation_id": "conv-1",
            "first_user_message": "How do I reset my password?",
            "source_timestamp": TS,
            **kwargs,
        }

    def _create_metadata(
        self,
        *,
        title: str,
        source_timestamp: datetime,
        conversation_id: str = "conv-1",
    ) -> AIConversationMetadata:
        return AIConversationMetadata.objects.create(
            project=self.project,
            conversation_id=conversation_id,
            conversation_id_hash=conversation_id_hash(conversation_id),
            title=title,
            title_source_timestamp=source_timestamp,
        )

    def _row(self, conversation_id: str = "conv-1") -> AIConversationMetadata:
        return AIConversationMetadata.objects.get(
            project=self.project,
            conversation_id_hash=conversation_id_hash(conversation_id),
        )

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="AI Title")
    def test_creates_metadata_row(self, mock_generate: MagicMock) -> None:
        generate_ai_conversation_title(**self._task_kwargs())

        row = self._row()
        assert row.conversation_id == "conv-1"
        assert row.conversation_id_hash == conversation_id_hash("conv-1")
        assert row.title == "AI Title"
        assert row.title_source_timestamp == _ts()
        mock_generate.assert_called_once_with(
            "How do I reset my password?", self.project.organization
        )

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="AI Title")
    def test_stores_clamped_conversation_id_and_hashes_full(self, mock_generate: MagicMock) -> None:
        long_id = "c" * 3000
        generate_ai_conversation_title(**self._task_kwargs(conversation_id=long_id))

        row = self._row(long_id)
        assert row.conversation_id == "c" * 2045 + "..."
        assert row.conversation_id_hash == conversation_id_hash(long_id)
        mock_generate.assert_called_once()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Later Title")
    def test_skips_when_existing_title_is_earlier(self, mock_generate: MagicMock) -> None:
        earlier = _ts()
        metadata = self._create_metadata(title="Earlier Title", source_timestamp=earlier)
        stale_date_updated = datetime.now(UTC) - timedelta(days=1)
        AIConversationMetadata.objects.filter(id=metadata.id).update(
            date_updated=stale_date_updated
        )

        generate_ai_conversation_title(**self._task_kwargs(source_timestamp=TS + 60))

        row = self._row()
        assert row.title == "Earlier Title"
        assert row.title_source_timestamp == earlier
        assert row.date_updated > stale_date_updated
        mock_generate.assert_not_called()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Same Ts Title")
    def test_equal_timestamp_keeps_existing(self, mock_generate: MagicMock) -> None:
        self._create_metadata(title="Original", source_timestamp=_ts())

        generate_ai_conversation_title(**self._task_kwargs())
        assert self._row().title == "Original"
        mock_generate.assert_not_called()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Earlier Title")
    def test_supersedes_when_source_is_strictly_earlier(self, mock_generate: MagicMock) -> None:
        self._create_metadata(title="Later Turn Title", source_timestamp=_ts(60))

        generate_ai_conversation_title(**self._task_kwargs())

        row = self._row()
        assert row.title == "Earlier Title"
        assert row.title_source_timestamp == _ts()
        mock_generate.assert_called_once()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title")
    def test_discards_after_seer_if_earlier_row_appeared(self, mock_generate: MagicMock) -> None:
        """
        Race: phase 1 saw no row, Seer ran, but another worker wrote a strictly
        earlier source before phase 3 — our title must be discarded.
        """
        earlier_ts = _ts(-10)

        def seer_side_effect(message: str, _organization: Any) -> str:
            self._create_metadata(title="Concurrent Earlier", source_timestamp=earlier_ts)
            return "My Title"

        mock_generate.side_effect = seer_side_effect
        generate_ai_conversation_title(**self._task_kwargs())

        row = self._row()
        assert row.title == "Concurrent Earlier"
        assert row.title_source_timestamp == earlier_ts

    def _store_custom_title(self, title: str, source_timestamp: float = TS) -> None:
        store_custom_ai_conversation_title(
            project_id=self.project.id,
            conversation_id="conv-1",
            title=title,
            source_timestamp=source_timestamp,
        )

    def test_latest_custom_title_wins_regardless_of_processing_order(self) -> None:
        self._store_custom_title("First", TS)
        self._store_custom_title("Renamed", TS + 60)
        self._store_custom_title("Processed late", TS + 30)

        row = self._row()
        assert row.title == "Renamed"
        assert row.title_source == ConversationTitleSource.CUSTOM
        assert row.title_source_timestamp == _ts(60)

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="AI Title")
    def test_custom_title_replaces_generated_and_stops_generation(
        self, mock_generate: MagicMock
    ) -> None:
        generate_ai_conversation_title(**self._task_kwargs())
        assert self._row().title == "AI Title"

        self._store_custom_title("Custom", TS - 30)
        mock_generate.reset_mock()

        # Neither later nor earlier messages bring a generated title back.
        generate_ai_conversation_title(**self._task_kwargs(source_timestamp=TS + 60))
        generate_ai_conversation_title(**self._task_kwargs(source_timestamp=TS - 60))

        row = self._row()
        assert row.title == "Custom"
        assert row.title_source_timestamp == _ts(-30)
        mock_generate.assert_not_called()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title")
    def test_custom_title_survives_generation_in_flight(self, mock_generate: MagicMock) -> None:
        def seer_side_effect(message: str, _organization: Any) -> str:
            self._store_custom_title("Custom", TS + 60)
            return "AI Title"

        mock_generate.side_effect = seer_side_effect
        generate_ai_conversation_title(**self._task_kwargs())

        assert self._row().title == "Custom"

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Unused")
    def test_skips_missing_project(self, mock_generate: MagicMock) -> None:
        generate_ai_conversation_title(**self._task_kwargs(project_id=999999999))
        assert AIConversationMetadata.objects.count() == 0
        mock_generate.assert_not_called()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Unused")
    def test_skips_when_hide_ai_features(self, mock_generate: MagicMock) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        generate_ai_conversation_title(**self._task_kwargs())
        assert AIConversationMetadata.objects.count() == 0
        mock_generate.assert_not_called()

    @patch("sentry.ai_monitoring.tasks.generate_conversation_title", return_value="Unused")
    def test_skips_when_not_in_rollout(self, mock_generate: MagicMock) -> None:
        with override_options({CONVERSATION_TITLE_ROLLOUT_RATE_OPTION: 0.0}):
            generate_ai_conversation_title(**self._task_kwargs())
        assert AIConversationMetadata.objects.count() == 0
        mock_generate.assert_not_called()

    def test_unique_constraint_project_conversation_hash(self) -> None:
        h = conversation_id_hash("same")
        self._create_metadata(
            title="One", source_timestamp=datetime.now(UTC), conversation_id="same"
        )
        with (
            pytest.raises(IntegrityError),
            transaction.atomic(router.db_for_write(AIConversationMetadata)),
        ):
            AIConversationMetadata.objects.create(
                project=self.project,
                conversation_id="same",
                conversation_id_hash=h,
                title="Two",
                title_source_timestamp=datetime.now(UTC) + timedelta(seconds=1),
            )


DELAY = "sentry.ai_monitoring.tasks.generate_ai_conversation_title.delay"
CUSTOM_DELAY = "sentry.ai_monitoring.tasks.store_custom_ai_conversation_title.delay"


def _user_messages(content: str) -> str:
    return json.dumps([{"role": "user", "content": content}])


class SpawnConversationTitleGenerationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()

    @override_settings(
        SEER_API_SHARED_SECRET="viewer-context-test-secret",
    )
    @patch("sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen")
    @patch(DELAY)
    def test_propagates_system_viewer_context_to_seer(
        self, mock_delay: MagicMock, mock_urlopen: MagicMock
    ) -> None:
        activations: list[TaskActivation] = []
        dispatched_kwargs: list[dict[str, Any]] = []

        def capture_dispatch(**kwargs: Any) -> None:
            dispatched_kwargs.append(kwargs)
            task = cast(Any, generate_ai_conversation_title).__wrapped__
            activations.append(task.create_activation(args=[], kwargs=kwargs))

        mock_delay.side_effect = capture_dispatch
        mock_urlopen.return_value = HTTPResponse(
            orjson.dumps({"result": {"title": "Password Reset Guidance"}}), status=200
        )

        with override_options({CONVERSATION_TITLE_ROLLOUT_RATE_OPTION: 1.0}):
            spawn_conversation_title_generation(
                [make_gen_ai_span(project_id=self.project.id)], self.project
            )

            assert len(activations) == 1
            assert get_viewer_context() is None
            with ViewerContextHook().on_execute(dict(activations[0].headers)):
                generate_ai_conversation_title(**dispatched_kwargs[0])

        viewer_context = decode_viewer_context(
            mock_urlopen.call_args.kwargs["headers"]["X-Viewer-Context"],
            key="viewer-context-test-secret",
        )
        assert viewer_context == ViewerContext(
            actor=Actor(type=ActorType.SYSTEM),
            organization_id=self.project.organization_id,
            project_id=self.project.id,
        )
        assert get_viewer_context() is None

    @patch(DELAY)
    def test_enqueues_earliest_span_per_conversation(self, mock_delay: MagicMock) -> None:
        # Many spans share one conversation in a segment; only the earliest is enqueued.
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(
                    project_id=self.project.id,
                    start_timestamp=TS + 60,
                    messages=_user_messages("later"),
                ),
                make_gen_ai_span(
                    project_id=self.project.id,
                    start_timestamp=TS,
                    messages=_user_messages("earliest"),
                ),
                make_gen_ai_span(
                    project_id=self.project.id,
                    start_timestamp=TS + 30,
                    messages=_user_messages("middle"),
                ),
            ],
            self.project,
        )

        mock_delay.assert_called_once_with(
            project_id=self.project.id,
            conversation_id="conv-1",
            first_user_message="earliest",
            source_timestamp=TS,
        )

    @patch(DELAY)
    def test_enqueues_once_per_conversation(self, mock_delay: MagicMock) -> None:
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(project_id=self.project.id, conversation_id="a"),
                make_gen_ai_span(project_id=self.project.id, conversation_id="b"),
            ],
            self.project,
        )

        assert mock_delay.call_count == 2
        assert {c.kwargs["conversation_id"] for c in mock_delay.call_args_list} == {"a", "b"}

    @patch(DELAY)
    def test_skips_spans_without_conversation_or_message(self, mock_delay: MagicMock) -> None:
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(project_id=self.project.id, omit_conversation_id=True),
                make_gen_ai_span(project_id=self.project.id, omit_messages=True),
                make_gen_ai_span(project_id=self.project.id, messages="[Filtered]"),
            ],
            self.project,
        )
        mock_delay.assert_not_called()

    @patch(CUSTOM_DELAY)
    @patch(DELAY)
    def test_stores_latest_custom_title_instead_of_generating(
        self, mock_delay: MagicMock, mock_custom_delay: MagicMock
    ) -> None:
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(project_id=self.project.id, start_timestamp=TS + 30),
                make_gen_ai_span(
                    project_id=self.project.id, start_timestamp=TS + 60, title="Renamed"
                ),
                make_gen_ai_span(
                    project_id=self.project.id, start_timestamp=TS + 45, title="First"
                ),
                make_gen_ai_span(project_id=self.project.id, start_timestamp=TS),
                make_gen_ai_span(project_id=self.project.id, conversation_id="untitled"),
            ],
            self.project,
        )

        mock_custom_delay.assert_called_once_with(
            project_id=self.project.id,
            conversation_id="conv-1",
            title="Renamed",
            source_timestamp=TS + 60,
        )
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["conversation_id"] == "untitled"

    @patch(CUSTOM_DELAY)
    @patch(DELAY)
    def test_stores_custom_title_without_messages_or_ai_features(
        self, mock_delay: MagicMock, mock_custom_delay: MagicMock
    ) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        spawn_conversation_title_generation(
            [make_gen_ai_span(project_id=self.project.id, omit_messages=True, title="Custom")],
            self.project,
        )

        mock_custom_delay.assert_called_once()
        mock_delay.assert_not_called()

    @patch(DELAY)
    def test_clamps_user_message_before_enqueue(self, mock_delay: MagicMock) -> None:
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(
                    project_id=self.project.id,
                    messages=_user_messages("a" * (MAX_USER_MESSAGE_CHARS + 100)),
                )
            ],
            self.project,
        )
        assert len(mock_delay.call_args.kwargs["first_user_message"]) == MAX_USER_MESSAGE_CHARS

    @patch(DELAY)
    def test_hide_ai_features_returns_early(self, mock_delay: MagicMock) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        spawn_conversation_title_generation(
            [make_gen_ai_span(project_id=self.project.id)], self.project
        )
        mock_delay.assert_not_called()

    @patch(DELAY)
    @patch(
        "sentry.ai_monitoring.tasks.first_user_message_from_span",
        wraps=first_user_message_from_span,
    )
    def test_skips_message_extraction_for_later_spans(
        self, mock_extract: MagicMock, mock_delay: MagicMock
    ) -> None:
        # Earliest span arrives first; later same-conversation spans must not pay
        # the message-extraction cost.
        spawn_conversation_title_generation(
            [
                make_gen_ai_span(
                    project_id=self.project.id,
                    start_timestamp=TS,
                    messages=_user_messages("earliest"),
                ),
                make_gen_ai_span(project_id=self.project.id, start_timestamp=TS + 30),
                make_gen_ai_span(project_id=self.project.id, start_timestamp=TS + 60),
            ],
            self.project,
        )
        assert mock_extract.call_count == 1
        mock_delay.assert_called_once()


DEPRECATED_MODEL_INGEST_FEATURE = "organizations:issue-deprecated-ai-model-ingest"


def _in_days(today: date, days: int) -> str:
    return (today + timedelta(days=days)).isoformat()


def _mock_deprecations(today: date) -> list[dict[str, Any]]:
    return [
        {
            "id": "gpt-4-0613--openai",
            "n": "GPT-4",
            "s": "gpt-4-0613",
            "p": "openai",
            "pn": "OpenAI",
            "d": _in_days(today, 5),
            "ids": ["gpt-4-0613"],
            "observed": "2024-01-02",
            "r": "gpt-4o",
            "ref": "https://example.com/deprecations",
            "rl": "example.com",
        },
        {"p": "azure", "pn": "Azure OpenAI", "d": _in_days(today, 60), "ids": ["azure/gpt-5.2"]},
        # Outside the horizon: already shut down, shutting down today, and too far off.
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, -30), "ids": ["gpt-3.5-turbo-0301"]},
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, 0), "ids": ["gpt-4-0314"]},
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, 91), "ids": ["gpt-4.1"]},
    ]


UPCOMING = [("azure", "gpt-5.2"), ("openai", "gpt-4-0613")]


def _cached() -> list[tuple[str, str]]:
    return sorted((item["platform"], item["model_id"]) for item in cache.get(CACHE_KEY))


def _cache_deprecations(today: date) -> None:
    deprecations = parse_litellm_deprecations(_mock_deprecations(today))
    # Cached for as long as a real fetch caches it, since tests move the clock days ahead.
    ttl = int(timedelta(days=7).total_seconds())
    cache.set(CACHE_KEY, [deprecations[key].serialize() for key in UPCOMING], ttl)


class FetchDeprecatedAIModelsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.today = datetime.now(UTC).date()
        _cache_deprecations(self.today)

    @responses.activate
    @patch("sentry.ai_monitoring.tasks.sentry_sdk.capture_message")
    def test_reports_an_empty_list(self, mock_capture: MagicMock) -> None:
        responses.add(responses.GET, LITELLM_URL, json=[])

        fetch_deprecated_ai_models()

        mock_capture.assert_called_once_with(
            "LiteLLM's deprecated models list is empty", level="warning"
        )

        # Detection keeps the last good copy meanwhile.
        assert _cached() == UPCOMING

    @responses.activate
    def test_raises_to_retry_when_the_fetch_fails(self) -> None:
        responses.add(responses.GET, LITELLM_URL, status=500)

        with pytest.raises(HTTPError):
            fetch_deprecated_ai_models()

        # Detection keeps the last good copy meanwhile.
        assert _cached() == UPCOMING

    @responses.activate
    def test_caches_an_empty_list_when_nothing_shuts_down_soon(self) -> None:
        cache.delete(CACHE_KEY)
        far_off = {"p": "openai", "d": _in_days(self.today, 200), "ids": ["gpt-4.1"]}
        responses.add(responses.GET, LITELLM_URL, json=[far_off])

        fetch_deprecated_ai_models()

        assert cache.get(CACHE_KEY) == []

    @responses.activate
    @override_settings(SENTRY_AIR_GAP=True)
    def test_does_nothing_when_air_gapped(self) -> None:
        cache.delete(CACHE_KEY)

        fetch_deprecated_ai_models()

        assert len(responses.calls) == 0


class ScheduleDeprecatedAIModelDetectionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        _cache_deprecations(self.today.date())
        scheduler_name = "deprecated_ai_model_detection"
        for prefix in (
            CURSOR_CACHE_KEY_PREFIX,
            BATCH_SIZE_CACHE_KEY_PREFIX,
            CYCLE_START_CACHE_KEY_PREFIX,
            TICK_INTERVAL_CACHE_KEY_PREFIX,
            NEXT_CYCLE_START_CACHE_KEY_PREFIX,
        ):
            cache.delete(f"{prefix}:{scheduler_name}")
        redis_clusters.get("default").delete(f"{PK_LIST_CACHE_KEY_PREFIX}:{scheduler_name}")
        self._add_agent_project(self.organization)

    def _add_agent_project(self, organization: Organization) -> None:
        project = self.create_project(organization=organization)
        project.flags.has_insights_agent_monitoring = True
        project.save()

    def _tick(self, at: datetime) -> list[int]:
        with (
            freeze_time(at),
            patch(
                "sentry.ai_monitoring.tasks.detect_deprecated_ai_models_for_organization.delay"
            ) as mock_delay,
        ):
            schedule_deprecated_ai_model_detection()
        return [c.args[0] for c in mock_delay.call_args_list]

    def _ticks(self, *offsets: timedelta) -> list[list[int]]:
        return [self._tick(self.today + offset) for offset in offsets]

    def test_dispatches_each_organization_with_agent_projects_once_a_day(self) -> None:
        # Several agent projects in one organization still mean one task.
        self._add_agent_project(self.organization)
        # Organizations without agent projects, or inactive ones, aren't dispatched.
        self.create_project(organization=self.create_organization())
        inactive = self.create_organization()
        self._add_agent_project(inactive)
        inactive.update(status=OrganizationStatus.PENDING_DELETION)

        assert self._ticks(
            timedelta(minutes=0),
            timedelta(minutes=1),
            timedelta(hours=12),
            timedelta(hours=23, minutes=59),
            timedelta(days=1),
        ) == [[self.organization.id], [], [], [], [self.organization.id]]

    def test_spreads_organizations_over_the_day(self) -> None:
        ids = [self.organization.id]
        for _ in range(2):
            organization = self.create_organization()
            self._add_agent_project(organization)
            ids.append(organization.id)
        ids.sort()

        # Fewer organizations than ticks in a day: one per tick, then none until tomorrow.
        assert self._ticks(
            timedelta(minutes=0),
            timedelta(minutes=1),
            timedelta(minutes=2),
            timedelta(minutes=3),
            timedelta(hours=23, minutes=59),
        ) == [[ids[0]], [ids[1]], [ids[2]], [], []]

    def test_does_nothing_when_nothing_shuts_down_soon(self) -> None:
        cache.set(CACHE_KEY, [], 3600)

        assert self._ticks(timedelta(minutes=0), timedelta(minutes=1)) == [[], []]


@pytest.mark.snuba
class DetectDeprecatedAIModelsForOrganizationTest(TestCase, SnubaTestCase, SpanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.today = datetime.now(UTC).date()
        _cache_deprecations(self.today)
        self.project.flags.has_insights_agent_monitoring = True
        self.project.save()

    def _store_gen_ai_span(
        self,
        model: str,
        provider: str = "openai",
        project: Project | None = None,
        start_ts: datetime | None = None,
    ) -> dict[str, Any]:
        span = self.create_span(
            {
                "description": "chat",
                "sentry_tags": {"op": "gen_ai.chat"},
                "data": {"gen_ai.request.model": model, "gen_ai.provider.name": provider},
            },
            project=project or self.project,
            start_ts=start_ts or before_now(hours=1),
        )
        self.store_spans([span])
        return span

    def _detect(self) -> None:
        with self.feature(DEPRECATED_MODEL_INGEST_FEATURE):
            detect_deprecated_ai_models_for_organization(self.organization.id)

    def _resolve_deprecated_model_issue(self, resolved_at: datetime) -> Group:
        self._store_gen_ai_span("gpt-4-0613", start_ts=resolved_at - timedelta(minutes=30))
        self._detect()
        group = Group.objects.get(project=self.project, type=DeprecatedAIModelGroupType.type_id)
        group.update(
            status=GroupStatus.RESOLVED,
            substatus=None,
            resolved_at=resolved_at,
            active_at=resolved_at - timedelta(hours=1),
        )
        return group

    def test_calls_before_the_issue_was_resolved_dont_reopen_it(self) -> None:
        group = self._resolve_deprecated_model_issue(before_now(minutes=30))

        self._detect()

        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED

    def test_calls_after_the_issue_was_resolved_reopen_it(self) -> None:
        resolved_at = before_now(minutes=30)
        self._store_gen_ai_span("gpt-4-0613", start_ts=resolved_at + timedelta(minutes=10))
        group = self._resolve_deprecated_model_issue(resolved_at)

        self._detect()

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.REGRESSED

    def test_calls_reopen_an_issue_resolved_before_the_lookback(self) -> None:
        self._store_gen_ai_span("gpt-4-0613")
        self._detect()
        group = Group.objects.get(project=self.project, type=DeprecatedAIModelGroupType.type_id)
        resolved_at = before_now(days=2)
        group.update(
            status=GroupStatus.RESOLVED,
            substatus=None,
            resolved_at=resolved_at,
            active_at=resolved_at - timedelta(hours=1),
        )

        self._detect()

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.REGRESSED

    def test_rows_with_no_calls_since_the_resolve_are_dropped(self) -> None:
        resolved_at = before_now(minutes=30)
        self._store_gen_ai_span(
            "gpt-4-0613", provider="openai.chat", start_ts=resolved_at + timedelta(minutes=10)
        )
        self._resolve_deprecated_model_issue(resolved_at)

        with patch(
            "sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka"
        ) as mock_produce:
            self._detect()

        (call,) = mock_produce.call_args_list
        assert call.kwargs["occurrence"].evidence_data["span_count"] == 1

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_creates_issue_for_deprecated_model(self, mock_produce: MagicMock) -> None:
        span = self._store_gen_ai_span("openai/gpt-4-0613")
        self._store_gen_ai_span("gpt-4o")

        self._detect()

        assert mock_produce.call_count == 1
        occurrence = mock_produce.call_args.kwargs["occurrence"]
        assert occurrence.type == DeprecatedAIModelGroupType
        assert occurrence.project_id == self.project.id
        assert occurrence.fingerprint == ["deprecated-ai-model:openai:gpt-4-0613"]
        assert occurrence.culprit == "gpt-4-0613"
        shutdown = self.today + timedelta(days=5)
        assert occurrence.issue_title == (
            f"gpt-4-0613 shuts down on {shutdown:%b} {shutdown.day}, {shutdown.year}"
        )
        assert occurrence.priority == PriorityLevel.HIGH
        assert occurrence.level == "fatal"
        assert occurrence.evidence_data["reported_model"] == "openai/gpt-4-0613"
        assert occurrence.evidence_data["span_count"] == 1
        event_data = mock_produce.call_args.kwargs["event_data"]
        assert event_data["contexts"]["trace"]["trace_id"] == span["trace_id"]

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_calls_under_several_names_go_to_one_issue(self, mock_produce: MagicMock) -> None:
        # One code path calls the model through LiteLLM, another through the OpenAI SDK.
        self._store_gen_ai_span("openai/gpt-4-0613")
        self._store_gen_ai_span("gpt-4-0613")

        self._detect()

        occurrences = [c.kwargs["occurrence"] for c in mock_produce.call_args_list]
        assert sorted(o.evidence_data["reported_model"] for o in occurrences) == [
            "gpt-4-0613",
            "openai/gpt-4-0613",
        ]
        assert [o.fingerprint for o in occurrences] == [
            ["deprecated-ai-model:openai:gpt-4-0613"],
            ["deprecated-ai-model:openai:gpt-4-0613"],
        ]

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_sends_a_valid_event_for_a_project_without_platform(
        self, mock_produce: MagicMock
    ) -> None:
        self.project.update(platform=None)
        self._store_gen_ai_span("gpt-4-0613")

        self._detect()

        event_data = mock_produce.call_args.kwargs["event_data"]
        assert event_data["platform"] == "other"
        # The occurrence consumer drops events that fail this.
        validate_event_payload(event_data)

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_host_retirement_only_matches_calls_through_the_host(
        self, mock_produce: MagicMock
    ) -> None:
        # Only Azure retires gpt-5.2, so the call to OpenAI's API doesn't count.
        self._store_gen_ai_span("gpt-5.2", provider="openai")
        self._store_gen_ai_span("gpt-5.2", provider="azure-openai-chat")

        self._detect()

        assert mock_produce.call_count == 1
        occurrence = mock_produce.call_args.kwargs["occurrence"]
        assert occurrence.culprit == "gpt-5.2"
        assert occurrence.fingerprint == ["deprecated-ai-model:azure:gpt-5.2"]
        assert occurrence.evidence_data["provider"] == "Azure OpenAI"
        assert occurrence.evidence_data["span_count"] == 1

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_skips_projects_without_agent_monitoring(self, mock_produce: MagicMock) -> None:
        other = self.create_project(organization=self.organization)
        inactive = self.create_project(organization=self.organization)
        inactive.flags.has_insights_agent_monitoring = True
        inactive.status = ObjectStatus.PENDING_DELETION
        inactive.save()
        self._store_gen_ai_span("gpt-4-0613", project=other)
        self._store_gen_ai_span("gpt-4-0613", project=inactive)

        self._detect()

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.tasks.MAX_MODEL_CALL_ROWS", 1)
    @patch("sentry.ai_monitoring.tasks.logger")
    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_logs_when_an_organization_has_too_many_models(
        self, mock_produce: MagicMock, mock_logger: MagicMock
    ) -> None:
        self._store_gen_ai_span("gpt-4-0613")

        self._detect()

        mock_logger.warning.assert_called_once_with(
            "ai_model_deprecations.detection.too_many_models",
            extra={"organization_id": self.organization.id},
        )

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_does_nothing_without_feature(self, mock_produce: MagicMock) -> None:
        self._store_gen_ai_span("gpt-4-0613")

        detect_deprecated_ai_models_for_organization(self.organization.id)

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_does_nothing_without_deprecations(self, mock_produce: MagicMock) -> None:
        # The list can expire between dispatch and the organization's turn.
        self._store_gen_ai_span("gpt-4-0613")
        cache.delete(CACHE_KEY)

        self._detect()

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.model_deprecation_detection.produce_occurrence_to_kafka")
    def test_skips_inactive_organizations(self, mock_produce: MagicMock) -> None:
        self._store_gen_ai_span("gpt-4-0613")
        self.organization.update(status=OrganizationStatus.PENDING_DELETION)

        self._detect()

        assert not mock_produce.called
