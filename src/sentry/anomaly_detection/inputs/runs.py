"""What one minute-worker run reads from Snuba.

The worker and capture each choose the windows to collect, but read them through
`collect_run_inputs`, so a capture always holds the inputs the worker evaluates.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from sentry.anomaly_detection.contracts import Episode, Minute, SeriesRow
from sentry.anomaly_detection.frame import MINUTELY
from sentry.anomaly_detection.inputs.measurements import collect
from sentry.anomaly_detection.inputs.new_failures import (
    collect_new_failure_modes,
    new_failure_thresholds,
)
from sentry.anomaly_detection.inputs.shapes import DailyShapes

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project


def collect_run_inputs(
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: Minute,
    shapes: DailyShapes,
) -> tuple[list[SeriesRow[Minute]], list[Episode]]:
    """The minute rows and new issues a run evaluates over [start, end)."""
    rows = collect(organization, projects, start, end, MINUTELY)
    issues = collect_new_failure_modes(
        organization, projects, new_failure_thresholds(shapes), start, end
    )
    return rows, issues
