"""Run a classifier that isn't saved on recent telemetry, to show what it would match."""

from __future__ import annotations

from datetime import timedelta
from typing import TypedDict

from django.utils import timezone

from sentry.ai_monitoring.endpoints.organization_ai_conversations import AIConversationData
from sentry.models.project import Project


class ClassifierPreviewResponse(TypedDict):
    matches: list[AIConversationData]
    total: int


def preview_classifier(project: Project) -> ClassifierPreviewResponse:
    return {
        "matches": [
            _example_conversation(
                project,
                conversation_id="a8f3c201b",
                title="Summarize Q2 revenue trends",
                email="sarah@example.com",
                time_span=timedelta(minutes=3, seconds=48),
                llm_calls=8,
                errors=3,
                tool_names=[
                    "execute_query",
                    "generate_text",
                    "get_field_values",
                    "get_issue_details",
                    "get_queries",
                    "list_projects",
                    "search_docs",
                ],
            ),
            _example_conversation(
                project,
                conversation_id="k92md83nf",
                title="Debug failing auth middleware",
                email="jake@example.com",
                time_span=timedelta(minutes=24, seconds=15),
                llm_calls=31,
                errors=4,
                tool_names=["execute_query", "get_field_values", "get_issue_details"],
            ),
            _example_conversation(
                project,
                conversation_id="p47qr92sx",
                title="Draft onboarding email sequence",
                email="maria@example.com",
                time_span=timedelta(minutes=8, seconds=33),
                llm_calls=14,
                errors=0,
                tool_names=["generate_text", "search_docs"],
            ),
            _example_conversation(
                project,
                conversation_id="t61hw05bz",
                title="Plan the database migration",
                email="omar@example.com",
                time_span=timedelta(minutes=5, seconds=12),
                llm_calls=11,
                errors=0,
                tool_names=["execute_query", "search_docs"],
            ),
        ],
        "total": 400,
    }


def _example_conversation(
    project: Project,
    *,
    conversation_id: str,
    title: str,
    email: str,
    time_span: timedelta,
    llm_calls: int,
    errors: int,
    tool_names: list[str],
) -> AIConversationData:
    end = timezone.now() - timedelta(minutes=7)
    duration_ms = time_span.total_seconds() * 1000
    return {
        "conversationId": conversation_id,
        "title": title,
        "projectId": project.id,
        "startTimestamp": int((end - time_span).timestamp() * 1000),
        "endTimestamp": int(end.timestamp() * 1000),
        "timeSpan": duration_ms,
        "generationDuration": duration_ms,
        "llmCalls": llm_calls,
        "errors": errors,
        "toolNames": tool_names,
        "toolCalls": len(tool_names),
        "toolErrors": 0,
        "inputTokens": 900,
        "outputTokens": 300,
        "totalTokens": 1200,
        "totalCost": 0.004,
        "flow": [],
        "conversationTree": None,
        "traceCount": 0,
        "traceIds": [],
        "firstInput": None,
        "lastOutput": None,
        "user": {"id": None, "email": email, "username": None, "ip_address": None},
    }
