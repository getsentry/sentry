import logging
from typing import Any

from django.conf import settings

from sentry.ai_monitoring.utils import dashed_model_name, normalize_model_id, prefix_glob_model_name
from sentry.http import safe_urlopen
from sentry.relay.config.ai_model_costs import (
    AI_MODEL_METADATA_CACHE_KEY,
    AI_MODEL_METADATA_CACHE_TTL,
    AIModelCost,
    AIModelMetadata,
    AIModelMetadataConfig,
    ModelId,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import ai_agent_monitoring_tasks
from sentry.utils.cache import cache

logger = logging.getLogger(__name__)


# API endpoints
OPENROUTER_MODELS_API_URL = "https://openrouter.ai/api/v1/models"
# `type=all` includes specialized model types that models.dev omits by default.
MODELS_DEV_API_URL = "https://models.dev/api.json?type=all"
# Specialized models.dev types priced per token. Models without a type are general models.
MODELS_DEV_TOKEN_PRICED_TYPES = frozenset({"decision"})
# First-party models.dev providers. Many resellers list the same model id at
# their own markup (or without cache pricing), so a first-party entry must win
# over a reseller entry for the same model regardless of provider order.
MODELS_DEV_FIRST_PARTY_PROVIDERS = frozenset(
    {"anthropic", "deepseek", "google", "mistral", "openai", "xai"}
)


def _add_glob_model_names(models_dict: dict[ModelId, AIModelMetadata]) -> None:
    """
    Add glob versions of model names to the models dictionary.

    For each model, it adds the normalized model name, the same name with its
    versions spelled with dashes, and a prefix glob of each. A key that is already
    there keeps its own value.

    Args:
        models_dict: The dictionary of models to add glob versions to
    """

    # needed to avoid modifying the dictionary during iteration
    model_ids = list(models_dict.keys())

    for model_id in model_ids:
        normalized_model_id = normalize_model_id(model_id)
        models_dict.setdefault(normalized_model_id, models_dict[model_id])
        for name in (normalized_model_id, dashed_model_name(normalized_model_id)):
            models_dict.setdefault(name, models_dict[normalized_model_id])
            models_dict.setdefault(prefix_glob_model_name(name), models_dict[name])


@instrumented_task(
    name="sentry.tasks.ai_agent_monitoring.fetch_ai_model_metadata",
    namespace=ai_agent_monitoring_tasks,
    processing_deadline_duration=35,
    expires=30,
    silo_mode=SiloMode.CELL,
)
def fetch_ai_model_metadata() -> None:
    """
    Fetch AI model metadata (costs, context size) from OpenRouter and models.dev APIs
    and store them in cache.

    This task fetches model pricing and context size data from both sources and
    converts it to the AIModelMetadata format.
    OpenRouter data takes precedence over models.dev data.
    """
    if settings.SENTRY_AIR_GAP:
        return

    models_dict: dict[ModelId, AIModelMetadata] = {}

    # Fetch from OpenRouter API (takes precedence)
    try:
        openrouter_models = _fetch_openrouter_models()
        models_dict.update(openrouter_models)
    except Exception as e:
        logger.warning(
            "Failed to fetch AI model metadata from OpenRouter API", extra={"error": str(e)}
        )
        raise

    # Fetch from models.dev API (only add models not already present)
    try:
        models_dev_models = _fetch_models_dev_models()
        for model_id, model_metadata in models_dev_models.items():
            models_dict.setdefault(model_id, model_metadata)
    except Exception as e:
        logger.warning(
            "Failed to fetch AI model metadata from models.dev API", extra={"error": str(e)}
        )
        raise

    # Add glob versions of model names for flexible matching
    _add_glob_model_names(models_dict)

    metadata_config: AIModelMetadataConfig = {"version": 1, "models": models_dict}
    cache.set(AI_MODEL_METADATA_CACHE_KEY, metadata_config, AI_MODEL_METADATA_CACHE_TTL)


def _fetch_openrouter_models() -> dict[ModelId, AIModelMetadata]:
    """Fetch model metadata from OpenRouter API.

    Example response:
    {
        "data": [
            {
                "id": "openai/gpt-4o-mini",
                "name": "OpenAI: GPT-4o Mini",
                "context_length": 1000000,
                "pricing": {
                    "prompt": "0.0000003",
                    "completion": "0.00000165",
                    "internal_reasoning": "0.0000003",
                    "input_cache_read": "0.0000003",
                    "input_cache_write": "0.00000125",
                },
            },
        ]
    }
    """
    response = safe_urlopen(OPENROUTER_MODELS_API_URL)
    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict) or "data" not in data:
        raise ValueError("Invalid OpenRouter response format: missing 'data' field")

    models_data = data["data"]
    if not isinstance(models_data, list):
        raise ValueError("Invalid OpenRouter response format: 'data' field is not a list")

    models_dict: dict[ModelId, AIModelMetadata] = {}

    for model_data in models_data:
        if not isinstance(model_data, dict):
            continue

        model_id = model_data.get("id")
        if not model_id:
            continue

        # OpenRouter includes provider name in the model ID, e.g. openai/gpt-4o-mini
        # We need to extract the model name, since our SDKs only send the model name
        # (e.g. gpt-4o-mini)
        if "/" in model_id:
            model_id = model_id.split("/", maxsplit=1)[1]

        pricing = model_data.get("pricing", {})

        # OpenRouter provides costs as strings, we need to convert to float
        try:
            model_cost = AIModelCost(
                inputPerToken=safe_float_conversion(pricing.get("prompt")),
                outputPerToken=safe_float_conversion(pricing.get("completion")),
                outputReasoningPerToken=safe_float_conversion(pricing.get("internal_reasoning")),
                inputCachedPerToken=safe_float_conversion(pricing.get("input_cache_read")),
                inputCacheWritePerToken=safe_float_conversion(pricing.get("input_cache_write")),
            )

            metadata = AIModelMetadata(costs=model_cost)

            context_length = model_data.get("context_length")
            if isinstance(context_length, int) and context_length > 0:
                metadata["contextSize"] = context_length

            models_dict[model_id] = metadata

        except (ValueError, TypeError) as e:
            logger.warning(
                "fetch_ai_model_metadata.openrouter_model_parse_error",
                extra={"model_id": model_id, "error": str(e)},
            )
            continue

    return models_dict


def _fetch_models_dev_models() -> dict[ModelId, AIModelMetadata]:
    """Fetch model metadata from models.dev API.

    Example response:
    {
        "openai": {
            "models": {
                "gpt-4": {
                    "cost": {
                        "input": 0.0000003,
                        "output": 0.00000165,
                        "cache_read": 0.0000003,
                        "cache_write": 0.00000125,
                    },
                    "limit": {
                        "context": 128000,
                        "output": 16384,
                    }
                }
            }
        }
    }
    """
    response = safe_urlopen(MODELS_DEV_API_URL)
    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError("Invalid models.dev response format: expected dict")

    models_dict: dict[ModelId, AIModelMetadata] = {}

    # Process first-party providers last so their prices overwrite any
    # reseller entries for the same model id (see #135758). The sort is
    # stable, so order within each group is unchanged.
    providers = sorted(
        data.items(), key=lambda item: item[0] in MODELS_DEV_FIRST_PARTY_PROVIDERS
    )
    for provider_name, provider_data in providers:
        if not isinstance(provider_data, dict):
            continue

        models = provider_data.get("models", {})
        if not isinstance(models, dict):
            continue

        for model_id, model_data in models.items():
            if not isinstance(model_data, dict):
                continue

            model_type = model_data.get("type")
            if model_type is not None and model_type not in MODELS_DEV_TOKEN_PRICED_TYPES:
                continue

            cost_data = model_data.get("cost", {})
            if not isinstance(cost_data, dict) or not cost_data:
                # Skip models with no cost data or empty cost data
                continue

            # models.dev may include provider name in the model ID, e.g. google/gemini-2.0-flash-001
            # We need to extract the model name, since our SDKs only send the model name
            # (e.g. gemini-2.0-flash-001)
            if "/" in model_id:
                model_id = model_id.split("/", maxsplit=1)[1]

            # models.dev provides costs as numbers, but for extra safety convert to our format
            try:
                model_cost = AIModelCost(
                    inputPerToken=safe_float_conversion(cost_data.get("input"))
                    / 1000000,  # models.dev have prices per 1M tokens
                    outputPerToken=safe_float_conversion(cost_data.get("output"))
                    / 1000000,  # models.dev have price per 1M tokens
                    outputReasoningPerToken=0.0,  # models.dev doesn't provide reasoning costs
                    inputCachedPerToken=safe_float_conversion(cost_data.get("cache_read"))
                    / 1000000,  # models.dev have price per 1M tokens
                    inputCacheWritePerToken=safe_float_conversion(cost_data.get("cache_write"))
                    / 1000000,  # models.dev have price per 1M tokens
                )

                metadata = AIModelMetadata(costs=model_cost)

                limit_data = model_data.get("limit", {})
                if isinstance(limit_data, dict):
                    context_size = limit_data.get("context")
                    if isinstance(context_size, int) and context_size > 0:
                        metadata["contextSize"] = context_size

                models_dict[model_id] = metadata

            except (ValueError, TypeError) as e:
                logger.warning(
                    "fetch_ai_model_metadata.models_dev_model_parse_error",
                    extra={"model_id": model_id, "provider": provider_name, "error": str(e)},
                )
                continue

    return models_dict


def safe_float_conversion(value: Any) -> float:
    """
    Safely convert a value to float, handling string inputs and None values.

    Args:
        value: The value to convert (could be string, float, int, or None)

    Returns:
        The float value, or 0.0 if the value is None or cannot be converted
    """
    if value is None:
        return 0.0

    if isinstance(value, (int, float)):
        return float(value)

    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return 0.0

    return 0.0
