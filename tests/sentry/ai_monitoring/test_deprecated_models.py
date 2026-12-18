from dataclasses import replace
from datetime import date

from sentry.ai_monitoring.deprecated_models import (
    DeprecatedModelUsage,
    build_evidence_display,
    build_title_and_subtitle,
    find_deprecation,
    get_severity,
    group_usages,
)
from sentry.ai_monitoring.model_deprecations import Deprecation, Deprecations
from sentry.testutils.cases import TestCase
from sentry.types.group import PriorityLevel


def _deprecation(
    model_id: str, shutdown: str = "2024-06-01", host: str | None = None
) -> Deprecation:
    return Deprecation(
        model_id=model_id,
        provider="OpenAI",
        host=host,
        shutdown=date.fromisoformat(shutdown),
        replacement="gpt-4o",
        url="https://example.com/deprecations",
    )


def _entry(provider: str, ids: object, **fields: object) -> dict[str, object]:
    return {"p": provider, "d": "2024-06-01", "ids": ids, **fields}


def test_find_deprecation_matches_exact_id() -> None:
    deprecations: Deprecations = {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}

    assert find_deprecation("GPT-4-0613 ", deprecations) == _deprecation("gpt-4-0613")


def test_find_deprecation_strips_routing_prefix() -> None:
    deprecations: Deprecations = {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}

    assert find_deprecation("openai/gpt-4-0613", deprecations) == _deprecation("gpt-4-0613")


def test_find_deprecation_matches_a_host_only_for_its_calls() -> None:
    azure = _deprecation("gpt-5.2", host="azure")
    deprecations: Deprecations = {("azure", "gpt-5.2"): azure}

    # The OpenAI SDK, or a span without a provider, means OpenAI's API as far as we know.
    assert find_deprecation("gpt-5.2", deprecations) is None
    assert find_deprecation("gpt-5.2", deprecations, "openai") is None
    # The span's provider or a routing prefix names Azure.
    assert find_deprecation("gpt-5.2", deprecations, "azure.ai.openai") == azure
    assert find_deprecation("gpt-5.2", deprecations, "azure_ai") == azure
    assert find_deprecation("azure/gpt-5.2", deprecations) == azure


def test_find_deprecation_matches_a_provider_by_its_own_name() -> None:
    # Hosts that `HOSTS` doesn't map are stored and reported under LiteLLM's name.
    dashscope = _deprecation("deepseek-v4-flash", host="dashscope")
    deprecations: Deprecations = {("dashscope", "deepseek-v4-flash"): dashscope}

    assert find_deprecation("deepseek-v4-flash", deprecations, "dashscope") == dashscope
    assert find_deprecation("deepseek-v4-flash", deprecations, "deepseek") is None


def test_find_deprecation_matches_anthropic_platform_calls_to_their_hosts() -> None:
    # Sentry's LiteLLM integration reports LiteLLM's provider names.
    bedrock = _deprecation("claude-3-opus", host="bedrock")
    vertex = _deprecation("claude-3-opus", host="vertex")
    deprecations: Deprecations = {
        ("bedrock", "claude-3-opus"): bedrock,
        ("vertex", "claude-3-opus"): vertex,
    }

    assert find_deprecation("claude-3-opus", deprecations, "bedrock_claude_platform") == bedrock
    assert find_deprecation("claude-3-opus", deprecations, "anthropic_google_cloud") == vertex
    assert find_deprecation("anthropic_google_cloud/claude-3-opus", deprecations) == vertex


def test_find_deprecation_reads_the_host_from_a_multi_segment_prefix() -> None:
    # LiteLLM model names can carry a deployment region or type after the host.
    maker = _deprecation("claude-opus-4-5", shutdown="2027-01-22")
    bedrock = _deprecation("claude-opus-4-5", shutdown="2026-06-01", host="bedrock")
    azure = _deprecation("gpt-4o", host="azure")
    together = _deprecation("openai/gpt-image-1.5", host="together")
    deprecations: Deprecations = {
        (None, "claude-opus-4-5"): maker,
        ("bedrock", "claude-opus-4-5"): bedrock,
        ("azure", "gpt-4o"): azure,
        ("together", "openai/gpt-image-1.5"): together,
    }

    assert find_deprecation("bedrock/claude_platform/claude-opus-4-5", deprecations) == bedrock
    assert find_deprecation("azure/eu/gpt-4o", deprecations) == azure
    assert find_deprecation("together_ai/openai/gpt-image-1.5", deprecations) == together


def test_find_deprecation_matches_mistral_as_a_maker() -> None:
    mistral = _deprecation("codestral-2508")
    deprecations: Deprecations = {(None, "codestral-2508"): mistral}

    # Sentry's Python and JS integrations name Mistral differently.
    assert find_deprecation("codestral-2508", deprecations, "mistral") == mistral
    assert find_deprecation("codestral-2508", deprecations, "mistralai") == mistral
    # Azure serves Mistral's models on its own schedule.
    assert find_deprecation("codestral-2508", deprecations, "azure_ai") is None


def test_find_deprecation_prefers_the_host_for_its_calls() -> None:
    maker = _deprecation("gpt-4o", shutdown="2025-01-01")
    azure = _deprecation("gpt-4o", shutdown="2025-06-01", host="azure")
    deprecations: Deprecations = {(None, "gpt-4o"): maker, ("azure", "gpt-4o"): azure}

    assert find_deprecation("gpt-4o", deprecations, "openai") == maker
    assert find_deprecation("gpt-4o", deprecations, "azure.ai.openai") == azure
    assert find_deprecation("azure/gpt-4o", deprecations) == azure


def test_find_deprecation_falls_back_to_the_maker_for_other_providers() -> None:
    maker = _deprecation("gpt-4o")
    deprecations: Deprecations = {(None, "gpt-4o"): maker}

    assert find_deprecation("gpt-4o", deprecations, "openrouter") == maker
    assert find_deprecation("openrouter/openai/gpt-4o", deprecations) == maker


def test_find_deprecation_trusts_known_hosts_to_list_their_retirements() -> None:
    # The makers retired these, but the hosts have no row for them, so they still serve
    # them.
    deprecations: Deprecations = {
        (None, "gpt-4-0613"): _deprecation("gpt-4-0613"),
        (None, "claude-3-opus-20240229"): _deprecation("claude-3-opus-20240229"),
    }

    assert find_deprecation("gpt-4-0613", deprecations, "azure.ai.openai") is None
    assert find_deprecation("azure/gpt-4-0613", deprecations) is None
    assert find_deprecation("claude-3-opus-20240229", deprecations, "aws.bedrock") is None
    assert find_deprecation("claude-3-opus-20240229", deprecations, "gcp.vertex_ai") is None


def test_find_deprecation_does_not_match_other_snapshots() -> None:
    deprecations: Deprecations = {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}

    assert find_deprecation("gpt-4", deprecations) is None
    assert find_deprecation("gpt-4-0613-preview", deprecations) is None
    assert find_deprecation("", deprecations) is None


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


def test_title_and_subtitle_follow_the_shutdown() -> None:
    today = date(2024, 5, 1)

    near = _deprecation("gpt-4-0613", shutdown="2024-05-21")
    tomorrow = replace(near, shutdown=date(2024, 5, 2), replacement=None)

    assert build_title_and_subtitle(near, today) == (
        "Agent calls gpt-4-0613, which shuts down on 2024-05-21",
        "It shuts down on 2024-05-21, in 20 days. Recommended replacement: gpt-4o.",
    )
    assert build_title_and_subtitle(tomorrow, today)[1] == "It shuts down on 2024-05-02, in 1 day."


def test_evidence_display() -> None:
    usage = DeprecatedModelUsage(
        project=None,  # type: ignore[arg-type]
        deprecation=replace(_deprecation("gpt-4-32k"), replacement="gpt-5"),
        reported_models={"gpt-4-32k"},
        span_count=8,
    )

    evidence = {e.name: e.value for e in build_evidence_display(usage)}

    assert evidence == {
        "Model": "gpt-4-32k",
        "Provider": "OpenAI",
        "Shutdown date": "2024-06-01",
        "Spans in the last 7 days": "8",
        "Recommended replacement": "gpt-5",
        "Deprecation notice": "https://example.com/deprecations",
    }


class GroupUsagesTest(TestCase):
    def test_merges_reported_names_of_the_same_model(self) -> None:
        deprecations: Deprecations = {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}
        rows = [
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4-0613",
                "count()": 5,
                "any(trace)": "a" * 32,
            },
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "openai/gpt-4-0613",
                "count()": 3,
                "any(trace)": "b" * 32,
            },
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4o",
                "count()": 100,
                "any(trace)": "c" * 32,
            },
        ]

        usages = group_usages(rows, {self.project.id: self.project}, deprecations)

        assert usages == [
            DeprecatedModelUsage(
                project=self.project,
                deprecation=_deprecation("gpt-4-0613"),
                reported_models={"gpt-4-0613", "openai/gpt-4-0613"},
                span_count=8,
                trace_id="a" * 32,
            )
        ]

    def test_matches_hosts_by_the_reported_provider(self) -> None:
        maker = _deprecation("gpt-4o", shutdown="2025-01-01")
        azure = _deprecation("gpt-4o", shutdown="2024-10-01", host="azure")
        azure_only = _deprecation("gpt-5.2", host="azure")
        deprecations: Deprecations = {
            (None, "gpt-4o"): maker,
            ("azure", "gpt-4o"): azure,
            ("azure", "gpt-5.2"): azure_only,
        }
        rows = [
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4o",
                "gen_ai.provider.name": "openai",
                "count()": 5,
            },
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-4o",
                "gen_ai.provider.name": "azure.ai.openai",
                "count()": 2,
            },
            {
                "project.id": self.project.id,
                "gen_ai.request.model": "gpt-5.2",
                "gen_ai.provider.name": "openai",
                "count()": 9,
            },
        ]

        usages = group_usages(rows, {self.project.id: self.project}, deprecations)

        # Both calls of gpt-4o make one issue, with the earlier shutdown; gpt-5.2 none.
        assert len(usages) == 1
        assert usages[0].deprecation == azure
        assert usages[0].span_count == 7

    def test_ignores_rows_of_unknown_projects(self) -> None:
        deprecations: Deprecations = {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}
        rows = [
            {
                "project.id": self.project.id + 1,
                "gen_ai.request.model": "gpt-4-0613",
                "count()": 5,
                "any(trace)": "a" * 32,
            }
        ]

        assert group_usages(rows, {self.project.id: self.project}, deprecations) == []
