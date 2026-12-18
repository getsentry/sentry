from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
import responses
from django.db import IntegrityError, router, transaction
from django.test import override_settings
from sentry_conventions.attributes import ATTRIBUTE
from sentry_protos.taskbroker.v1.taskbroker_pb2 import TaskActivation
from urllib3.response import HTTPResponse

from sentry.ai_monitoring.conversation_titles import (
    MAX_USER_MESSAGE_CHARS,
    conversation_id_from_span,
    conversation_id_hash,
    fallback_title_from_message,
    first_user_message_from_span,
    generate_conversation_title,
    generate_title_with_seer,
)
from sentry.ai_monitoring.grouptype import DeprecatedAIModelGroupType
from sentry.ai_monitoring.model_deprecations import (
    CACHE_KEY,
    CACHE_TTL,
    LITELLM_URL,
    get_deprecations,
)
from sentry.ai_monitoring.models import AIConversationMetadata
from sentry.ai_monitoring.tasks import (
    CONVERSATION_TITLE_ROLLOUT_RATE_OPTION,
    NoDeprecationsError,
    detect_deprecated_ai_models_for_organization,
    generate_ai_conversation_title,
    refresh_deprecated_ai_models,
    schedule_deprecated_ai_model_detection,
    spawn_conversation_title_generation,
)
from sentry.issues.json_schemas import validate_event_payload
from sentry.models.organization import Organization, OrganizationStatus
from sentry.taskworker.adapters import ViewerContextHook
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.types.group import PriorityLevel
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
) -> dict[str, Any]:
    if messages is None:
        messages = json.dumps([{"role": "user", "content": "How do I reset my password?"}])

    attributes: dict[str, Any] = {}
    if not omit_conversation_id:
        attributes[ATTRIBUTE.GEN_AI_CONVERSATION_ID] = _attr(conversation_id)
    if not omit_messages:
        attributes[ATTRIBUTE.GEN_AI_INPUT_MESSAGES] = _attr(messages)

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
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, 60), "ids": ["not a model id"]},
        # Outside the horizon: already shut down, shutting down today, and too far off.
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, -30), "ids": ["gpt-3.5-turbo-0301"]},
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, 0), "ids": ["gpt-4-0314"]},
        {"p": "openai", "pn": "OpenAI", "d": _in_days(today, 91), "ids": ["gpt-4.1"]},
    ]


UPCOMING = [("azure", "gpt-5.2"), (None, "gpt-4-0613")]


def _cache_deprecations(today: date) -> None:
    cache.set(CACHE_KEY, _mock_deprecations(today), CACHE_TTL)


class RefreshDeprecatedAIModelsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.today = datetime.now(UTC).date()
        _cache_deprecations(self.today)

    @responses.activate
    def test_caches_the_entries_within_the_horizon(self) -> None:
        cache.delete(CACHE_KEY)
        responses.add(responses.GET, LITELLM_URL, json=_mock_deprecations(self.today))

        refresh_deprecated_ai_models()

        assert sorted(get_deprecations(self.today) or {}, key=str) == UPCOMING
        assert [entry["ids"] for entry in cache.get(CACHE_KEY)] == [
            ["gpt-4-0613"],
            ["azure/gpt-5.2"],
            ["not a model id"],
        ]

    @responses.activate
    def test_keeps_last_good_copy_when_the_list_is_empty(self) -> None:
        responses.add(responses.GET, LITELLM_URL, json=[])

        refresh_deprecated_ai_models()

        assert sorted(get_deprecations(self.today) or {}, key=str) == UPCOMING

    @responses.activate
    def test_keeps_last_good_copy_when_the_fetch_fails(self) -> None:
        responses.add(responses.GET, LITELLM_URL, status=500)

        refresh_deprecated_ai_models()

        assert sorted(get_deprecations(self.today) or {}, key=str) == UPCOMING

    @responses.activate
    def test_raises_without_deprecations(self) -> None:
        cache.delete(CACHE_KEY)
        responses.add(responses.GET, LITELLM_URL, status=500)

        with pytest.raises(NoDeprecationsError):
            refresh_deprecated_ai_models()

    @responses.activate
    def test_does_not_raise_when_nothing_shuts_down_soon(self) -> None:
        cache.delete(CACHE_KEY)
        far_off = {"p": "openai", "d": _in_days(self.today, 200), "ids": ["gpt-4.1"]}
        responses.add(responses.GET, LITELLM_URL, json=[far_off])

        refresh_deprecated_ai_models()

        assert get_deprecations(self.today) == {}

    @responses.activate
    @override_settings(SENTRY_AIR_GAP=True)
    def test_does_nothing_when_air_gapped(self) -> None:
        cache.delete(CACHE_KEY)

        refresh_deprecated_ai_models()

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
        cache.set(CACHE_KEY, [], CACHE_TTL)

        assert self._ticks(timedelta(minutes=0), timedelta(minutes=1)) == [[], []]


@pytest.mark.snuba
class DetectDeprecatedAIModelsForOrganizationTest(TestCase, SnubaTestCase, SpanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.today = datetime.now(UTC).date()
        _cache_deprecations(self.today)
        self.project.flags.has_insights_agent_monitoring = True
        self.project.save()

    def _store_gen_ai_span(self, model: str, provider: str = "openai") -> dict[str, Any]:
        span = self.create_span(
            {
                "description": "chat",
                "sentry_tags": {"op": "gen_ai.chat"},
                "data": {"gen_ai.request.model": model, "gen_ai.provider.name": provider},
            },
            project=self.project,
            start_ts=before_now(hours=1),
        )
        self.store_spans([span])
        return span

    def _detect(self) -> None:
        with self.feature(DEPRECATED_MODEL_INGEST_FEATURE):
            detect_deprecated_ai_models_for_organization(self.organization.id)

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_creates_issue_for_deprecated_model(self, mock_produce: MagicMock) -> None:
        span = self._store_gen_ai_span("openai/gpt-4-0613")
        self._store_gen_ai_span("gpt-4o")

        self._detect()

        assert mock_produce.call_count == 1
        occurrence = mock_produce.call_args.kwargs["occurrence"]
        assert occurrence.type == DeprecatedAIModelGroupType
        assert occurrence.project_id == self.project.id
        assert occurrence.fingerprint == ["deprecated-ai-model:gpt-4-0613"]
        assert occurrence.culprit == "gpt-4-0613"
        assert occurrence.issue_title == (
            f"Agent calls gpt-4-0613, which shuts down on {_in_days(self.today, 5)}"
        )
        assert occurrence.priority == PriorityLevel.HIGH
        assert occurrence.level == "fatal"
        assert occurrence.evidence_data["reported_models"] == ["openai/gpt-4-0613"]
        assert occurrence.evidence_data["span_count"] == 1
        event_data = mock_produce.call_args.kwargs["event_data"]
        assert event_data["contexts"]["trace"]["trace_id"] == span["trace_id"]

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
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

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_host_retirement_only_matches_calls_through_the_host(
        self, mock_produce: MagicMock
    ) -> None:
        # Only Azure retires gpt-5.2, so the call to OpenAI's API doesn't count.
        self._store_gen_ai_span("gpt-5.2", provider="openai")
        self._store_gen_ai_span("gpt-5.2", provider="azure.ai.openai")

        self._detect()

        assert mock_produce.call_count == 1
        occurrence = mock_produce.call_args.kwargs["occurrence"]
        assert occurrence.culprit == "gpt-5.2"
        assert occurrence.evidence_data["provider"] == "Azure OpenAI"
        assert occurrence.evidence_data["span_count"] == 1

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_leaves_issue_open_when_model_is_no_longer_called(
        self, mock_produce: MagicMock
    ) -> None:
        self.create_group(
            project=self.project,
            type=DeprecatedAIModelGroupType.type_id,
            culprit="gpt-4-0613",
        )

        self._detect()

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_does_nothing_without_feature(self, mock_produce: MagicMock) -> None:
        self._store_gen_ai_span("gpt-4-0613")

        detect_deprecated_ai_models_for_organization(self.organization.id)

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_ignores_models_outside_the_horizon(self, mock_produce: MagicMock) -> None:
        self._store_gen_ai_span("gpt-3.5-turbo-0301")
        self._store_gen_ai_span("gpt-4-0314")
        self._store_gen_ai_span("gpt-4.1")

        self._detect()

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_does_nothing_without_deprecations(self, mock_produce: MagicMock) -> None:
        # The list can expire between dispatch and the organization's turn. Only the
        # dispatching task reports a missing list, not every organization's task.
        self._store_gen_ai_span("gpt-4-0613")
        cache.delete(CACHE_KEY)

        self._detect()

        assert not mock_produce.called

    @patch("sentry.ai_monitoring.deprecated_models.produce_occurrence_to_kafka")
    def test_skips_inactive_organizations(self, mock_produce: MagicMock) -> None:
        self._store_gen_ai_span("gpt-4-0613")
        self.organization.update(status=OrganizationStatus.PENDING_DELETION)

        self._detect()

        assert not mock_produce.called
