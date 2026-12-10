import pytest

from fixtures.bitbucket import PULL_REQUEST_EVENT_EXAMPLE
from sentry.scm.errors import SCMProviderEventNotSupported
from sentry.scm.private.ipc import deserialize_raw_event, produce_to_listeners
from sentry.scm.types import (
    CommentEvent,
    EventTypeHint,
    HybridCloudSilo,
    PullRequestEvent,
    SubscriptionEvent,
)

COMMENT_EVENT = b'{"comment": {"id": 17, "content": {"raw": "Comment text"}, "user": {"uuid": "{u}", "nickname": "emmap1"}}}'


def make_event(event_key: str, body: bytes) -> SubscriptionEvent:
    return {
        "event": body.decode("utf-8"),
        "event_type_hint": event_key,
        "extra": {"repository_id": "{c78dfb25-7882-4550-97b1-4e0d38f32859}"},
        "received_at": 0,
        "sentry_meta": [{"id": None, "integration_id": 1, "organization_id": 2}],
        "type": "bitbucket",
    }


def test_pull_request_event() -> None:
    subscription_event = make_event("pullrequest:fulfilled", PULL_REQUEST_EVENT_EXAMPLE)

    event = deserialize_raw_event(subscription_event)

    assert event == PullRequestEvent(
        action="closed",
        pull_request={
            "author": {"id": "{a54f16da-24e9-4d7f-a3a7-b1ba2cd98aa3}", "username": "emmap1"},
            "base": {"ref": "master", "sha": "ce5965ddd289"},
            "description": "Description of pull request",
            "draft": False,
            "head": {"ref": "branch2", "sha": "d3022fc0ca3d"},
            "id": "1",
            "is_private_repo": True,
            "repository_id": "{c78dfb25-7882-4550-97b1-4e0d38f32859}",
            "title": "Title of pull request",
        },
        subscription_event=subscription_event,
    )


def test_comment_event() -> None:
    subscription_event = make_event("pullrequest:comment_created", COMMENT_EVENT)

    event = deserialize_raw_event(subscription_event)

    assert event == CommentEvent(
        action="created",
        comment_type="pull_request",
        comment={"author": {"id": "{u}", "username": "emmap1"}, "body": "Comment text", "id": "17"},
        subscription_event=subscription_event,
    )


def test_unmapped_event_is_not_produced() -> None:
    produced: list[str] = []

    def produce(message: str, hint: EventTypeHint, listener: str, silo: HybridCloudSilo) -> None:
        produced.append(message)

    event = make_event("pullrequest:updated", PULL_REQUEST_EVENT_EXAMPLE)

    assert deserialize_raw_event(event) is None
    with pytest.raises(SCMProviderEventNotSupported):
        produce_to_listeners(event, "region", produce)
    assert produced == []
