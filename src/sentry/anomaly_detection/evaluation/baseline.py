"""Seasonal shape times recent level, with a robust band in log space."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from sentry.anomaly_detection.contracts import ExpectedValue, SeriesKey
from sentry.anomaly_detection.evaluation.distributions import MAD_TO_SIGMA
from sentry.anomaly_detection.evaluation.series import (
    Series,
    is_rate,
    is_share,
    rate_parts,
    samples_key,
)
from sentry.anomaly_detection.inputs.shapes import SeriesShape

MINUTE = timedelta(minutes=1)


def weight_key(key: SeriesKey) -> SeriesKey | None:
    """Denominator used to pool a rate over multiple minutes."""
    if is_share(key):
        return samples_key(key)
    parts = rate_parts(key)
    return parts[1] if parts else None


def offset_for(key: SeriesKey) -> float:
    """Added to values and expectations before taking logs, so a zero minute stays finite.

    Counts use 1, so an empty minute in a quiet series is a small deviation. Rates live in
    [0, 1] and need a far smaller offset to tell 0.1% failing from 1% failing.
    """
    return 1e-4 if is_rate(key) else 1.0


@dataclass
class BaselineConfig:
    """Tuning for a minute's expected value and band.

    The expected value is the hour's seasonal shape times the series' recent level: the
    median of value / shape over the window before the minute. The band is
    expected * e^(+-k * sigma) in log space, where sigma is the robust spread of the
    window's log residuals around the level.
    """

    # Minutes before the evaluated minute that fit the level and sigma.
    window_min: int = 60
    # Fewest usable minutes that produce an expected value. With fewer, expected() returns
    # None, so a new or sparse series is not judged against a level fitted to a few points.
    min_points: int = 10
    # Points at which the band stops widening for a short history. Below it, sigma is
    # scaled by sqrt(full_points / points).
    full_points: int = 30
    # Smallest sigma, in natural-log units: e^0.1 is about a 10% change. Keeps a very steady
    # series from flagging routine jitter. Stored shapes step by 4.4%, inside this floor.
    sigma_floor: float = 0.1
    # Band half-width in sigmas. A value on the band's edge has a z-score of +-k.
    k: float = 4.0
    # How far before the window, in minutes, to look for minutes that replace excluded
    # (flagged) ones, so an ongoing change does not pull the level toward itself.
    # Replacements never precede the stored shapes' first hour. Once a change outlasts this
    # reach, the window runs short of points and there is no expected value.
    reach_back_min: int = 25 * 60


def _hour(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


class Baseline:
    def __init__(
        self, shapes: Mapping[SeriesKey, SeriesShape], cfg: BaselineConfig | None = None
    ) -> None:
        self.shapes = shapes  # Daily hour-of-day shapes, see inputs.shapes.
        self.cfg = cfg or BaselineConfig()

    def shape(self, key: SeriesKey, t: datetime) -> float:
        """The seasonal shape of t's hour, relative to the series' scale.

        Relative shapes keep a level in the series' own units whether or not it has stored
        shapes, so a level frozen before a series' first daily build still projects correctly
        after it. An hour without a shape carries a neighbour's (see SeriesShape.carried); a
        series without stored shapes is flat.
        """
        stored = self.shapes.get(key)
        shape = stored.carried(t) if stored is not None else None
        return 1.0 if shape is None else shape

    def expected(
        self,
        key: SeriesKey,
        series: Series,
        t: datetime,
        excluded_minutes: set[datetime],
        weights: Series | None = None,
        pending: set[datetime] | None = None,
    ) -> ExpectedValue | None:
        """Estimate the level from prior minutes, replacing excluded observations with earlier ones."""
        points: list[tuple[datetime, float, float]] = []
        hour_shapes: dict[datetime, float] = {}

        def add(minute: datetime, value: float) -> None:
            hour = _hour(minute)
            if hour not in hour_shapes:
                hour_shapes[hour] = self.shape(key, hour)
            points.append((minute, hour_shapes[hour], value))

        skipped = 0
        for i in range(self.cfg.window_min, 0, -1):
            minute = t - i * MINUTE
            value = series.get(minute)
            if value is None:
                continue
            if minute in excluded_minutes:
                skipped += 1
            else:
                add(minute, value)
        if skipped:
            minute = t - self.cfg.window_min * MINUTE
            earliest = minute - self.cfg.reach_back_min * MINUTE
            if (stored := self.shapes.get(key)) is not None:
                # Stored shapes start at first_hour; an earlier minute's shape would be a guess.
                earliest = max(earliest, stored.first_hour)
            while skipped and (minute := minute - MINUTE) >= earliest:
                value = series.get(minute)
                if value is not None and minute not in excluded_minutes:
                    add(minute, value)
                    skipped -= 1
        if len(points) < self.cfg.min_points:
            return None
        ratios = [value / shape for _, shape, value in points]
        level = median(ratios)
        band_points, pooled = points, False
        if level == 0 and any(ratios) and weight_key(key) is not None:
            # A mostly-zero rate's median misses intermittent failures. Pool its events and
            # denominators instead, ignoring recently flagged minutes while a change is pending.
            unflagged = [point for point in points if point[0] not in (pending or ())]
            if unflagged:
                unflagged_ratios = [(minute, value / shape) for minute, shape, value in unflagged]
                level = _pooled(unflagged_ratios, weights)
                band_points, pooled = unflagged, True

        expected = self.shape(key, t) * level
        offset = offset_for(key)
        return ExpectedValue(
            key,
            t,
            expected,
            len(points),
            *_estimate_band(self.cfg, band_points, level, expected, offset, pooled),
        )

    def anchored(
        self, key: SeriesKey, t: datetime, level: float, sigma: float, point_count: int
    ) -> ExpectedValue:
        """Project a frozen episode level, in the series' units, through t's seasonal shape."""
        expected = self.shape(key, t) * level
        return ExpectedValue(
            key,
            t,
            expected,
            point_count,
            *_band(expected, offset_for(key), sigma, self.cfg.k),
        )


def _pooled(points: list[tuple[datetime, float]], weights: Series | None) -> float:
    if weights:
        weighted = [(ratio, w) for minute, ratio in points if (w := weights.get(minute))]
        if total := sum(weight for _, weight in weighted):
            return sum(ratio * weight for ratio, weight in weighted) / total
    return sum(ratio for _, ratio in points) / len(points)


def _estimate_band(
    cfg: BaselineConfig,
    points: list[tuple[datetime, float, float]],
    level: float,
    expected: float,
    offset: float,
    pooled: bool,
) -> tuple[float, float, float]:
    residuals = [
        math.log((value + offset) / (shape * level + offset)) for _, shape, value in points
    ]
    if pooled:
        # Most minutes are zero, so a MAD around the median collapses and every routine burst
        # looks extreme. Only upward rules pool, so measure how far minutes rise above the
        # pooled level (the upside semideviation).
        sigma = math.sqrt(sum(max(r, 0.0) ** 2 for r in residuals) / len(residuals))
    else:
        center = median(residuals)
        sigma = MAD_TO_SIGMA * median(abs(r - center) for r in residuals)
    sigma = max(sigma, cfg.sigma_floor)
    # Warmup widens the band instead of making short histories look more certain.
    sigma *= math.sqrt(max(cfg.full_points, len(points)) / len(points))
    return _band(expected, offset, sigma, cfg.k)


def _band(expected: float, offset: float, sigma: float, k: float) -> tuple[float, float, float]:
    factor = math.exp(k * sigma)
    return (
        sigma,
        max(0.0, (expected + offset) / factor - offset),
        (expected + offset) * factor - offset,
    )


def zscore(ev: ExpectedValue, actual: float) -> float:
    offset = offset_for(ev.key)
    return math.log((actual + offset) / (ev.expected + offset)) / ev.sigma
