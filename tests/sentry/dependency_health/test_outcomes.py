import pytest

from sentry.dependency_health.outcomes import Outcome, outcome_for_status, weight_class


@pytest.mark.parametrize(
    "status_code,outcome",
    [
        (200, Outcome.OK),
        (204, Outcome.OK),
        (304, Outcome.OK),
        (400, Outcome.CLIENT_ERROR),
        (429, Outcome.CLIENT_ERROR),
        (500, Outcome.SERVER_ERROR),
        (503, Outcome.SERVER_ERROR),
        (599, Outcome.SERVER_ERROR),
        (None, Outcome.NO_RESPONSE),
        (0, Outcome.NO_RESPONSE),
        (600, Outcome.NO_RESPONSE),
    ],
)
def test_outcome_for_status(status_code: int | None, outcome: Outcome) -> None:
    assert outcome_for_status(status_code) == outcome


@pytest.mark.parametrize(
    "client_rate,server_rate,weight",
    [
        (None, None, 1),
        (1.0, 1.0, 1),
        (0.5, None, 2),
        (0.5, 0.5, 5),
        (0.1, 1.0, 10),
        (0.4, 1.0, 2),
        (0.25, 1.0, 5),
        (0.01, 1.0, 100),
        (0.01, 0.5, 200),
        (0.001, 1.0, 1000),
        (0.0001, 0.01, 1000),
        (0.0, 1.0, 1),
        (-1.0, 1.0, 1),
        (2.0, 0.5, 2),
        (1e-200, 1e-200, 1000),
        (5e-324, 0.5, 1000),
    ],
)
def test_weight_class(client_rate: float | None, server_rate: float | None, weight: int) -> None:
    assert weight_class(client_rate, server_rate) == weight
