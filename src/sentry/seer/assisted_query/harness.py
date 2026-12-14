from __future__ import annotations

import re
import uuid
from typing import Any

from django.utils.translation import gettext

from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    TransformationCapabilities,
    make_agent_conversations_request,
)

ASSISTED_QUERY_AGENT = "assisted_query"
ASSISTED_QUERY_FLAG = "organizations:use-harness-v2-for-assisted-query"
CONVERSATION_ID_RE = re.compile(r"conv_[A-Za-z0-9]+")


def start_assisted_query_conversation(
    *,
    viewer_context: SeerViewerContext,
    prompt: str,
    project_ids: list[int],
    strategy: str,
    timezone: str | None,
    metric_context: dict[str, Any] | None,
    cross_event: bool,
    transformation_capabilities: TransformationCapabilities,
) -> str:
    parameters: dict[str, Any] = {
        "strategy": strategy,
        "projectIds": project_ids,
        "crossEvent": cross_event,
        "transformationCapabilities": transformation_capabilities,
    }
    if timezone:
        parameters["timezone"] = timezone
    if metric_context is not None:
        parameters["metricContext"] = metric_context

    response = make_agent_conversations_request(
        "POST",
        ASSISTED_QUERY_AGENT,
        body={"message": {"content": [{"type": "text", "text": prompt}]}, "parameters": parameters},
        timeout=10,
        viewer_context=viewer_context,
        idempotency_key=str(uuid.uuid4()),
    )
    if response.status >= 400:
        raise SeerApiError("Failed to create Assisted Query conversation", response.status)

    conversation_id = response.json()["conversation"]["id"]
    if not isinstance(conversation_id, str) or not CONVERSATION_ID_RE.fullmatch(conversation_id):
        raise ValueError("Seer returned an invalid conversation ID")
    return conversation_id


def fetch_assisted_query_conversation_state(
    conversation_id: str, viewer_context: SeerViewerContext
) -> dict[str, Any]:
    user_id = viewer_context.get("user_id")
    if user_id is None:
        raise SeerApiError("You do not have access to this run.", 403)

    detail = make_agent_conversations_request(
        "GET", ASSISTED_QUERY_AGENT, conversation_id, timeout=10, viewer_context=viewer_context
    )
    if detail.status >= 400:
        raise SeerApiError("Failed to read Assisted Query conversation", detail.status)
    creator = detail.json().get("createdBy")
    if (
        not isinstance(creator, dict)
        or creator.get("type") != "user"
        or creator.get("actorId") != user_id
    ):
        raise SeerApiError("You do not have access to this run.", 403)

    response = make_agent_conversations_request(
        "GET",
        ASSISTED_QUERY_AGENT,
        conversation_id,
        suffix="messages",
        timeout=10,
        viewer_context=viewer_context,
    )
    if response.status >= 400:
        raise SeerApiError("Failed to read Assisted Query conversation", response.status)

    feed = response.json()
    for event in feed.get("events", []):
        event_type = event["type"]
        if event_type == "run_completed":
            break
        if event_type == "run_failed" and event.get("errorCode") == "limit_exceeded":
            return {
                "status": "error",
                "unsupported_reason": gettext(
                    "Seer couldn't finish this search. Try narrowing your query."
                ),
            }
        if event_type in ("run_failed", "run_cancelled"):
            return {"status": "error"}
    else:
        return {"status": "processing"}

    # A retry can leave earlier structured responses in the feed.
    for message in reversed(feed["messages"]):
        for part in reversed(message["content"]):
            if part["type"] != "tool_result":
                continue
            result = (part.get("structuredContent") or {}).get("assisted_query_result")
            if isinstance(result, dict):
                responses = result["responses"]
                return {
                    "status": "completed",
                    "final_response": result,
                    "final_query": responses[0]["query"] if responses else None,
                    "unsupported_reason": result.get("unsupported_reason"),
                }

    return {"status": "error"}
