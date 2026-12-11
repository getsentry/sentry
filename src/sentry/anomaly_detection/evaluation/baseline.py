"""Seasonal shape times recent level, with a robust band in log space."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from statistics import median

from sentry.anomaly_detection.contracts import (
    ExpectedValue,
    Hour,
    Level,
    Minute,
    SeriesKey,
    ShapeMultiplier,
    expected_for,
    first_minute,
    hour_of,
    level_of,
)
from sentry.anomaly_detection.evaluation.distributions import MAD_TO_SIGMA
from sentry.anomaly_detection.evaluation.series import (
    MinuteSeries,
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


@dataclass(frozen=True)
class BaselineConfig:
    """Tuning for a minute's expected value and the band of values treated as normal.

    Expected value: the series' recent level, adjusted for time of day. Each minute in the
    window before t is divided by its hour's seasonal shape (how busy that hour usually is,
    see inputs.shapes), which puts busy and quiet hours on the same footing. The median of
    those adjusted values is the level, and the level times t's own shape is the expected
    value. Example: the level is 100 and t's hour is usually 1.5x busier, so 150 is expected.

    Band: how far a value may stray from expected before it counts as a deviation. Distance
    is measured as a ratio rather than a difference (that is, in log space): doubling means
    the same on a series at 10/min as on one at 10,000/min, and a band of 2x spans
    expected / 2 to expected * 2.

    sigma: the series' normal minute-to-minute noise, as a ratio. 0.1 means a typical minute
    strays about 10% from the level. It is measured over the same window, from each minute's
    distance to the level, using the median distance (scaled by MAD_TO_SIGMA to be comparable
    to a standard deviation) so a few outliers do not inflate it. Mostly-zero rates measure
    it differently, see _estimate_band.

    The band spans k sigmas each way: expected * e^(-k * sigma) to expected * e^(k * sigma).
    A value's z-score (ExpectedValue.zscore) is how many sigmas it sits from expected, so a
    value on the band's edge scores +-k.
    """

    # How many minutes before t to learn the level and sigma from.
    window_min: int = 60
    # Fewest usable minutes needed for an expected value. With fewer, expected() returns
    # None, so a new or sparse series is not judged against a guess from a handful of points.
    min_points: int = 10
    # Minutes of history at which the band reaches its normal width. A shorter history is a
    # less certain estimate, so sigma is widened by sqrt(full_points / points): 1.7x at 10
    # points, 1x from 30 on.
    full_points: int = 30
    # Smallest allowed sigma. Without it a very steady series gets a band so tight that
    # routine jitter is flagged. At 0.1 and k = 4, the narrowest band is roughly expected / 1.5
    # to expected * 1.5. Stored shapes are rounded to 4.4% steps, well inside this floor, so
    # shape rounding alone does not look like a deviation.
    sigma_floor: float = 0.1
    # Band width, in sigmas each way from expected. Larger k means a wider band and fewer
    # flags. A value exactly on the band's edge has a z-score of +-k.
    k: float = 4.0
    # Minutes already flagged as anomalous (excluded_minutes) are left out of the window, so
    # an ongoing incident does not drag the level toward itself and hide its own
    # continuation. Each one is replaced by the nearest unflagged minute before the window,
    # searching at most this far back (25 hours). When the series has stored shapes, the
    # search also stops at their first hour, since earlier minutes have no shape to adjust
    # them by. Once an incident outlasts this reach, too few minutes remain and there is no
    # expected value.
    reach_back_min: int = 25 * 60


class Baseline:
    def __init__(
        self, shapes: Mapping[SeriesKey, SeriesShape], cfg: BaselineConfig | None = None
    ) -> None:
        self.shapes = shapes
        self.cfg = cfg or BaselineConfig()

    def shape(self, key: SeriesKey, hour: Hour) -> ShapeMultiplier:
        """The shape multiplier of `hour`, or 1.0 without a stored shape.

        Relative shapes keep a level in the series' units, so a level frozen before the first
        daily build still projects correctly after it.
        """
        stored = self.shapes.get(key)
        if stored is None:
            return ShapeMultiplier(1.0)
        shape = stored.carried(hour)
        return ShapeMultiplier(1.0) if shape is None else shape

    def expected(
        self,
        key: SeriesKey,
        series: MinuteSeries,
        t: Minute,
        excluded_minutes: set[Minute],
        weights: MinuteSeries | None = None,
        pending: set[Minute] | None = None,
    ) -> ExpectedValue | None:
        """Estimate the level from prior minutes, replacing excluded observations with earlier ones."""
        points: list[tuple[Minute, ShapeMultiplier, float]] = []
        hour_shapes: dict[Hour, ShapeMultiplier] = {}

        def add(minute: Minute, value: float) -> None:
            hour = hour_of(minute)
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
            window_start = t - self.cfg.window_min * MINUTE
            earliest = window_start - self.cfg.reach_back_min * MINUTE
            if (stored := self.shapes.get(key)) is not None:
                # Stored shapes start at first_hour; an earlier minute's shape would be a guess.
                earliest = max(earliest, first_minute(stored.first_hour))
            minute = window_start - MINUTE
            while skipped and minute >= earliest:
                value = series.get(minute)
                if value is not None and minute not in excluded_minutes:
                    add(minute, value)
                    skipped -= 1
                minute -= MINUTE
        if len(points) < self.cfg.min_points:
            return None
        levels = [level_of(value, shape) for _, shape, value in points]
        level = Level(median([float(level) for level in levels]))
        band_points, pooled = points, False
        if not level and any(levels) and weight_key(key) is not None:
            # A mostly-zero rate's median misses intermittent failures. Pool its events and
            # denominators instead, ignoring recently flagged minutes while a change is pending.
            unflagged = [point for point in points if point[0] not in (pending or ())]
            if unflagged:
                unflagged_levels = [
                    (minute, level_of(value, shape)) for minute, shape, value in unflagged
                ]
                level = _pooled(unflagged_levels, weights)
                band_points, pooled = unflagged, True

        expected = expected_for(level, self.shape(key, hour_of(t)))
        offset = offset_for(key)
        return ExpectedValue(
            key,
            t,
            expected,
            len(points),
            *_estimate_band(self.cfg, band_points, level, expected, offset, pooled),
            offset=offset,
        )

    def anchored(
        self, key: SeriesKey, t: Minute, level: Level, sigma: float, point_count: int
    ) -> ExpectedValue:
        """Project a frozen episode level through t's seasonal shape."""
        expected = expected_for(level, self.shape(key, hour_of(t)))
        offset = offset_for(key)
        return ExpectedValue(
            key,
            t,
            expected,
            point_count,
            *_band(expected, offset, sigma, self.cfg.k),
            offset=offset,
        )


def _pooled(points: list[tuple[Minute, Level]], weights: MinuteSeries | None) -> Level:
    if weights:
        weighted = [(level, w) for minute, level in points if (w := weights.get(minute))]
        if total := sum(weight for _, weight in weighted):
            return Level(sum(level * weight for level, weight in weighted) / total)
    return Level(sum(float(level) for _, level in points) / len(points))


def _estimate_band(
    cfg: BaselineConfig,
    points: list[tuple[Minute, ShapeMultiplier, float]],
    level: Level,
    expected: float,
    offset: float,
    pooled: bool,
) -> tuple[float, float, float]:
    residuals = [
        math.log((value + offset) / (expected_for(level, shape) + offset))
        for _, shape, value in points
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
