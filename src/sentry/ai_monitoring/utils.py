import logging
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, TypedDict
from urllib.parse import quote, urlencode

from rest_framework.request import Request

from sentry import analytics
from sentry.ai_monitoring.message_normalizer import (
    FILTERED,
    extract_assistant_output,
    normalize_to_messages,
    stringify_message_content,
)
from sentry.analytics.events.ai_conversation_tree_returned import AIConversationTreeReturnedEvent
from sentry.apidocs.descriptions import ApiDescription
from sentry.auth.principal import acting_user_id
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.relay.config.ai_model_costs import AIModelCost, AIModelMetadataConfig
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.referrer import Referrer
from sentry.telemetry_classifiers.constants import RESULT_ATTRIBUTE_PREFIX
from sentry.telemetry_classifiers.definitions import (
    has_valid_definition,
    resolve_classifier_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.types import Dataset, TelemetryClassifierOutputType
from sentry.utils.dates import parse_stats_period

logger = logging.getLogger(__name__)

MAX_RETENTION_DAYS = 30


class ConversationProject(TypedDict):
    id: Annotated[int, ApiDescription("ID of the project")]
    name: Annotated[str, ApiDescription("Name of the project")]
    slug: Annotated[str, ApiDescription("Slug of the project")]


def serialize_conversation_project(project: Project) -> ConversationProject:
    return {"id": project.id, "name": project.name, "slug": project.slug}


def get_conversation_url(
    organization: Organization,
    conversation_id: str,
    project_id: int | None = None,
) -> str:
    query = urlencode({"project": project_id}) if project_id is not None else None
    return organization.absolute_url(
        f"/organizations/{organization.slug}/explore/agents/conversations/"
        f"{quote(conversation_id, safe='')}/",
        query=query,
    )


# Every span of a conversation is expected to carry the same tree, so read it from the
# first span that has one.
CONVERSATION_TREE_COLUMN = (
    "first_if(`has:gen_ai.conversation.tree`, gen_ai.conversation.tree, timestamp)"
    " as conversation_tree"
)


def record_returned_conversation_trees(
    request: Request,
    organization: Organization,
    endpoint: Literal["list", "details"],
    project_ids: Sequence[int | None],
    tree_lookup: bool = False,
) -> None:
    """Record that a response included conversations with a tree.

    `project_ids` holds one entry per conversation with a tree.
    """
    if not project_ids:
        return
    analytics.record(
        AIConversationTreeReturnedEvent(
            organization_id=organization.id,
            user_id=acting_user_id(request.user),
            endpoint=endpoint,
            conversation_count=len(project_ids),
            project_ids=sorted({project_id for project_id in project_ids if project_id}),
            tree_lookup=tree_lookup,
        )
    )


class ConversationClassifier(TypedDict):
    classifierId: str
    name: str
    resultAttribute: str
    outputType: TelemetryClassifierOutputType
    label: str


def fetch_conversation_classifiers(
    snuba_params: SnubaParams, conversation_ids: list[str]
) -> dict[str, list[ConversationClassifier]]:
    """Return the classifiers that have a result for each conversation, with the latest label."""
    classifiers = [
        classifier
        for classifier in TelemetryClassifier.objects.filter(
            project__in=snuba_params.projects, dataset=Dataset.CONVERSATION
        ).order_by("id")
        if has_valid_definition(classifier)
    ]
    if not classifiers or not conversation_ids:
        return {}

    try:
        rows = _fetch_latest_results(snuba_params, conversation_ids, classifiers)
    except Exception:
        # Conversations are still useful without their classifiers.
        logger.exception("Failed to fetch classifiers for AI conversations")
        return {}

    classifiers_by_conversation = defaultdict(list)
    for row in rows:
        for classifier in classifiers:
            result = row[_latest_result_column(classifier)]
            if classifier.project_id == row["project.id"] and result is not None:
                classifiers_by_conversation[row["gen_ai.conversation.id"]].append(
                    _serialize_conversation_classifier(classifier, result)
                )
    return classifiers_by_conversation


def _latest_result_column(classifier: TelemetryClassifier) -> str:
    return f"last(tags[{RESULT_ATTRIBUTE_PREFIX}{classifier.result_attribute},number],timestamp)"


def _fetch_latest_results(
    snuba_params: SnubaParams,
    conversation_ids: list[str],
    classifiers: list[TelemetryClassifier],
) -> list[dict[str, Any]]:
    """Return one row per conversation and project, with a column for each classifier."""
    # Classifiers in different projects can share an attribute, and so a column.
    columns = sorted({_latest_result_column(classifier) for classifier in classifiers})
    response = EnrichmentAttributes.run_table_query(
        params=snuba_params,
        query_string=build_escaped_term_filter("gen_ai.conversation.id", conversation_ids),
        selected_columns=["gen_ai.conversation.id", "project.id", *columns],
        orderby=None,
        offset=0,
        limit=len(conversation_ids) * len(snuba_params.projects),
        referrer=Referrer.API_AI_CONVERSATIONS_CLASSIFIERS.value,
        config=SearchResolverConfig(
            disable_aggregate_extrapolation=True, fields_acl=FieldsACL(functions={"last"})
        ),
        sampling_mode="HIGHEST_ACCURACY",
    )
    return response["data"]


def _serialize_conversation_classifier(
    classifier: TelemetryClassifier, probability: float
) -> ConversationClassifier:
    definition = resolve_classifier_definition(classifier)
    # Only binary classifiers store a probability.
    assert definition.binary_threshold is not None
    return {
        "classifierId": str(classifier.id),
        "name": classifier.name,
        "resultAttribute": classifier.result_attribute,
        "outputType": definition.output_type,
        # The same values the search filter accepts.
        "label": "true" if probability >= definition.binary_threshold else "false",
    }


# Relative periods whose length decides how far back a range reaches. `timeframe*`
# are aliases that `get_date_range_from_params` maps onto `statsPeriod*`.
_RELATIVE_PERIOD_PARAMS = ("statsPeriod", "timeframe", "statsPeriodStart", "timeframeStart")
_TIME_RANGE_PARAMS = (*_RELATIVE_PERIOD_PARAMS, "statsPeriodEnd", "timeframeEnd", "start", "end")


def has_time_range_params(request: Request) -> bool:
    return any(request.GET.get(param) for param in _TIME_RANGE_PARAMS)


def get_time_range_error(request: Request, snuba_params: SnubaParams, now: datetime) -> str | None:
    """Describe why the requested range reaches past conversation retention, if it does."""
    max_retention = timedelta(days=MAX_RETENTION_DAYS)
    relative_params = [param for param in _RELATIVE_PERIOD_PARAMS if request.GET.get(param)]
    if relative_params:
        for param in relative_params:
            period = parse_stats_period(request.GET[param])
            if period is not None and period > max_retention:
                return f"{param} cannot be longer than {MAX_RETENTION_DAYS} days"
        return None

    # Compare explicit bounds only: a relative start is computed before `now`, so a
    # 30d period would land a few microseconds past the cutoff.
    if request.GET.get("start") or request.GET.get("end"):
        cutoff = now - max_retention
        if snuba_params.start and snuba_params.start < cutoff:
            return f"start time cannot be older than {MAX_RETENTION_DAYS} days"
        if snuba_params.end and snuba_params.end < cutoff:
            return f"end time cannot be older than {MAX_RETENTION_DAYS} days"
    return None


def timestamp_to_float(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if hasattr(value, "timestamp"):
        return value.timestamp()
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return 0.0


def _extract_first_user_message(messages: Any) -> str | None:
    if messages == FILTERED:
        return FILTERED

    for message in normalize_to_messages(messages, "user") or []:
        if message.get("role") == "user":
            content = stringify_message_content(message.get("content"))
            if content:
                return content
    return None


def _extract_last_assistant_message(messages: Any) -> str | None:
    if messages == FILTERED:
        return FILTERED

    # Agent spans record every assistant step of a turn, so only the final one
    # is the turn's output.
    for message in reversed(normalize_to_messages(messages, "assistant") or []):
        if message.get("role") == "assistant":
            content = stringify_message_content(message.get("content"))
            if content:
                return content
    return None


def get_aggregated_first_input(row: Mapping[str, Any]) -> str | None:
    input_timestamp = timestamp_to_float(row.get("input_messages_timestamp"))
    request_timestamp = timestamp_to_float(row.get("request_messages_timestamp"))
    input_message = (
        _extract_first_user_message(row.get("input_messages")) if input_timestamp else None
    )
    request_message = (
        _extract_first_user_message(row.get("request_messages")) if request_timestamp else None
    )

    if input_message and request_message:
        return input_message if input_timestamp <= request_timestamp else request_message
    return (
        input_message
        or request_message
        or _extract_first_user_message(row.get("agent_input_messages"))
    )


def get_aggregated_last_output(row: Mapping[str, Any]) -> str | None:
    output_timestamp = timestamp_to_float(row.get("output_messages_timestamp"))
    response_timestamp = timestamp_to_float(row.get("response_text_timestamp"))
    output_messages = row.get("output_messages")
    output = None
    if output_timestamp:
        if output_messages == FILTERED:
            output = FILTERED
        else:
            output = extract_assistant_output(output_messages, "assistant")["response_text"] or None
    response_text = row.get("response_text")
    response = (
        response_text
        if response_timestamp and isinstance(response_text, str) and response_text
        else None
    )

    if output and response:
        return output if output_timestamp >= response_timestamp else response
    return output or response or _extract_last_assistant_message(row.get("agent_output_messages"))


def normalize_model_id(model_id: str) -> str:
    """
    Normalize a model id by removing dates and versions.
    Example:
    - "gpt-4" -> "gpt-4"
    - "gpt-4-20241022" -> "gpt-4"
    - "gpt-4-v1.0" -> "gpt-4"
    - "gpt-4-20241022-v1.0" -> "gpt-4"
    - "gpt-4-20241022-v1.0-beta" -> "gpt-4"
    - "gpt-4-20241022-v1.0-beta-1" -> "gpt-4"

    Args:
        model_id: The model id to normalize

    Returns:
        The normalized model id
    """
    return re.sub(
        r"(([-_@])(\d{4}[-/.]\d{2}[-/.]\d{2}|\d{8}))?([-_]v\d+[:.]?\d*([-:].*)?)?$", "", model_id
    )


def dashed_model_name(model_id: str) -> str:
    """Spell the version in a model id with dashes, the way providers do where
    OpenRouter uses dots: ``claude-opus-4.5`` becomes ``claude-opus-4-5``.
    """
    return re.sub(r"(?<=\d)\.(?=\d)", "-", model_id)


def prefix_glob_model_name(model_id: str) -> str:
    """
    Create a glob version of a model name by adding a wildcard prefix.

    This handles cases where models have random prefixes before the actual model name.
    Can be used on both regular model IDs and suffix-globbed model names.

    Examples:
    - "gpt-4" -> "*gpt-4"
    - "claude-3-5-sonnet" -> "*claude-3-5-sonnet"
    - "o3-pro" -> "*o3-pro"

    Args:
        model_id: The original model ID or a suffix-globbed model name

    Returns:
        The glob version with a wildcard prefix
    """
    # Simply prepend * to the model name
    return f"*{model_id}"


def canonical_model_name(model_id: str) -> str:
    """Reduce a model id to the model's own name, the same whichever gateway or
    cloud reported it.

    Strips a namespace (``anthropic/``, ``models/``), Bedrock's region and vendor
    (``us.anthropic.``), a snapshot date or version, and spells versions with
    dashes the way providers do where OpenRouter uses dots (``4.5``).
    """
    return dashed_model_name(normalize_model_id(_unqualified_model_name(model_id)))


def _unqualified_model_name(model_id: str) -> str:
    name = model_id.lower().rsplit("/", 1)[-1]
    return re.sub(r"^(?:[a-z]+\.)+", "", name)


def model_costs(model_id: str, config: AIModelMetadataConfig) -> AIModelCost | None:
    """Look up per-token prices for a model reported on a span.

    Spans carry provider-specific model names, so the lookup narrows the
    reported id towards how the metadata is keyed: as reported, with dates and
    versions stripped, then again without the namespace a gateway prefixes
    (``anthropic/claude-sonnet-4``), which the metadata keys without, then
    lowercased and without Bedrock's region and vendor, and finally as the
    canonical name. Exact spellings go first because a dated snapshot can be
    priced apart from its model, and OpenRouter keys keep dotted versions.

    The metadata also holds a ``*``-prefixed key per model, which is there for
    relay to glob-match against and is not useful here: it is only ever added
    alongside the bare key, so a dict lookup on it can never find a model the
    bare key missed.

    Returns None when the model is unknown.
    """
    models = config.get("models") or {}
    bare_model_id = model_id.rsplit("/", 1)[-1]
    unqualified_model_name = _unqualified_model_name(model_id)
    for key in (
        model_id,
        normalize_model_id(model_id),
        bare_model_id,
        normalize_model_id(bare_model_id),
        unqualified_model_name,
        normalize_model_id(unqualified_model_name),
        canonical_model_name(model_id),
    ):
        metadata = models.get(key)
        if metadata is not None:
            return metadata.get("costs")
    return None
