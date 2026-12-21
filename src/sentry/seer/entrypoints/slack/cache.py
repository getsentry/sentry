import time
from typing import NotRequired, TypedDict

from sentry.utils.cache import cache
from sentry.utils.redis import redis_clusters

AGENT_MESSAGE_CACHE_TIMEOUT_SECONDS = 60 * 60 * 24  # 1 day
SCM_WAIT_SECONDS = 60 * 60 * 2


class SlackSeerAgentMessageCachePayload(TypedDict):
    thread_ts: str
    run_id: int
    input_id: NotRequired[str]


class SlackSeerAgentMessageCache:
    """
    A cache for messages sent by the Seer Agent, keyed on their slack data.
    Used to lookup messages when processing reactions and associating feedback.
    """

    @classmethod
    def _get_cache_key(cls, *, integration_id: int, channel_id: str, message_ts: str) -> str:
        return f"slack:seer-agent:message:{integration_id}:{channel_id}:{message_ts}"

    @classmethod
    def set(
        cls,
        *,
        integration_id: int,
        channel_id: str,
        message_ts: str,
        payload: SlackSeerAgentMessageCachePayload,
    ) -> None:
        cache.set(
            cls._get_cache_key(
                integration_id=integration_id,
                channel_id=channel_id,
                message_ts=message_ts,
            ),
            payload,
            timeout=AGENT_MESSAGE_CACHE_TIMEOUT_SECONDS,
        )

    @classmethod
    def get(
        cls, *, integration_id: int, channel_id: str, message_ts: str
    ) -> SlackSeerAgentMessageCachePayload | None:
        return cache.get(
            cls._get_cache_key(
                integration_id=integration_id,
                channel_id=channel_id,
                message_ts=message_ts,
            )
        )


class SlackSeerAgentReply(TypedDict):
    message_ts: str
    # Hash of the repo statuses currently displayed under this reply.
    pr_status_hash: NotRequired[str]
    # The scope link an answer was posted with; it's only looked up once per thread.
    missing_scope_settings_url: NotRequired[str | None]


class SlackSeerAgentReplyCache:
    """
    The Seer Agent replies posted for a run, keyed by the answer's block id, "approval:<input id>",
    "approval_dm:<input id>", or "error". It's the only record of what was posted: if it expires or is evicted, or a worker
    dies between posting and recording, the next refresh posts that reply again.
    """

    @classmethod
    def _get_cache_key(cls, *, run_id: int) -> str:
        return f"slack:seer-agent:replies:{run_id}"

    @classmethod
    def get(cls, *, run_id: int) -> dict[str, SlackSeerAgentReply]:
        return cache.get(cls._get_cache_key(run_id=run_id)) or {}

    @classmethod
    def set(cls, *, run_id: int, key: str, reply: SlackSeerAgentReply) -> None:
        cache_key = cls._get_cache_key(run_id=run_id)
        replies = cache.get(cache_key) or {}
        replies[key] = reply
        cache.set(cache_key, replies, timeout=AGENT_MESSAGE_CACHE_TIMEOUT_SECONDS)


class SlackScmWaitingChats:
    @classmethod
    def _get_key(cls, organization_id: int) -> str:
        return f"slack:seer-agent:scm-waiting:{organization_id}"

    @classmethod
    def add(cls, organization_id: int, chat: str) -> None:
        key, now = cls._get_key(organization_id), time.time()
        with redis_clusters.get("default").pipeline() as pipeline:
            pipeline.zadd(key, {chat: now})
            pipeline.zremrangebyscore(key, 0, now - SCM_WAIT_SECONDS)
            pipeline.expire(key, SCM_WAIT_SECONDS)
            pipeline.execute()

    @classmethod
    def get(cls, organization_id: int) -> list[str]:
        return redis_clusters.get("default").zrangebyscore(
            cls._get_key(organization_id), time.time() - SCM_WAIT_SECONDS, "+inf"
        )

    @classmethod
    def remove(cls, organization_id: int, chat: str) -> None:
        redis_clusters.get("default").zrem(cls._get_key(organization_id), chat)
