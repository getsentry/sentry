import bisect
import math
from enum import StrEnum


class Outcome(StrEnum):
    OK = "ok"
    CLIENT_ERROR = "4xx"
    SERVER_ERROR = "5xx"
    NO_RESPONSE = "no_resp"
    # An error event for a failed call. Errors aren't sampled, so each one has weight 1.
    ERROR_EVENT = "error"


def outcome_for_status(status_code: int | None) -> Outcome:
    # Spans keep no status for refused, reset, DNS and timeout failures, so a missing status is
    # never ok. Some clients report those as status 0.
    if status_code is None or not 100 <= status_code < 600:
        return Outcome.NO_RESPONSE
    if status_code >= 500:
        return Outcome.SERVER_ERROR
    if status_code >= 400:
        return Outcome.CLIENT_ERROR
    return Outcome.OK


MAX_WEIGHT = 1000
WEIGHT_CLASSES: tuple[int, ...] = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)
# A weight goes to the nearest class on a log scale.
_WEIGHT_CLASS_BOUNDS = [math.sqrt(a * b) for a, b in zip(WEIGHT_CLASSES, WEIGHT_CLASSES[1:])]


def _valid_rate(rate: float | None) -> float:
    return rate if rate is not None and 0 < rate <= 1 else 1.0


def weight_class(client_sample_rate: float | None, server_sample_rate: float | None) -> int:
    """How many calls one span stands for: 1 / (client × server sample rate), as a weight class."""
    rate = _valid_rate(client_sample_rate) * _valid_rate(server_sample_rate)
    if rate <= 1 / MAX_WEIGHT:
        return MAX_WEIGHT
    return WEIGHT_CLASSES[bisect.bisect_left(_WEIGHT_CLASS_BOUNDS, 1 / rate)]
