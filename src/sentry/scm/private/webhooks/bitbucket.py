from scm.providers.bitbucket.webhooks import (
    CommentWebhookEvent,
    PullRequestWebhookEvent,
    parse_webhook_event,
)

from sentry.scm.types import CommentEvent, EventType, PullRequestEvent, SubscriptionEvent


def deserialize_bitbucket_event(event: SubscriptionEvent) -> EventType | None:
    parsed = parse_webhook_event(event["event_type_hint"] or "", event["event"])
    if isinstance(parsed, PullRequestWebhookEvent):
        return PullRequestEvent(
            action=parsed.action,
            pull_request=parsed.pull_request,
            subscription_event=event,
        )
    if isinstance(parsed, CommentWebhookEvent):
        return CommentEvent(
            action=parsed.action,
            comment_type=parsed.comment_type,
            comment=parsed.comment,
            subscription_event=event,
        )
    return None
