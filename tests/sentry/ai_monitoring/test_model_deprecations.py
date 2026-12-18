from datetime import date

import pytest
import responses

from sentry.ai_monitoring.model_deprecations import (
    CACHE_KEY,
    CACHE_TTL,
    LITELLM_URL,
    Deprecation,
    get_deprecations,
    parse_deprecations,
    refresh_deprecations,
)
from sentry.testutils.cases import TestCase
from sentry.utils.cache import cache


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


def test_parse_deprecations_keeps_valid_rows() -> None:
    data = [
        _entry(
            "openai",
            ["GPT-4-0613"],
            pn="OpenAI",
            r="gpt-4o",
            ref="https://example.com/deprecations",
            n="GPT-4",
            observed="2024-01-02",
        )
    ]

    assert parse_deprecations(data) == {(None, "gpt-4-0613"): _deprecation("gpt-4-0613")}


def test_parse_deprecations_drops_invalid_entries() -> None:
    data = [
        _entry("openai", ["gpt-4-0613"], d=None),
        _entry("openai", ["gpt-4-0613"], d="soon"),
        _entry("openai", ["not a model id"]),
        _entry("openai", "gpt-4-0613"),
        _entry("openai", [123]),
        {"d": "2024-06-01", "ids": ["gpt-4-0613"]},
        "not a dict",
    ]

    assert parse_deprecations(data) == {}


def test_parse_deprecations_drops_unsafe_urls_and_bad_replacements() -> None:
    data = [_entry("openai", ["gpt-4-0613"], ref="javascript:alert(1)", r="not a model")]

    deprecation = parse_deprecations(data)[(None, "gpt-4-0613")]

    assert deprecation.url is None
    assert deprecation.replacement is None


def test_parse_deprecations_keeps_hosts_apart_from_the_maker() -> None:
    data = [
        _entry("openai", ["gpt-4o"], d="2024-09-01"),
        _entry("openai", ["gpt-4o-2024-05-13"], d="2024-06-01"),
        _entry("azure", ["azure/gpt-4o", "azure/eu/gpt-4o"], d="2024-03-01", pn="Azure OpenAI"),
        _entry("bedrock_mantle", ["bedrock_mantle/deepseek.v3.1"]),
        _entry("dashscope", ["dashscope/deepseek-v4-flash"]),
    ]

    deprecations = parse_deprecations(data)

    assert sorted(deprecations, key=str) == [
        ("azure", "gpt-4o"),
        ("bedrock", "deepseek.v3.1"),
        ("dashscope", "deepseek-v4-flash"),
        (None, "gpt-4o"),
        (None, "gpt-4o-2024-05-13"),
    ]
    # Azure's earlier date doesn't replace OpenAI's.
    assert deprecations[(None, "gpt-4o")].shutdown == date(2024, 9, 1)
    assert deprecations[("azure", "gpt-4o")].provider == "Azure OpenAI"
    # Without a display name, the provider's LiteLLM name.
    assert deprecations[("dashscope", "deepseek-v4-flash")].provider == "dashscope"


def test_parse_deprecations_skips_latest_aliases() -> None:
    data = [
        _entry(
            "mistral",
            ["mistral/mistral-medium-2604", "mistral/mistral-medium-latest"],
            # A replacement can still be an alias.
            r="mistral/mistral-medium-latest",
        ),
        _entry("codestral", ["codestral/codestral-latest"]),
        _entry("azure", ["azure/gpt-chat-latest", "azure/us/gpt-chat-latest"]),
    ]

    deprecations = parse_deprecations(data)

    assert list(deprecations) == [(None, "mistral-medium-2604")]
    assert deprecations[(None, "mistral-medium-2604")].replacement == "mistral-medium-latest"


def test_parse_deprecations_maps_anthropic_platforms_to_their_hosts() -> None:
    data = [
        # LiteLLM keys Bedrock's Claude Platform under `bedrock/`, with a deployment type.
        _entry("bedrock_claude_platform", ["bedrock/claude_platform/claude-3-opus"]),
        _entry("anthropic_google_cloud", ["anthropic_google_cloud/claude-3-opus"]),
    ]

    assert sorted(parse_deprecations(data), key=str) == [
        ("bedrock", "claude-3-opus"),
        ("vertex", "claude-3-opus"),
    ]


def test_parse_deprecations_treats_mistral_and_cohere_as_makers() -> None:
    data = [
        _entry("mistral", ["mistral/codestral-2508"]),
        _entry("codestral", ["codestral/codestral-2501"]),
        _entry("text-completion-codestral", ["text-completion-codestral/codestral-2405"]),
        _entry("cohere", ["cohere/command-r-03-2024"]),
    ]

    assert sorted(parse_deprecations(data), key=str) == [
        (None, "codestral-2405"),
        (None, "codestral-2501"),
        (None, "codestral-2508"),
        (None, "command-r-03-2024"),
    ]


def test_parse_deprecations_keeps_the_earliest_shutdown() -> None:
    data = [
        _entry("openai", ["gpt-4o"], d="2024-09-01"),
        _entry("openai", ["gpt-4o"], d="2024-06-01"),
    ]

    assert parse_deprecations(data)[(None, "gpt-4o")].shutdown == date(2024, 6, 1)


def test_parse_deprecations_strips_routing_regions_and_settings() -> None:
    data = [
        _entry(
            "azure",
            [
                "azure/us/gpt-6-luna",
                "azure/high/1024-x-1024/gpt-image-1",
                # Government clouds have their own dates, so they stay apart.
                "azure/us-gov/gpt-4o",
            ],
            r="azure_ai/gpt-6.1-terra",
        ),
        _entry("azure_ai", []),
        _entry("openai", ["low/1024-x-1024/gpt-image-1-mini"]),
        _entry("bedrock", ["bedrock/us-east-1/meta.llama3-70b-instruct-v1:0"]),
        _entry("fireworks_ai", ["fireworks_ai/accounts/fireworks/models/glm-5p2"]),
        _entry("together_ai", ["together_ai/openai/gpt-image-1.5"]),
        _entry("vertex_ai", ["vertex_ai/claude-3-5-haiku@20241022"]),
    ]

    deprecations = parse_deprecations(data)

    assert sorted(deprecations, key=str) == [
        ("azure", "gpt-6-luna"),
        ("azure", "gpt-image-1"),
        ("azure", "us-gov/gpt-4o"),
        ("bedrock", "meta.llama3-70b-instruct-v1:0"),
        ("fireworks", "accounts/fireworks/models/glm-5p2"),
        ("together", "openai/gpt-image-1.5"),
        ("vertex", "claude-3-5-haiku@20241022"),
        (None, "gpt-image-1-mini"),
    ]
    assert deprecations[("azure", "gpt-6-luna")].replacement == "gpt-6.1-terra"


def test_parse_deprecations_rejects_non_list() -> None:
    with pytest.raises(ValueError):
        parse_deprecations({"data": []})


class GetDeprecationsTest(TestCase):
    today = date(2024, 5, 1)

    def test_none_without_list(self) -> None:
        assert get_deprecations(self.today) is None

    def test_empty_when_nothing_shuts_down_within_the_horizon(self) -> None:
        cache.set(CACHE_KEY, [], CACHE_TTL)

        assert get_deprecations(self.today) == {}

    def test_keeps_only_shutdowns_within_the_horizon(self) -> None:
        # A cached copy can be days old, so entries can pass their date while cached.
        cache.set(
            CACHE_KEY,
            [
                _entry("openai", ["shut-down"], d="2024-04-30"),
                _entry("openai", ["shuts-down-today"], d="2024-05-01"),
                _entry("openai", ["tomorrow"], d="2024-05-02"),
                _entry("openai", ["in-90-days"], d="2024-07-30"),
                _entry("openai", ["in-91-days"], d="2024-07-31"),
            ],
            CACHE_TTL,
        )

        assert sorted(get_deprecations(self.today) or {}, key=str) == [
            (None, "in-90-days"),
            (None, "tomorrow"),
        ]

    @responses.activate
    def test_refresh_caches_only_shutdowns_within_the_horizon(self) -> None:
        responses.add(
            responses.GET,
            LITELLM_URL,
            json=[
                _entry("openai", ["shut-down"], d="2024-04-30"),
                _entry("openai", ["tomorrow"], d="2024-05-02"),
                _entry("openai", ["in-91-days"], d="2024-07-31"),
            ],
        )

        # The count is the whole list's, which tells whether the fetch worked.
        assert refresh_deprecations(self.today) == 3
        assert cache.get(CACHE_KEY) == [_entry("openai", ["tomorrow"], d="2024-05-02")]

    @responses.activate
    def test_refresh_keeps_the_last_good_copy_when_the_list_is_broken(self) -> None:
        cache.set(CACHE_KEY, [_entry("openai", ["tomorrow"], d="2024-05-02")], CACHE_TTL)
        responses.add(responses.GET, LITELLM_URL, json=[{"not": "an entry"}])

        assert refresh_deprecations(self.today) == 0
        assert cache.get(CACHE_KEY) == [_entry("openai", ["tomorrow"], d="2024-05-02")]
