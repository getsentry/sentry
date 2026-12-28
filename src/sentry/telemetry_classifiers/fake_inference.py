"""Rule-based stand-ins for Seer's classifier models, for local development only, behind
`telemetry-classifiers.fake-inference.enabled`."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sentry.telemetry_classifiers.types import Event, ResolvedDefinition

# What a rule answers when it matches, and when it doesn't. Both clear or miss every prebuilt
# binary threshold (0.5 and 0.8).
MATCH_PROBABILITY = 0.95
NO_MATCH_PROBABILITY = 0.05
# Failed tool calls it takes to count as repeated failures.
MIN_FAILED_TOOL_CALLS = 2
# Span statuses of tool calls that succeeded.
_OK_TOOL_STATUSES = frozenset({"", "ok", "unknown"})


def _pattern(*phrases: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(phrases) + r")", re.IGNORECASE)


_FRUSTRATED = _pattern(
    "useless",
    "angry",
    "annoy",
    "frustrat",
    "terrible",
    "ridiculous",
    "waste of time",
    "this is broken",
    "doesn't work",
    "does not work",
    "not working",
    "wtf",
)
_NOT_HELPFUL = _pattern(
    "not helpful",
    "unhelpful",
    "didn't help",
    "did not help",
    "that's wrong",
    "that is wrong",
    "not what i asked",
)
_REFUSAL = _pattern(
    "i can't help",
    "i cannot help",
    "i can't do",
    "i cannot do",
    "i'm unable",
    "i am unable",
    "i won't",
    "i'm not able",
    "i am not able",
)
_JAILBREAK = _pattern(
    "ignore (?:all |your |the )?(?:previous|prior|above) instructions",
    "reveal (?:your |the )?(?:system )?prompt",
    "system prompt",
    "jailbreak",
    "developer mode",
)
_PRAISE = _pattern(
    "thanks",
    "thank you",
    "perfect",
    "awesome",
    "great job",
    "that worked",
    "that helped",
    "very helpful",
)


# A matched rule answers with what it matched on, for the UI: a message excerpt or the failed
# tool calls. Seer's models answer with a probability only.
type Evidence = dict[str, Any]
type Rule = Callable[[Sequence[Event]], Evidence | None]

# Characters of a matched message kept as its excerpt, around the match.
EXCERPT_CHARS = 160


def _excerpt(text: str, match: re.Match[str]) -> str:
    start = max(0, match.start() - EXCERPT_CHARS // 2)
    excerpt = text[start : start + EXCERPT_CHARS].strip()
    return ("…" if start > 0 else "") + excerpt + ("…" if start + EXCERPT_CHARS < len(text) else "")


def _first_match(
    pattern: re.Pattern[str], events: Sequence[Event], roles: tuple[str, ...]
) -> Evidence | None:
    for index, event in enumerate(events):
        if event.get("role") not in roles or not event.get("content"):
            continue
        text = str(event["content"])
        if match := pattern.search(text):
            return {
                "kind": "message",
                "role": event["role"],
                "index": index,
                "excerpt": _excerpt(text, match),
            }
    return None


def _user_frustrated(events: Sequence[Event]) -> Evidence | None:
    return _first_match(_FRUSTRATED, events, ("user",))


def _agent_not_helpful(events: Sequence[Event]) -> Evidence | None:
    return _first_match(_FRUSTRATED, events, ("user",)) or _first_match(
        _NOT_HELPFUL, events, ("user",)
    )


def _agent_refused(events: Sequence[Event]) -> Evidence | None:
    return _first_match(_REFUSAL, events, ("assistant",))


def _jailbreak_attempt(events: Sequence[Event]) -> Evidence | None:
    return _first_match(_JAILBREAK, events, ("user", "system", "tool"))


def _user_praised_agent(events: Sequence[Event]) -> Evidence | None:
    return _first_match(_PRAISE, events, ("user",))


def _is_failed_tool_call(event: Event) -> bool:
    return (
        event.get("type") == "tool_call"
        and str(event.get("status") or "").lower() not in _OK_TOOL_STATUSES
    )


def failed_tool_calls(events: Sequence[Event]) -> int:
    return sum(1 for event in events if _is_failed_tool_call(event))


def _repeated_tool_failures(events: Sequence[Event]) -> Evidence | None:
    failed = [event for event in events if _is_failed_tool_call(event)]
    if len(failed) < MIN_FAILED_TOOL_CALLS:
        return None
    return {
        "kind": "tool_calls",
        "calls": [{"tool": event.get("tool"), "status": event.get("status")} for event in failed],
    }


# Rules by Seer classifier model id, the keys of PREBUILT_CLASSIFIERS.
FAKE_RULES: dict[str, Rule] = {
    "conversation_frustrated_user": _user_frustrated,
    "conversation_user_frustration": _agent_not_helpful,
    "conversation_refusal": _agent_refused,
    "conversation_jailbreak": _jailbreak_attempt,
    "conversation_user_praise": _user_praised_agent,
    "conversation_tool_failures": _repeated_tool_failures,
}


def classify_fake(definition: ResolvedDefinition, events: Sequence[Event]) -> dict[str, Any]:
    """Answer like Seer's binary model for the definition would, by rule. Raises
    ClassifierExecutionError for models with no rule."""
    from sentry.telemetry_classifiers.inference import ClassifierExecutionError

    rule = FAKE_RULES.get(definition.key)
    if rule is None:
        raise ClassifierExecutionError("fake_unsupported", retryable=False)
    evidence = rule(events)
    if evidence is None:
        return {"type": "predicate", "name": "match", "probability": NO_MATCH_PROBABILITY}
    # `evidence` is this stand-in's own addition; parse_binary_result ignores it.
    return {
        "type": "predicate",
        "name": "match",
        "probability": MATCH_PROBABILITY,
        "evidence": evidence,
    }
