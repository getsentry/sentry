from dataclasses import dataclass

from sentry.outage_detector.outcomes import WEIGHT_CLASSES, Outcome

# Consumer lag can pass a minute, so buckets outlive their window by a wide margin.
BUCKET_TTL_SECONDS = 15 * 60

_OUTCOMES = {outcome.value: outcome for outcome in Outcome}
_WEIGHT_CLASSES = frozenset(WEIGHT_CLASSES)


def bucket_start(end_timestamp: float, window_seconds: int) -> int:
    """The start of the window a call falls in, by the time the call ended."""
    return int(end_timestamp // window_seconds) * window_seconds


def bucket_key(window_seconds: int, client_class: str, dependency: str, bucket: int) -> str:
    return f"outage-detector:{window_seconds}:{client_class}:{dependency}:{bucket}"


def volume_key(window_seconds: int, client_class: str, bucket: int) -> str:
    """Real span calls of a class in a window, not weighted and without error events."""
    return f"outage-detector:{window_seconds}:{client_class}:_volume:{bucket}"


def count_field(org_id: int, project_id: int, outcome: Outcome, weight: int) -> str:
    return f"{org_id}:{project_id}:{outcome.value}:{weight}"


@dataclass(frozen=True)
class CountField:
    org_id: int
    project_id: int
    outcome: Outcome
    weight: int


def parse_count_field(field: str | bytes) -> CountField | None:
    """Decode a bucket's hash field. Returns None for fields we don't know how to read."""
    if isinstance(field, bytes):
        field = field.decode(errors="replace")
    parts = field.split(":")
    if len(parts) != 4:
        return None
    org_id, project_id, outcome, weight = parts
    if not (org_id.isdecimal() and project_id.isdecimal() and weight.isdecimal()):
        return None
    if outcome not in _OUTCOMES or int(weight) not in _WEIGHT_CLASSES:
        return None
    return CountField(int(org_id), int(project_id), _OUTCOMES[outcome], int(weight))
