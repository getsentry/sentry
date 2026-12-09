import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TypedDict

SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class Bump:
    start: int
    length: int
    height: float = 0
    scale: float = 1
    ramp: int = 0


@dataclass(frozen=True)
class SeriesShape:
    point_count: int
    level: float
    daily_swing: float = 0
    noise: float = 0
    bumps: Sequence[Bump] = ()
    seed: int = 0
    decimals: int = 0


class TimeseriesPoint(TypedDict):
    name: int
    value: float


def get_bump_strength(bump: Bump, index: int) -> float:
    bump_end = bump.start + bump.length

    if not bump.start <= index < bump_end:
        return 0

    points_since_start = index - bump.start + 1

    points_until_end = bump_end - index

    ramp_length = bump.ramp + 1

    return min(1, points_since_start / ramp_length, points_until_end / ramp_length)


def apply_bump(value: float, bump: Bump, index: int) -> float:
    strength = get_bump_strength(bump, index)

    scale = 1 + (bump.scale - 1) * strength

    return value * scale + bump.height * strength


def apply_bumps(value: float, bumps: Sequence[Bump], index: int) -> float:
    for bump in bumps:
        value = apply_bump(value, bump, index)

    return value


def build_expected_values(
    shape: SeriesShape, interval_seconds: int, first_index: int = 0
) -> list[float]:
    points_per_day = SECONDS_PER_DAY / interval_seconds

    return [
        shape.level + shape.daily_swing * math.sin(2 * math.pi * index / points_per_day)
        for index in range(first_index, shape.point_count)
    ]


def build_series_values(
    shape: SeriesShape, interval_seconds: int, history_point_count: int = 0
) -> list[float]:
    first_index = -history_point_count

    expected_values = build_expected_values(shape, interval_seconds, first_index)

    noise_generator = random.Random(shape.seed)

    noisy_values = [value + noise_generator.gauss(0, shape.noise) for value in expected_values]

    bumped_values = [
        apply_bumps(value, shape.bumps, index)
        for index, value in enumerate(noisy_values, start=first_index)
    ]

    return [round(max(value, 0), shape.decimals) for value in bumped_values]


def get_bucket_starts_ms(chart_end: datetime, point_count: int, interval_seconds: int) -> list[int]:
    chart_end_ms = int(chart_end.timestamp() * 1000)

    interval_ms = interval_seconds * 1000

    return [chart_end_ms - (point_count - index) * interval_ms for index in range(point_count)]


def build_timeseries_points(
    values: Sequence[float], bucket_starts_ms: Sequence[int]
) -> list[TimeseriesPoint]:
    return [
        {"name": bucket_start_ms, "value": value}
        for bucket_start_ms, value in zip(bucket_starts_ms, values)
    ]
