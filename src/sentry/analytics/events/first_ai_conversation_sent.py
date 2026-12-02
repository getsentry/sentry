from sentry import analytics


@analytics.eventclass("first_ai_conversation.sent")
class FirstAiConversationSentEvent(analytics.Event):
    organization_id: int
    project_id: int
    platform: str | None = None
    user_id: int | None = None


analytics.register(FirstAiConversationSentEvent)
