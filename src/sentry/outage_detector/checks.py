from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from sentry.outage_detector.ready import Readiness
from sentry.outage_detector.windows import WindowCounts


class CheckStatus(StrEnum):
    OK = "ok"
    # The window can't resolve an outage or reset its progress. It can still open and confirm one
    # if it passes the suspect rule.
    OPEN_ONLY = "open_only"


_SEVERITY = {
    CheckStatus.OK: 0,
    CheckStatus.OPEN_ONLY: 1,
}


@dataclass(frozen=True)
class CheckResult:
    status: CheckStatus
    reason: str = ""


CHECK_OK = CheckResult(CheckStatus.OK)


@dataclass(frozen=True)
class CheckContext:
    readiness: Readiness
    active_orgs: int
    # Active orgs left once excluded chronic orgs are taken out.
    scored_active_orgs: int
    # Median active orgs over the dependency's recent windows, or None if there's no history.
    recent_active_orgs: float | None


class WindowCheck(Protocol):
    @property
    def name(self) -> str: ...

    def __call__(self, window: WindowCounts, ctx: CheckContext) -> CheckResult: ...


@dataclass(frozen=True)
class MinActiveOrgs:
    name: str = "min_active_orgs"

    def __call__(self, window: WindowCounts, ctx: CheckContext) -> CheckResult:
        # A big outage can wipe out most orgs' calls, so let these windows open one anyway. The
        # suspect rule's org minimums decide if it does.
        active, recent = ctx.active_orgs, ctx.recent_active_orgs
        # A window with only excluded orgs has nothing to score.
        if active == 0 or ctx.scored_active_orgs == 0:
            return CheckResult(CheckStatus.OPEN_ONLY, "no active orgs")
        if recent is not None and active < recent / 2:
            return CheckResult(CheckStatus.OPEN_ONLY, f"{active} active orgs, usually {recent:.0f}")
        return CHECK_OK


@dataclass(frozen=True)
class VolumeReady:
    name: str = "volume_ready"

    def __call__(self, window: WindowCounts, ctx: CheckContext) -> CheckResult:
        # The detector scores this window on spans alone, since the errors may all be in while
        # spans are still on their way. Lag holds up ok and failed spans alike, so the window can
        # still open and confirm an outage.
        if ctx.readiness is Readiness.TIMED_OUT:
            return CheckResult(CheckStatus.OPEN_ONLY, "volume stayed low until the max wait")
        return CHECK_OK


def run_checks(
    checks: Sequence[WindowCheck], window: WindowCounts, ctx: CheckContext
) -> dict[str, CheckResult]:
    return {check.name: check(window, ctx) for check in checks}


def overall_status(results: dict[str, CheckResult]) -> CheckStatus:
    return max(
        (result.status for result in results.values()),
        key=_SEVERITY.__getitem__,
        default=CheckStatus.OK,
    )
