from __future__ import annotations

from sentry import options


def get_sample_rate_overrides() -> dict[int, float]:
    """
    Return the validated per-project sample rate overrides, as configured via the
    ``dynamic-sampling.sample-rate-override-per-project`` option.

    The option maps a stringified project id to a fixed sample rate that replaces the
    rate project balancing computes. Entries with an invalid id or an out-of-range or
    invalid rate are skipped.
    """
    overrides: dict[int, float] = {}
    for raw_id, raw_rate in options.get(
        "dynamic-sampling.sample-rate-override-per-project"
    ).items():
        try:
            project_id = int(raw_id)
            rate = float(raw_rate)
        except (TypeError, ValueError):
            continue
        if 0.0 <= rate <= 1.0:
            overrides[project_id] = rate
    return overrides
