from datetime import date

import pytest
import responses

from sentry.ai_monitoring.model_deprecations import (
    CACHE_KEY,
    LITELLM_URL,
    Deprecation,
    find_host,
    get_deprecations,
    parse_litellm_deprecations,
    refresh_deprecations,
)
from sentry.testutils.cases import TestCase
from sentry.utils.cache import cache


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


def _entry(provider: str, ids: object, **fields: object) -> dict[str, object]:
    return {"p": provider, "d": "2024-06-01", "ids": ids, **fields}


def test_parse_keeps_valid_rows() -> None:
    data = [
        _entry(
            "openai",
            ["GPT-4-0613"],
            d="2024-06-01T00:00:00Z",
            pn="OpenAI",
            r="gpt-4o",
            ref="https://example.com/deprecations",
            n="GPT-4",
            observed="2024-01-02",
        )
    ]

    assert parse_litellm_deprecations(data) == {
        ("openai", "gpt-4-0613"): _deprecation("gpt-4-0613")
    }


def test_parse_drops_invalid_entries() -> None:
    data = [
        _entry("openai", ["gpt-4-0613"], d=None),
        _entry("openai", ["gpt-4-0613"], d="soon"),
        _entry("openai", "gpt-4-0613"),
        _entry("openai", [123]),
        _entry("openai", ["openai/"]),
        {"d": "2024-06-01", "ids": ["gpt-4-0613"]},
        "not a dict",
    ]

    assert parse_litellm_deprecations(data) == {}


def test_parse_drops_unsafe_urls() -> None:
    data = [_entry("openai", ["gpt-4-0613"], ref="javascript:alert(1)")]

    assert parse_litellm_deprecations(data)[("openai", "gpt-4-0613")].url is None


def test_parse_files_rows_under_their_host_or_provider() -> None:
    data = [
        _entry("openai", ["gpt-4o"], d="2024-09-01"),
        _entry("openai", ["gpt-4o-2024-05-13"], d="2024-06-01"),
        _entry("azure", ["azure/gpt-4o", "azure/eu/gpt-4o"], d="2024-03-01", pn="Azure OpenAI"),
        _entry("dashscope", ["dashscope/deepseek-v4-flash"]),
    ]

    deprecations = parse_litellm_deprecations(data)

    assert sorted(deprecations, key=str) == [
        ("azure", "gpt-4o"),
        ("dashscope", "deepseek-v4-flash"),
        ("openai", "gpt-4o"),
        ("openai", "gpt-4o-2024-05-13"),
    ]
    # Azure's earlier date doesn't replace OpenAI's.
    assert deprecations[("openai", "gpt-4o")].shutdown == date(2024, 9, 1)
    assert deprecations[("azure", "gpt-4o")].provider == "Azure OpenAI"
    # Without a display name, the provider's LiteLLM name.
    assert deprecations[("dashscope", "deepseek-v4-flash")].provider == "dashscope"


def test_parse_skips_latest_aliases() -> None:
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

    deprecations = parse_litellm_deprecations(data)

    assert list(deprecations) == [("mistral", "mistral-medium-2604")]
    assert deprecations[("mistral", "mistral-medium-2604")].replacement == "mistral-medium-latest"


def test_parse_keeps_the_earliest_shutdown() -> None:
    data = [
        _entry("openai", ["gpt-4o"], d="2024-09-01"),
        _entry("openai", ["gpt-4o"], d="2024-06-01"),
    ]

    assert parse_litellm_deprecations(data)[("openai", "gpt-4o")].shutdown == date(2024, 6, 1)


def test_parse_keeps_the_last_segment_of_each_key() -> None:
    data = [
        _entry(
            "azure",
            ["azure/us/gpt-6-luna", "azure/high/1024-x-1024/gpt-image-1"],
            r="azure_ai/gpt-6.1-terra",
        ),
        _entry("fireworks_ai", ["fireworks_ai/accounts/fireworks/models/glm-5p2"]),
        _entry("together_ai", ["together_ai/openai/gpt-image-1.5"]),
    ]

    deprecations = parse_litellm_deprecations(data)

    assert sorted(deprecations, key=str) == [
        ("azure", "gpt-6-luna"),
        ("azure", "gpt-image-1"),
        ("fireworks_ai", "glm-5p2"),
        ("together", "gpt-image-1.5"),
    ]
    assert deprecations[("azure", "gpt-6-luna")].replacement == "gpt-6.1-terra"


def test_parse_skips_government_clouds() -> None:
    # Government clouds retire on their own dates, and spans can't tell them apart from the
    # commercial cloud, so their earlier dates don't replace the commercial ones.
    data = [
        _entry("azure", ["azure/gpt-4o", "azure/us-gov/gpt-4o"], d="2024-09-01"),
        _entry("azure", ["azure/us-gov/gpt-4o"], d="2024-06-01"),
        _entry("bedrock", ["bedrock/us-gov-west-1/meta.llama3-8b-instruct-v1:0"]),
    ]

    assert {
        key: deprecation.shutdown for key, deprecation in parse_litellm_deprecations(data).items()
    } == {("azure", "gpt-4o"): date(2024, 9, 1)}


def test_find_host_reads_the_host_inside_a_provider_name() -> None:
    assert find_host("aws.bedrock") == "bedrock"
    assert find_host("bedrock_converse") == "bedrock"
    assert find_host("gcp.vertex_ai") == "vertex"
    assert find_host("anthropic_google_cloud") == "vertex"
    # The host wins over the maker in the same name.
    assert find_host("azure-openai-chat") == "azure"
    assert find_host("together") == "together"
    assert find_host("openai") is None
    assert find_host("gcp.gemini") is None


def test_parse_rejects_non_list() -> None:
    with pytest.raises(ValueError):
        parse_litellm_deprecations({"data": []})


def test_deprecation_survives_serialization() -> None:
    deprecation = _deprecation("gpt-4-0613", platform="azure")

    assert Deprecation.deserialize(deprecation.serialize()) == deprecation


class RefreshDeprecationsTest(TestCase):
    today = date(2024, 5, 1)

    def test_get_returns_none_without_a_list(self) -> None:
        assert get_deprecations(self.today) is None

    def test_get_keeps_only_shutdowns_within_the_horizon(self) -> None:
        # A cached copy can be days old, so deprecations can pass their date while cached.
        cached = [
            _deprecation("shut-down", "2024-04-30"),
            _deprecation("shuts-down-today", "2024-05-01"),
            _deprecation("tomorrow", "2024-05-02"),
            _deprecation("in-90-days", "2024-07-30"),
            _deprecation("in-91-days", "2024-07-31"),
        ]
        cache.set(CACHE_KEY, [deprecation.serialize() for deprecation in cached], 3600)

        assert get_deprecations(self.today) == {
            ("openai", "tomorrow"): _deprecation("tomorrow", "2024-05-02"),
            ("openai", "in-90-days"): _deprecation("in-90-days", "2024-07-30"),
        }

    @responses.activate
    def test_refresh_caches_the_parsed_shutdowns_within_the_horizon(self) -> None:
        responses.add(
            responses.GET,
            LITELLM_URL,
            json=[
                _entry("openai", ["shut-down"], d="2024-04-30"),
                _entry("azure", ["azure/eu/tomorrow"], d="2024-05-02", pn="Azure OpenAI"),
                _entry("openai", ["in-91-days"], d="2024-07-31"),
            ],
        )

        # The count is the whole list's, which tells whether the fetch worked.
        assert refresh_deprecations(self.today) == 3
        # The cache holds the parsed deprecations, so reading it doesn't parse the list again.
        assert cache.get(CACHE_KEY) == [
            {
                "model_id": "tomorrow",
                "provider": "Azure OpenAI",
                "platform": "azure",
                "shutdown": "2024-05-02",
                "replacement": None,
                "url": None,
            }
        ]
