from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sentry.http import safe_urlopen
from sentry.utils.cache import cache

CACHE_KEY = "ai-model-deprecations"
LITELLM_URL = "https://models.litellm.ai/deprecated-models.json"

# Hosts that go by several names. Any provider name containing one of these words means that host.
# For example, LiteLLM lists Bedrock's retirements under `bedrock` and `bedrock_converse`, and the
# Python SDK reports Bedrock calls as `aws.bedrock`: all three contain `bedrock`, so they match.
HOSTS = {
    "azure": "azure",
    "bedrock": "bedrock",
    "google_cloud": "vertex",
    "together": "together",
    "vertex": "vertex",
}


def find_host(provider: str) -> str | None:
    for word, host in HOSTS.items():
        if word in provider:
            return host
    return None


@dataclass(frozen=True)
class Deprecation:
    model_id: str
    provider: str
    # Who retires the model: a host from `HOSTS`, or else LiteLLM's name for the provider, like
    # `openai`.
    platform: str
    shutdown: date
    replacement: str | None
    # The provider's deprecation notice.
    url: str | None

    def serialize(self) -> dict[str, str | None]:
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "platform": self.platform,
            "shutdown": self.shutdown.isoformat(),
            "replacement": self.replacement,
            "url": self.url,
        }

    @classmethod
    def deserialize(cls, data: Mapping[str, Any]) -> Deprecation:
        return cls(
            model_id=data["model_id"],
            provider=data["provider"],
            platform=data["platform"],
            shutdown=date.fromisoformat(data["shutdown"]),
            replacement=data["replacement"],
            url=data["url"],
        )

    @classmethod
    def from_litellm_entry(cls, data: Any) -> list[Deprecation]:
        if not isinstance(data, dict):
            raise ValueError("Expected an object")
        provider = data.get("p")
        shutdown = data.get("d")
        keys = data.get("ids")
        if not isinstance(provider, str) or not isinstance(shutdown, str):
            raise ValueError("Expected a provider and a shutdown date")
        if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
            raise ValueError("Expected a list of model keys")

        provider_name = data.get("pn")
        replacement = data.get("r")
        url = data.get("ref")
        if not isinstance(provider_name, str):
            provider_name = None
        # Replacements are LiteLLM keys too, like `azure_ai/gpt-6.1-terra`.
        if isinstance(replacement, str):
            replacement = parse_model_id(replacement) or None
        else:
            replacement = None
        if not isinstance(url, str) or not url.startswith("https://"):
            url = None
        shutdown_date = date.fromisoformat(shutdown[:10])

        # Government clouds, like `azure/us-gov/`, can retire models on their own dates, and the
        # span attributes we match on don't say which cloud served a call.
        model_ids = {parse_model_id(key) for key in keys if "/us-gov" not in key}
        return [
            cls(
                model_id=model_id,
                provider=provider_name or provider,
                platform=find_host(provider) or provider,
                shutdown=shutdown_date,
                replacement=replacement,
                url=url,
            )
            for model_id in model_ids
            # Aliases like `codestral-latest` usually move to a newer model rather than shut
            # down, so their callers have nothing to migrate.
            if model_id and not model_id.endswith("latest")
        ]


def parse_model_id(name: str) -> str:
    """The model ID in a LiteLLM key or a span's model name: `openai/GPT-4o` is `gpt-4o`."""
    return name.rsplit("/", 1)[-1].strip().lower()


# Deprecations by (platform, model ID).
Deprecations = dict[tuple[str, str], Deprecation]


def fetch_deprecations() -> Deprecations:
    """Fetch LiteLLM's deprecated models list and parse it.

    Each entry is one model at one provider. `Deprecation.from_litellm_entry` lists the fields
    parsing reads.

    Example response:
    [
        {
            "id": "gpt-live-1--openai--2027-06-01",
            "n": "GPT Live 1",
            "s": "gpt-live-1",
            "p": "openai",
            "pn": "OpenAI",
            "d": "2027-06-01",
            "dt": "Jun 1, 2027",
            "ids": ["gpt-live-1"],
            "observed": "2026-12-01",
            "r": "gpt-live-1.1",
            "ref": "https://developers.openai.com/api/docs/deprecations",
            "rl": "developers.openai.com"
        },
        {
            "id": "gpt-6-luna--azure--2028-03-11",
            "n": "GPT-6 Luna",
            "s": "gpt-6-luna",
            "p": "azure",
            "pn": "Azure OpenAI",
            "d": "2028-03-11",
            "dt": "Mar 11, 2028",
            "ids": [
                "azure/eu/gpt-6-luna",
                "azure/gpt-6-luna",
                "azure/gpt-6-luna-2026-09-22",
                "azure/us/gpt-6-luna"
            ],
            "observed": "2026-10-31",
            "r": "azure_ai/gpt-6.1-terra"
        }
    ]
    """
    response = safe_urlopen(LITELLM_URL)
    response.raise_for_status()
    return parse_litellm_deprecations(response.json())


def parse_litellm_deprecations(data: Any) -> Deprecations:
    if not isinstance(data, list):
        raise ValueError("Invalid LiteLLM deprecations: expected a list of entries")

    deprecations: Deprecations = {}
    for item in data:
        try:
            entry_deprecations = Deprecation.from_litellm_entry(item)
        except ValueError:
            continue
        for deprecation in entry_deprecations:
            key = (deprecation.platform, deprecation.model_id)
            existing = deprecations.get(key)
            if existing is None or deprecation.shutdown < existing.shutdown:
                deprecations[key] = deprecation
    return deprecations


def refresh_deprecations(today: date) -> int:
    deprecations = fetch_deprecations()
    if deprecations:
        upcoming = [
            deprecation.serialize()
            for deprecation in deprecations.values()
            if _within_horizon(deprecation.shutdown, today)
        ]
        cache.set(CACHE_KEY, upcoming, int(timedelta(days=7).total_seconds()))
    return len(deprecations)


def get_deprecations(today: date) -> Deprecations | None:
    data = cache.get(CACHE_KEY)
    if data is None:
        return None
    deprecations = (Deprecation.deserialize(item) for item in data)
    return {
        (deprecation.platform, deprecation.model_id): deprecation
        for deprecation in deprecations
        if _within_horizon(deprecation.shutdown, today)
    }


def _within_horizon(shutdown: date, today: date) -> bool:
    return today < shutdown <= today + timedelta(days=90)
