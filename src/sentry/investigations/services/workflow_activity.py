from typing import Any

from rest_framework import serializers


class ConversationIdField(serializers.CharField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=255, trim_whitespace=False, **kwargs)

    def to_internal_value(self, data: object) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        if not data.strip():
            self.fail("blank")
        return super().to_internal_value(data)


def harness_activity_key(attempt: int) -> str:
    return f"harness:{attempt}"


def current_activity_snapshot(
    activity: dict[str, Any],
    *,
    attempt: int | None,
    conversation_id: str | None,
    explorer_run_id: int | None,
) -> dict[str, Any]:
    if conversation_id and attempt is not None:
        entry = activity.get(harness_activity_key(attempt), {})
        if entry.get("conversation_id") != conversation_id:
            return {}
    else:
        entry = activity.get(str(explorer_run_id), {})
    return entry if "session" in entry else {}


def activity_snapshots(
    activity: dict[str, Any], *, order_by_attempt: bool = False
) -> list[dict[str, Any]]:
    snapshots = [entry for entry in activity.values() if "session" in entry]
    if order_by_attempt:
        snapshots.sort(key=_snapshot_order)
    return [
        {key: value for key, value in entry.items() if key != "_attempt"} for entry in snapshots
    ]


def _snapshot_order(entry: dict[str, Any]) -> tuple[int, int]:
    ordinal = entry.get("attempt") if "conversation_id" in entry else entry.get("_attempt")
    if ordinal is not None:
        return (1, int(ordinal))
    return (0, int(entry["explorer_run_id"]))
