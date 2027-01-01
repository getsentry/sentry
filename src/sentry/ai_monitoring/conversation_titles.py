import hashlib
import logging
from collections.abc import Collection, Mapping
from typing import Any

from django.db.models import F
from redis.exceptions import RedisError
from sentry_conventions.attributes import ATTRIBUTE
from sentry_sdk import traces

from sentry.ai_monitoring.message_normalizer import (
    FILTERED,
    normalize_to_messages,
    stringify_message_content,
)
from sentry.ai_monitoring.models import AIConversationMetadata, ConversationTitleSource
from sentry.models.organization import Organization
from sentry.seer.oneshot import run_oneshot
from sentry.spans.consumers.process_segments.types import attribute_value
from sentry.utils import metrics
from sentry.utils.redis import redis_clusters
from sentry.utils.strings import truncatechars

logger = logging.getLogger(__name__)

MAX_USER_MESSAGE_CHARS = 8 * 1024
TITLE_MAX_LENGTH = 256
TITLE_MAX_WORDS = 12
UNTITLED = "Untitled conversation"
TITLE_CACHE_TTL_SECONDS = 24 * 60 * 60
# Matches AIConversationMetadata.conversation_id max_length.
CONVERSATION_ID_MAX_LENGTH = 2048
# TODO: Use `ATTRIBUTE.GEN_AI_CONVERSATION_TITLE` once sentry-conventions releases it.
CONVERSATION_TITLE_ATTRIBUTE = "gen_ai.conversation.title"


def conversation_id_hash(conversation_id: str) -> str:
    return hashlib.sha256(conversation_id.encode()).hexdigest()


def clamp_conversation_id_for_storage(conversation_id: str) -> str:
    """Keep the full id for hashing; only the stored CharField needs this clamp."""
    return truncatechars(conversation_id, CONVERSATION_ID_MAX_LENGTH)


@traces.trace
def fetch_conversation_titles(
    conversation_project_pairs: Collection[tuple[str, int]],
) -> dict[str, str]:
    """One title per conversation_id among the given (conversation_id, project_id) pairs.

    Only requested pairs are considered (ids are unique per project). Among those,
    the latest custom title wins. Without one, the earliest generated title does;
    ``project_id`` breaks ties.
    """
    if not conversation_project_pairs:
        return {}

    requested_pairs = set(conversation_project_pairs)
    conversation_id_by_hash = {
        conversation_id_hash(conversation_id): conversation_id
        for conversation_id, _ in requested_pairs
    }

    project_ids = {project_id for _, project_id in requested_pairs}
    try:
        rows = list(
            AIConversationMetadata.objects.filter(
                project_id__in=project_ids,
                conversation_id_hash__in=conversation_id_by_hash,
                title__isnull=False,
            )
            .exclude(title="")
            .order_by(F("title_source_timestamp").asc(nulls_last=True), "project_id")
            .values_list("conversation_id_hash", "project_id", "title", "title_source")
        )
    except Exception:
        logger.exception(
            "Failed to resolve titles for AI conversations",
            extra={"project_ids": sorted(project_ids)},
        )
        return {}

    generated: dict[str, str] = {}
    custom: dict[str, str] = {}
    for row_hash, project_id, title, title_source in rows:
        if title is None:
            continue
        conversation_id = conversation_id_by_hash[row_hash]
        if (conversation_id, project_id) not in requested_pairs:
            continue
        if title_source == ConversationTitleSource.CUSTOM:
            custom[conversation_id] = title
        else:
            generated.setdefault(conversation_id, title)
    return generated | custom


def _extract_first_user_message(messages: Any) -> str | None:
    if isinstance(messages, str) and messages == FILTERED:
        return None
    parsed = normalize_to_messages(messages, "user")
    if not parsed:
        return None
    # Clients often prepend context as user messages, so the last user message is usually relevant.
    for msg in reversed(parsed):
        if msg.get("role") != "user":
            continue
        content = stringify_message_content(msg.get("content"))
        if content and content != FILTERED:
            return content
    return None


def conversation_id_from_span(span: Mapping[str, Any]) -> str | None:
    """Cheap check: the gen_ai conversation id, if this span carries one."""
    raw = attribute_value(span, ATTRIBUTE.GEN_AI_CONVERSATION_ID)
    if raw is None:
        return None
    conversation_id = str(raw).strip()
    return conversation_id or None


def first_user_message_from_span(span: Mapping[str, Any]) -> str | None:
    return _extract_first_user_message(attribute_value(span, ATTRIBUTE.GEN_AI_INPUT_MESSAGES))


def custom_title_from_span(span: Mapping[str, Any]) -> str | None:
    """The conversation title the application set on this span, if it's usable."""
    raw = attribute_value(span, CONVERSATION_TITLE_ATTRIBUTE)
    if not isinstance(raw, str):
        return None
    # Postgres can't store NUL characters.
    title = " ".join(raw.replace("\x00", "").split())
    if not title or title == FILTERED:
        return None
    return truncatechars(title, TITLE_MAX_LENGTH)


def clamp_user_message(message: str) -> str:
    return message[:MAX_USER_MESSAGE_CHARS]


def _finalize_title(title: str) -> str:
    cleaned = " ".join(title.strip().strip("\"'`").split())
    return truncatechars(cleaned, TITLE_MAX_LENGTH) or UNTITLED


def fallback_title_from_message(message: str) -> str:
    """Truncate first user message into a stable title when Seer is unavailable."""
    words = message.split()
    suffix = "..." if len(words) > TITLE_MAX_WORDS else ""
    return _finalize_title(" ".join(words[:TITLE_MAX_WORDS]) + suffix)


@traces.trace
def generate_title_with_seer(first_user_message: str, organization: Organization) -> str | None:
    try:
        result = run_oneshot(
            "conversation_title",
            {"first_user_message": clamp_user_message(first_user_message)},
            organization,
            timeout=20,
        )
    except Exception:
        logger.exception("ai_monitoring.conversation_title.seer_request_failed")
        metrics.incr("ai_monitoring.conversation_title.seer", tags={"result": "request_error"})
        return None

    title = result.get("title")
    if not isinstance(title, str) or not title.strip():
        metrics.incr("ai_monitoring.conversation_title.seer", tags={"result": "empty_content"})
        return None

    metrics.incr("ai_monitoring.conversation_title.seer", tags={"result": "success"})
    return _finalize_title(title)


def _title_cache_key(first_user_message: str, organization: Organization) -> str:
    digest = hashlib.sha256(clamp_user_message(first_user_message).encode()).hexdigest()
    return f"ai-monitoring:conversation-title:title:{organization.id}:{digest}"


def _get_cached_title(cache_key: str) -> str | None:
    try:
        title = redis_clusters.get("default").get(cache_key)
    except RedisError:
        logger.warning("ai_monitoring.conversation_title.cache_read_failed", exc_info=True)
        metrics.incr("ai_monitoring.conversation_title.cache", tags={"result": "error"})
        return None
    metrics.incr(
        "ai_monitoring.conversation_title.cache", tags={"result": "hit" if title else "miss"}
    )
    return title


def _cache_title(cache_key: str, title: str) -> None:
    try:
        redis_clusters.get("default").set(cache_key, title, ex=TITLE_CACHE_TTL_SECONDS)
    except RedisError:
        # A failure here must not fail the calling task, because a retry would call Seer again.
        logger.warning("ai_monitoring.conversation_title.cache_write_failed", exc_info=True)


def generate_conversation_title(first_user_message: str, organization: Organization) -> str:
    """Generate a title via Seer, falling back to truncated message text.

    Scripted agents often open every conversation with the same message, so we reuse an
    organization's recent title for it.
    """
    cache_key = _title_cache_key(first_user_message, organization)
    if cached_title := _get_cached_title(cache_key):
        return cached_title

    title = generate_title_with_seer(first_user_message, organization)
    if title is None:
        # We don't cache the fallback, so the next conversation tries Seer again.
        return fallback_title_from_message(first_user_message)

    _cache_title(cache_key, title)
    return title
