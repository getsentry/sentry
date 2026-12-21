import pytest

from sentry.outage_detector.checks import (
    CHECK_OK,
    CheckContext,
    CheckResult,
    CheckStatus,
    MinActiveOrgs,
    VolumeReady,
    overall_status,
    run_checks,
)
from sentry.outage_detector.client_classes import CLIENT_CLASSES
from sentry.outage_detector.ready import Readiness
from sentry.outage_detector.windows import WindowCounts

WINDOW = WindowCounts("stripe", 1700000010, {})


def ctx(
    active: int,
    recent_active_orgs: float | None,
    readiness: Readiness = Readiness.READY,
    scored_active: int | None = None,
) -> CheckContext:
    scored = active if scored_active is None else scored_active
    return CheckContext(readiness, active, scored, recent_active_orgs)


OK = CheckStatus.OK
OPEN_ONLY = CheckStatus.OPEN_ONLY


@pytest.mark.parametrize(
    "active,recent,status",
    [
        (50, 100.0, OK),
        (49, 100.0, OPEN_ONLY),
        (1, None, OK),
        # Missing bucket.
        (0, 100.0, OPEN_ONLY),
        (0, None, OPEN_ONLY),
    ],
)
def test_min_active_orgs(active: int, recent: float | None, status: CheckStatus) -> None:
    assert MinActiveOrgs()(WINDOW, ctx(active, recent)).status is status


@pytest.mark.parametrize("scored_active,status", [(1, OK), (0, OPEN_ONLY)])
def test_min_active_orgs_needs_an_org_that_isnt_excluded(
    scored_active: int, status: CheckStatus
) -> None:
    result = MinActiveOrgs()(WINDOW, ctx(12, 20.0, scored_active=scored_active))
    assert result.status is status


@pytest.mark.parametrize(
    "readiness,status",
    [
        (Readiness.READY, OK),
        (Readiness.TIMED_OUT, OPEN_ONLY),
    ],
)
def test_volume_ready(readiness: Readiness, status: CheckStatus) -> None:
    assert VolumeReady()(WINDOW, ctx(50, None, readiness)).status is status


def test_run_checks_reports_each_check_by_name() -> None:
    results = run_checks((VolumeReady(), MinActiveOrgs()), WINDOW, ctx(1, 100.0))
    assert set(results) == {"volume_ready", "min_active_orgs"}
    assert results["min_active_orgs"].reason == "1 active orgs, usually 100"
    assert overall_status(results) is OPEN_ONLY


@pytest.mark.parametrize(
    "statuses,status",
    [
        ([], OK),
        ([OK, OK], OK),
        ([OK, OPEN_ONLY], OPEN_ONLY),
        ([OPEN_ONLY, OK, OPEN_ONLY], OPEN_ONLY),
    ],
)
def test_overall_status_takes_the_worst(statuses: list[CheckStatus], status: CheckStatus) -> None:
    results = {str(i): CheckResult(s) if s is not OK else CHECK_OK for i, s in enumerate(statuses)}
    assert overall_status(results) is status


def test_check_names_are_unique_per_class() -> None:
    for client_class in CLIENT_CLASSES:
        names = [check.name for check in client_class.window_checks]
        assert len(names) == len(set(names))
