from dataclasses import replace
from datetime import UTC, date, datetime

from sentry.ai_monitoring.model_deprecation_detection import (
    DeprecatedModelUsage,
    build_evidence_display,
    build_title_and_subtitle,
    find_deprecated_model_usages,
    find_deprecation,
    get_severity,
)
from sentry.ai_monitoring.model_deprecations import Deprecation, Deprecations
from sentry.testutils.cases import TestCase
from sentry.types.group import PriorityLevel


def _deprecation(
    model_id: str, shutdown: str = "2024-06-01", platform: str = "openai"
) -> Deprecation:
    return Deprecation(
        model_id=model_id,
        provider="OpenAI",
        platform=platform,
        shutdown=date.fromisoformat(shutdown),
        replacement="gpt-4o",
        url="https://example.com/deprecations",
    )


def test_find_deprecation_matches_the_last_segment_of_the_model() -> None:
    deprecation = _deprecation("gpt-4-0613")
    deprecations: Deprecations = {("openai", "gpt-4-0613"): deprecation}

    assert find_deprecation("GPT-4-0613 ", "openai", deprecations) == deprecation
    assert find_deprecation("openai/gpt-4-0613", "openai", deprecations) == deprecation


def test_find_deprecation_does_not_match_other_snapshots() -> None:
    deprecations: Deprecations = {("openai", "gpt-4-0613"): _deprecation("gpt-4-0613")}

    assert find_deprecation("gpt-4", "openai", deprecations) is None
    assert find_deprecation("gpt-4-0613-preview", "openai", deprecations) is None
    assert find_deprecation("", "openai", deprecations) is None


def test_find_deprecation_needs_a_provider() -> None:
    deprecations: Deprecations = {("openai", "gpt-4-0613"): _deprecation("gpt-4-0613")}

    assert find_deprecation("gpt-4-0613", None, deprecations) is None


def test_find_deprecation_matches_the_provider_inside_the_sdk_value() -> None:
    anthropic = _deprecation("claude-3-opus", platform="anthropic")
    mistral = _deprecation("codestral-2508", platform="mistral")
    gemini = _deprecation("gemini-2.0-flash", platform="gemini")
    dashscope = _deprecation("deepseek-v4-flash", platform="dashscope")
    deprecations: Deprecations = {
        ("anthropic", "claude-3-opus"): anthropic,
        ("mistral", "codestral-2508"): mistral,
        ("gemini", "gemini-2.0-flash"): gemini,
        ("dashscope", "deepseek-v4-flash"): dashscope,
    }

    # Values from Sentry's Anthropic, LangChain, Mistral and Google Gen AI integrations.
    assert find_deprecation("claude-3-opus", "anthropic", deprecations) == anthropic
    assert find_deprecation("claude-3-opus", "anthropic-chat", deprecations) == anthropic
    assert find_deprecation("codestral-2508", "mistral", deprecations) == mistral
    assert find_deprecation("codestral-2508", "mistralai-chat", deprecations) == mistral
    assert find_deprecation("gemini-2.0-flash", "gcp.gemini", deprecations) == gemini
    assert find_deprecation("gemini-2.0-flash", "google_genai", deprecations) == gemini
    assert find_deprecation("deepseek-v4-flash", "dashscope", deprecations) == dashscope
    assert find_deprecation("deepseek-v4-flash", "deepseek", deprecations) is None


def test_find_deprecation_matches_a_host_only_for_its_calls() -> None:
    maker = _deprecation("gpt-4o", shutdown="2025-01-01")
    azure = _deprecation("gpt-4o", shutdown="2024-10-01", platform="azure")
    bedrock = _deprecation("claude-3-opus", platform="bedrock")
    vertex = _deprecation("claude-3-opus", platform="vertex")
    deprecations: Deprecations = {
        ("openai", "gpt-4-0613"): _deprecation("gpt-4-0613"),
        ("openai", "gpt-4o"): maker,
        ("azure", "gpt-4o"): azure,
        ("bedrock", "claude-3-opus"): bedrock,
        ("vertex", "claude-3-opus"): vertex,
    }

    assert find_deprecation("gpt-4o", "openai", deprecations) == maker
    # LiteLLM and Pydantic AI report `azure`, LangChain `azure-openai-chat`.
    assert find_deprecation("gpt-4o", "azure", deprecations) == azure
    assert find_deprecation("gpt-4o", "azure-openai-chat", deprecations) == azure
    # Amazon Bedrock and JavaScript's Anthropic clients, and LangChain.
    assert find_deprecation("claude-3-opus", "aws.bedrock", deprecations) == bedrock
    assert find_deprecation("claude-3-opus", "amazon_bedrock_chat", deprecations) == bedrock
    assert find_deprecation("claude-3-opus", "gcp.vertex_ai", deprecations) == vertex
    # Anthropic hasn't retired it on its own API.
    assert find_deprecation("claude-3-opus", "anthropic", deprecations) is None
    assert find_deprecation("gpt-4-0613", "azure-openai-chat", deprecations) is None


def test_get_severity_tiers() -> None:
    today = date(2024, 5, 1)

    def severity(shutdown: str) -> tuple[PriorityLevel, str]:
        return get_severity(_deprecation("a", shutdown=shutdown), today)

    assert severity("2024-07-30") == (PriorityLevel.LOW, "warning")  # 90 days
    assert severity("2024-06-01") == (PriorityLevel.LOW, "warning")  # 31 days
    assert severity("2024-05-31") == (PriorityLevel.MEDIUM, "error")  # 30 days
    assert severity("2024-05-09") == (PriorityLevel.MEDIUM, "error")  # 8 days
    assert severity("2024-05-08") == (PriorityLevel.HIGH, "fatal")  # 7 days
    assert severity("2024-05-02") == (PriorityLevel.HIGH, "fatal")  # 1 day


def test_title_and_subtitle() -> None:
    deprecation = _deprecation("gpt-4-0613", shutdown="2027-01-14")

    assert build_title_and_subtitle(deprecation) == (
        "gpt-4-0613 shuts down on Jan 14, 2027",
        "OpenAI requests to this model will fail after that date. "
        "Switch to gpt-4o, OpenAI's recommended replacement.",
    )


def test_subtitle_without_a_replacement() -> None:
    deprecation = replace(_deprecation("gpt-4-0613", shutdown="2027-01-04"), replacement=None)

    assert build_title_and_subtitle(deprecation) == (
        "gpt-4-0613 shuts down on Jan 4, 2027",
        "OpenAI requests to this model will fail after that date.",
    )


def test_evidence_display() -> None:
    usage = DeprecatedModelUsage(
        project=None,  # type: ignore[arg-type]
        deprecation=replace(_deprecation("gpt-4-32k"), replacement="gpt-5"),
        reported_model="gpt-4-32k",
        span_count=8,
        trace_id=None,
        last_call=datetime(2024, 5, 1, tzinfo=UTC),
    )

    evidence = {e.name: e.value for e in build_evidence_display(usage)}

    assert evidence == {
        "Model": "gpt-4-32k",
        "Provider": "OpenAI",
        "Shutdown date": "2024-06-01",
        "Spans in the last 24 hours": "8",
        "Recommended replacement": "gpt-5",
        "Deprecation notice": "https://example.com/deprecations",
    }


class FindDeprecatedModelUsagesTest(TestCase):
    def test_keeps_each_row_that_matches_a_deprecation(self) -> None:
        deprecations: Deprecations = {("openai", "gpt-4-0613"): _deprecation("gpt-4-0613")}
        rows = [
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4-0613",
                "gen_ai.provider.name": "openai",
                "count()": 5,
                "any(trace)": "a" * 32,
                "max(timestamp)": 1714521600.0,
            },
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4o",
                "gen_ai.provider.name": "openai",
                "count()": 100,
                "any(trace)": "c" * 32,
                "max(timestamp)": 1714521600.0,
            },
        ]

        assert find_deprecated_model_usages(rows, [self.project], deprecations) == [
            DeprecatedModelUsage(
                project=self.project,
                deprecation=_deprecation("gpt-4-0613"),
                reported_model="gpt-4-0613",
                span_count=5,
                trace_id="a" * 32,
                last_call=datetime(2024, 5, 1, tzinfo=UTC),
            )
        ]
