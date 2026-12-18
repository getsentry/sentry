"""
LiteLLM's list of LLM models that their providers are shutting down
(https://models.litellm.ai/deprecated-models), which tracks the makers' own APIs and
hosting platforms like Azure, Bedrock or Together.

`refresh_deprecations` fetches the list daily and caches the deprecations that shut down
within `DETECTION_HORIZON`, and `get_deprecations` reads them back as a lookup.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sentry.http import safe_urlopen
from sentry.utils.cache import cache

LITELLM_URL = "https://models.litellm.ai/deprecated-models.json"
CACHE_KEY = "ai-model-deprecations:litellm"
# The list is refetched daily. Keep the last good copy for a week, so a few failed
# fetches don't stop detection.
CACHE_TTL = int(timedelta(days=7).total_seconds())

# Only deprecations that shut down after today and within this horizon are kept. Later
# dates reflect provider listings that often move, and past ones are already gone.
DETECTION_HORIZON = timedelta(days=90)

VALID_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._:@/-]{0,127}$")

# Hosts by every name we know them under: LiteLLM's provider names, which Sentry's
# LiteLLM integration also reports, and what other SDKs report in `gen_ai.provider.name`.
# LiteLLM tracks these hosts' own retirements, so a call through one only matches the
# host's rows: when it has none for a model, it still serves it, whatever its maker did.
HOSTS = {
    # Azure: LiteLLM, and the OpenTelemetry convention.
    "azure": "azure",
    "azure_ai": "azure",
    "azure.ai.openai": "azure",
    "azure.ai.inference": "azure",
    # Bedrock: LiteLLM, and Sentry's boto3 and AWS SDK integrations.
    "bedrock": "bedrock",
    "bedrock_converse": "bedrock",
    "bedrock_mantle": "bedrock",
    "aws.bedrock": "bedrock",
    # Vertex: LiteLLM, and the OpenTelemetry convention.
    "vertex_ai": "vertex",
    "gcp.vertex_ai": "vertex",
    # LiteLLM, and Sentry's JS Together and Groq integrations.
    "together_ai": "together",
    "fireworks_ai": "fireworks",
    "groq": "groq",
    # LiteLLM's names for Anthropic's models on Bedrock and Vertex.
    "bedrock_claude_platform": "bedrock",
    "anthropic_google_cloud": "vertex",
}

# LiteLLM providers that are a maker's own API. Their rows are the maker's schedule, and
# match calls through any provider but a known host. Every other provider is a host, under
# its LiteLLM name when `HOSTS` doesn't map it, like "dashscope" or "github_copilot".
_MAKERS = frozenset(
    {
        "openai",
        "text-completion-openai",
        "anthropic",
        "gemini",
        "xai",
        "deepseek",
        "moonshot",
        "meta",
        # Mistral's own API, Codestral included. Sentry's JS Mistral integration reports
        # "mistralai", which falls back to these rows like any provider but a known host.
        "mistral",
        "codestral",
        "text-completion-codestral",
        "cohere",
    }
)

# Leading path segments of LiteLLM's model keys that aren't part of the model ID:
# deployment regions and types, like `azure/eu/gpt-4o`,
# `bedrock/us-east-1/meta.llama3-70b-instruct-v1:0` or
# `bedrock/claude_platform/claude-opus-4-5`, and image settings, like
# `azure/high/1024-x-1024/gpt-image-1`. These share the model's shutdown date. Government
# clouds, like `azure/us-gov/`, don't, so they stay in the ID and match no other calls.
_SETTING_SEGMENT_RE = re.compile(
    r"^(?:eu|us|apac|global|global-standard|[a-z]{2}-[a-z]+-\d|invoke|converse|claude_platform"
    r"|low|medium|high|hd|standard|\d+-x-\d+|\d+-steps)$"
)


@dataclass(frozen=True)
class Deprecation:
    model_id: str
    # The provider's display name, like "Azure OpenAI".
    provider: str
    # The platform retiring the model when it hosts another maker's model, like "azure".
    # None when the model's maker retires it.
    host: str | None
    # The date the provider stops serving the model.
    shutdown: date
    replacement: str | None
    # The provider's deprecation notice.
    url: str | None


# Deprecations by (host, model ID). A maker's are under a host of None.
Deprecations = dict[tuple[str | None, str], Deprecation]


def refresh_deprecations(today: date) -> int:
    """
    Fetch LiteLLM's list and cache its entries that shut down within the horizon. Returns
    how many deprecations the whole list has. None means it broke, which keeps the last
    good copy, as does a failure, which raises.
    """
    response = safe_urlopen(LITELLM_URL)
    response.raise_for_status()
    data = response.json()
    count = len(parse_deprecations(data))
    if count:
        upcoming = [entry for entry in data if _entry_within_horizon(entry, today)]
        cache.set(CACHE_KEY, upcoming, CACHE_TTL)
    return count


def get_deprecations(today: date) -> Deprecations | None:
    """
    The cached deprecations that shut down within the horizon. The cached copy can be a
    few days old when fetches fail, so the horizon applies again. None when there's no
    cached copy, as opposed to none within the horizon.
    """
    data = cache.get(CACHE_KEY)
    if data is None:
        return None
    return {
        key: deprecation
        for key, deprecation in parse_deprecations(data).items()
        if _within_horizon(deprecation.shutdown, today)
    }


def _within_horizon(shutdown: date, today: date) -> bool:
    return today < shutdown <= today + DETECTION_HORIZON


def _entry_within_horizon(entry: Any, today: date) -> bool:
    try:
        return _within_horizon(date.fromisoformat(entry["d"][:10]), today)
    except (KeyError, TypeError, ValueError):
        return False


def parse_deprecations(data: Any) -> Deprecations:
    """
    Turn LiteLLM's list into a lookup. Each entry is one model at one provider, with the
    keys LiteLLM routes it by. Duplicate rows keep the earliest shutdown.
    """
    if not isinstance(data, list):
        raise ValueError("Invalid LiteLLM deprecations: expected a list of entries")

    # LiteLLM's routing prefixes are its provider names, like `azure_ai` or `vertex_ai`. A
    # provider can route under another's prefix, like `bedrock_claude_platform` under
    # `bedrock/`, so the names we know count even when the list has no entry for them.
    providers = (
        {
            entry["p"]
            for entry in data
            if isinstance(entry, dict) and isinstance(entry.get("p"), str)
        }
        | HOSTS.keys()
        | _MAKERS
    )
    deprecations: Deprecations = {}
    for entry in data:
        try:
            parsed = _parse_entry(entry, providers)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        for deprecation in parsed:
            key = (deprecation.host, deprecation.model_id)
            existing = deprecations.get(key)
            if existing is None or deprecation.shutdown < existing.shutdown:
                deprecations[key] = deprecation
    return deprecations


def _parse_entry(entry: Any, providers: Collection[str]) -> list[Deprecation]:
    provider: str = entry["p"]
    keys = entry["ids"]
    if not isinstance(provider, str) or not isinstance(keys, list):
        return []
    shutdown = date.fromisoformat(entry["d"][:10])
    name = entry.get("pn")
    replacement = _model_id(entry["r"], providers) if entry.get("r") else None
    url = entry.get("ref")

    return [
        Deprecation(
            model_id=model_id,
            provider=name if isinstance(name, str) and name else provider,
            host=None if provider in _MAKERS else HOSTS.get(provider, provider),
            shutdown=shutdown,
            replacement=replacement
            if replacement and VALID_MODEL_ID_RE.match(replacement)
            else None,
            url=url if isinstance(url, str) and url.startswith("https://") else None,
        )
        for model_id in {_model_id(key, providers) for key in keys}
        if VALID_MODEL_ID_RE.match(model_id) and not _is_alias(model_id)
    ]


def _is_alias(model_id: str) -> bool:
    """
    Aliases like `codestral-latest` usually move to a newer model rather than shut down, so
    their callers have nothing to migrate.
    """
    return model_id.endswith("latest")


def _model_id(key: str, providers: Collection[str]) -> str:
    """
    The model ID in a LiteLLM key, as the provider's API names it: without LiteLLM's
    routing prefix (`azure/`, `vertex_ai/`), regions, or image settings.
    """
    segments = key.split("/")
    if len(segments) > 1 and segments[0] in providers:
        segments = segments[1:]
    while len(segments) > 1 and _SETTING_SEGMENT_RE.match(segments[0]):
        segments = segments[1:]
    return "/".join(segments).strip().lower()
