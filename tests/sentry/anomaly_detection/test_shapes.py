from collections.abc import Callable
from typing import Any
from unittest import mock

import pytest

from sentry.anomaly_detection.contracts import (
    Hour,
    Metric,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    utc_hour,
)
from sentry.anomaly_detection.evaluation.series import HourSeries
from sentry.anomaly_detection.frame import HOURLY, Frame
from sentry.anomaly_detection.inputs import shapes
from sentry.anomaly_detection.inputs.shapes import (
    DAY,
    HOUR,
    LOOKBACK,
    SHAPE_TTL,
    build_shapes,
    collect_shapes,
    compute,
    load,
    store,
)
from sentry.anomaly_detection.state import client
from sentry.testutils.cases import TestCase
from tests.sentry.anomaly_detection.test_helpers import hour_frames

DAY0 = utc_hour(2025, 10, 8)  # A Wednesday.
SATURDAY = utc_hour(2025, 10, 11)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
USERS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT_UNIQUE_USER)


def _hourly(day: Hour, value_at: Callable[[Hour], float | None]) -> HourSeries:
    start = day - LOOKBACK
    hours = (start + index * HOUR for index in range(int(LOOKBACK / HOUR)))
    return {hour: value_at(hour) for hour in hours}


def test_shapes_are_same_hour_medians_around_the_scale() -> None:
    series = {
        REQUESTS: _hourly(DAY0, lambda hour: {12: 40.0, 13: 15.0}.get(hour.hour, 10.0)),
    }
    (shape,) = compute(series, DAY0, [1]).series.values()

    assert shape.scale == 10.0
    for day in (DAY0 - DAY, DAY0):
        assert shape.at(day + 12 * HOUR) == 40.0
        assert shape.at(day + 13 * HOUR) == pytest.approx(15.0, rel=0.022)
        assert shape.at(day + 14 * HOUR) == 10.0
    # Only the day and the day before are covered.
    assert shape.at(DAY0 - DAY - HOUR) is None
    assert shape.at(DAY0 + DAY) is None


def test_shapes_prefer_the_same_day_type() -> None:
    series = {REQUESTS: _hourly(SATURDAY, lambda hour: 5.0 if hour.weekday() >= 5 else 10.0)}
    (shape,) = compute(series, SATURDAY, [1]).series.values()

    assert shape.at(SATURDAY - DAY + 9 * HOUR) == 10.0  # Friday
    assert shape.at(SATURDAY + 9 * HOUR) == 5.0


def test_hours_without_enough_history_have_no_shape() -> None:
    recent = DAY0 - 2 * DAY
    series = {
        REQUESTS: _hourly(DAY0, lambda hour: 10.0 if hour >= recent else None),
        # A series that was never positive is left out: it reads as having no history.
        SeriesKey(1, "prod", Signal.FAILED_REQUESTS, Metric.COUNT): _hourly(DAY0, lambda _: 0.0),
    }
    result = compute(series, DAY0, [1]).series

    assert list(result) == [REQUESTS]
    assert result[REQUESTS].scale == 10.0
    assert all(result[REQUESTS].at(DAY0 - DAY + index * HOUR) is None for index in range(48))


def test_zero_median_hours_are_quiet_for_counts_only() -> None:
    rate = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.FAILURE_RATE, "/api/task")
    series = {
        REQUESTS: _hourly(DAY0, lambda hour: 0.0 if hour.hour == 3 else 10.0),
        rate: _hourly(DAY0, lambda hour: 0.0 if hour.hour == 3 else 0.1),
    }
    result = compute(series, DAY0, [1]).series

    # A count's empty hour is stored at the smallest factor; a rate's has no shape.
    assert result[REQUESTS].at(DAY0 + 3 * HOUR) == pytest.approx(10.0 / 256, rel=0.05)
    assert result[rate].at(DAY0 + 3 * HOUR) is None
    assert result[rate].at(DAY0 + 4 * HOUR) == pytest.approx(0.1)


def test_user_medians_cover_each_day_with_its_own_history() -> None:
    start = DAY0 - LOOKBACK
    # Increasing values make each median the middle of its window.
    series = {USERS: _hourly(DAY0, lambda hour: (hour - start) / HOUR)}
    users = compute(series, DAY0, [1]).users

    service = Service(1, "prod")
    assert users == {DAY0 - DAY: {service: 179.5}, DAY0: {service: 203.5}}


def test_store_and_load_round_trip_with_a_ttl() -> None:
    series = {
        REQUESTS: _hourly(DAY0, lambda hour: 40.0 if hour.hour == 12 else 10.0),
        USERS: _hourly(DAY0, lambda _: 3.0),
    }
    built = compute(series, DAY0, [1, 2])
    store(1, built)

    assert load(1, DAY0 + 5 * HOUR) == built
    assert load(1, DAY0 + DAY) is None
    assert load(2, DAY0) is None
    ttl = client().ttl("anomaly-detection:{1}:shape:v1:2025-10-08")
    assert 0 < ttl <= SHAPE_TTL.total_seconds()


def test_unreadable_shapes_load_as_missing() -> None:
    client().set("anomaly-detection:{1}:shape:v1:2025-10-08", b"corrupt")
    with mock.patch.object(shapes, "metrics") as metrics:
        assert load(1, DAY0) is None
    metrics.incr.assert_called_once_with("anomaly_detection.shapes.unreadable", sample_rate=1.0)


class BuildShapesTest(TestCase):
    def test_collects_the_hourly_lookback_and_stores_it(self) -> None:
        frames = hour_frames(
            SeriesRow(hour, SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT), 10.0)
            for hour in _hourly(DAY0, lambda _: None)
        )
        with mock.patch.object(shapes, "collect", return_value=frames) as collect:
            built = build_shapes(self.organization, [self.project], DAY0)

        assert built is not None
        collect.assert_called_once_with(
            self.organization, [self.project], DAY0 - LOOKBACK, DAY0, HOURLY
        )
        assert built.projects == {self.project.id}
        assert list(built.series) == [
            SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT)
        ]
        assert load(self.organization.id, DAY0) == built

    def test_shapes_each_project_alone_and_merges_them(self) -> None:
        other = self.create_project(organization=self.organization)

        def history(organization: object, projects: list[Any], *args: object) -> list[Frame[Hour]]:
            (project,) = projects
            return hour_frames(
                row
                for hour in _hourly(DAY0, lambda _: None)
                for row in (
                    SeriesRow(
                        hour, SeriesKey(project.id, "prod", Signal.REQUESTS, Metric.COUNT), 10.0
                    ),
                    SeriesRow(
                        hour,
                        SeriesKey(project.id, "prod", Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
                        2.0,
                    ),
                )
            )

        with mock.patch.object(shapes, "collect", side_effect=history) as collect:
            built = build_shapes(self.organization, [self.project, other], DAY0)

        assert built is not None
        assert [call.args[1] for call in collect.call_args_list] == [[self.project], [other]]
        assert built.projects == {self.project.id, other.id}
        assert set(built.series) == {
            SeriesKey(project.id, "prod", signal, metric)
            for project in (self.project, other)
            for signal, metric in (
                (Signal.REQUESTS, Metric.COUNT),
                (Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
            )
        }
        services = {Service(self.project.id, "prod"): 2.0, Service(other.id, "prod"): 2.0}
        assert built.users == {DAY0 - DAY: services, DAY0: services}
        assert load(self.organization.id, DAY0) == built

    def test_collect_shapes_matches_a_build_without_storing(self) -> None:
        frames = hour_frames(
            SeriesRow(hour, SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT), 10.0)
            for hour in _hourly(DAY0, lambda _: None)
        )
        with mock.patch.object(shapes, "collect", return_value=frames):
            collected = collect_shapes(self.organization, [self.project], DAY0)
            assert load(self.organization.id, DAY0) is None
            assert not client().keys("anomaly-detection:*shape*")
            assert build_shapes(self.organization, [self.project], DAY0) == collected

    def test_a_build_already_running_is_skipped(self) -> None:
        def history(*args: object) -> list[Frame[Hour]]:
            # Another request for the day while this build runs.
            assert build_shapes(self.organization, [self.project], DAY0) is None
            return []

        with mock.patch.object(shapes, "collect", side_effect=history) as collect:
            assert build_shapes(self.organization, [self.project], DAY0) is not None

        collect.assert_called_once()

    def test_a_failed_build_can_be_retried_at_once(self) -> None:
        with mock.patch.object(shapes, "collect", side_effect=RuntimeError("snuba")):
            with pytest.raises(RuntimeError):
                build_shapes(self.organization, [self.project], DAY0)
        with mock.patch.object(shapes, "collect", return_value=[]):
            built = build_shapes(self.organization, [self.project], DAY0)

        assert built is not None
        assert load(self.organization.id, DAY0) == built

    def test_stored_shapes_are_rebuilt_only_for_new_projects(self) -> None:
        other = self.create_project(organization=self.organization)
        with mock.patch.object(shapes, "collect", return_value=[]) as collect:
            first = build_shapes(self.organization, [self.project, other], DAY0)
            assert build_shapes(self.organization, [self.project], DAY0) == first
            assert collect.call_count == 2

            newer = self.create_project(organization=self.organization)
            rebuilt = build_shapes(self.organization, [self.project, newer], DAY0)

        # Only the new project is collected; the others' parts are reused.
        assert collect.call_args_list[2].args[1] == [newer]
        assert collect.call_count == 3
        assert rebuilt is not None
        assert rebuilt.projects == {self.project.id, newer.id}

    def test_a_failed_build_resumes_after_the_projects_it_finished(self) -> None:
        other = self.create_project(organization=self.organization)

        def history(organization: object, projects: list[Any], *args: object) -> list[Frame[Hour]]:
            (project,) = projects
            if project == other:
                raise RuntimeError("snuba")
            return hour_frames(
                SeriesRow(hour, SeriesKey(project.id, "prod", Signal.REQUESTS, Metric.COUNT), 10.0)
                for hour in _hourly(DAY0, lambda _: None)
            )

        with mock.patch.object(shapes, "collect", side_effect=history):
            with pytest.raises(RuntimeError):
                build_shapes(self.organization, [self.project, other], DAY0)
        assert load(self.organization.id, DAY0) is None

        with mock.patch.object(shapes, "collect", return_value=[]) as collect:
            built = build_shapes(self.organization, [self.project, other], DAY0)

        collect.assert_called_once_with(self.organization, [other], DAY0 - LOOKBACK, DAY0, HOURLY)
        assert built is not None
        assert built.projects == {self.project.id, other.id}
        assert list(built.series) == [
            SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT)
        ]
        assert load(self.organization.id, DAY0) == built
