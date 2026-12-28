from drf_spectacular.utils import OpenApiExample

INBOX_EVENT = {
    "id": "123",
    "type": "issue.user_mentioned",
    "actor": {
        "type": "user",
        "id": "42",
        "name": "Example User",
        "avatar": None,
    },
    "data": {"commentId": "456"},
    "summary": "Example User mentioned you",
    "isUnread": True,
    "dateAdded": "2024-01-15T12:00:00Z",
}

INBOX_ITEM = {
    "id": "1",
    "subject": {
        "id": "789",
        "type": "issue",
        "title": "TypeError: Cannot read properties of undefined",
        "metadata": {
            "shortId": "WEB-1A",
            "status": "unresolved",
            "project": {"id": "12", "slug": "web"},
        },
    },
    "url": "https://org-slug.sentry.io/inbox/issue/789/",
    "subtitle": INBOX_EVENT["summary"],
    "eventTypes": ["issue.user_mentioned"],
    "eventCount": 1,
    "unreadEventCount": 1,
    "latestEvent": INBOX_EVENT,
    "isArchived": False,
    "isUnread": True,
    "lastActivityAt": "2024-01-15T12:00:00Z",
    "lastReadAt": None,
}


class InboxExamples:
    LIST_ITEMS = [
        OpenApiExample("List personal inbox items", value=[INBOX_ITEM], response_only=True)
    ]
    LIST_EVENTS = [OpenApiExample("List inbox events", value=[INBOX_EVENT], response_only=True)]
    COUNT_ITEMS = [
        OpenApiExample("Count personal inbox items", value={"count": 1}, response_only=True)
    ]
    UPDATE_ITEMS = [
        OpenApiExample("Update personal inbox items", value={"updatedCount": 1}, response_only=True)
    ]
