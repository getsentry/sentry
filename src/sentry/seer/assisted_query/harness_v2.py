from __future__ import annotations

import re
from typing import Any

from django.utils.translation import gettext

ASSISTED_QUERY_AGENT = "assisted_query"
ASSISTED_QUERY_FLAG = "organizations:use-harness-v2-for-assisted-query"
CONVERSATION_ID_RE = re.compile(r"conv_[A-Za-z0-9]+")


def parse_assisted_query_conversation_state(feed: dict[str, Any]) -> dict[str, Any]:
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
