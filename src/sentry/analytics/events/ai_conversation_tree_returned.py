from sentry import analytics


@analytics.eventclass("ai_monitoring.conversation_tree.returned")
class AIConversationTreeReturnedEvent(analytics.Event):
    """An AI conversations API response included conversations with a
    `gen_ai.conversation.tree`, so their organization sends conversation trees."""

    organization_id: int
    # None for requests without a user, such as organization tokens.
    user_id: int | None
    # `list` or `details`.
    endpoint: str
    # Conversations in the response that have a tree.
    conversation_count: int
    project_ids: list[int]
    # Whether the request looked up sub-conversations by their tree.
    tree_lookup: bool


analytics.register(AIConversationTreeReturnedEvent)
