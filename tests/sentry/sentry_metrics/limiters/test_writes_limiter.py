from unittest.mock import patch

from sentry.sentry_metrics.configuration import RELEASE_HEALTH_PG_NAMESPACE
from sentry.sentry_metrics.indexer.base import UseCaseKeyCollection
from sentry.sentry_metrics.indexer.limiters.writes import WritesLimiter
from sentry.sentry_metrics.use_case_id_registry import UseCaseID
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options

WRITES_LIMITERS = {
    RELEASE_HEALTH_PG_NAMESPACE: WritesLimiter(RELEASE_HEALTH_PG_NAMESPACE, **{}),
}


def get_writes_limiter(namespace: str) -> WritesLimiter:
    return WRITES_LIMITERS[namespace]


MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS = {
    UseCaseID.SESSIONS: "sentry-metrics.writes-limiter.limits.releasehealth",
    UseCaseID.METRIC_STATS: "sentry-metrics.writes-limiter.limits.uc1",
    UseCaseID.PROFILES: "sentry-metrics.writes-limiter.limits.uc2",
}


@patch(
    "sentry.sentry_metrics.indexer.limiters.writes.USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS",
    MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS,
)
def test_writes_limiter_no_limits() -> None:
    with override_options(
        {
            "sentry-metrics.writes-limiter.limits.releasehealth.global": [],
            "sentry-metrics.writes-limiter.limits.releasehealth.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc1.global": [],
            "sentry-metrics.writes-limiter.limits.uc1.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc2.global": [],
            "sentry-metrics.writes-limiter.limits.uc2.per-org": [],
        },
    ):
        writes_limiter = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        use_case_keys = UseCaseKeyCollection(
            {
                UseCaseID.SESSIONS: {
                    1: {"a", "b", "c"},
                    2: {"a", "b", "c"},
                },
                UseCaseID.METRIC_STATS: {
                    10: {"x", "y", "z"},
                    11: {"a", "b", "c"},
                },
                UseCaseID.PROFILES: {
                    3: {"x", "y", "z"},
                    4: {"a", "b", "c"},
                },
            }
        )
        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert not state.dropped_strings
            assert state.accepted_keys.as_tuples() == use_case_keys.as_tuples()


@patch(
    "sentry.sentry_metrics.indexer.limiters.writes.USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS",
    MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS,
)
def test_writes_limiter_doesnt_limit() -> None:
    with override_options(
        {
            "sentry-metrics.writes-limiter.limits.releasehealth.global": [],
            "sentry-metrics.writes-limiter.limits.releasehealth.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 1}
            ],
            "sentry-metrics.writes-limiter.limits.uc1.global": [],
            "sentry-metrics.writes-limiter.limits.uc1.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 2}
            ],
            "sentry-metrics.writes-limiter.limits.uc2.global": [],
            "sentry-metrics.writes-limiter.limits.uc2.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 3}
            ],
        },
    ):
        writes_limiter = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        use_case_keys = UseCaseKeyCollection(
            {
                UseCaseID.SESSIONS: {
                    1: {"a"},
                    2: {"b"},
                },
                UseCaseID.METRIC_STATS: {
                    3: {"c", "d"},
                    4: {"e", "f"},
                },
                UseCaseID.PROFILES: {
                    5: {"g", "h", "i"},
                    6: {"j", "k", "l"},
                },
            }
        )

        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert not state.dropped_strings
            assert state.accepted_keys.as_tuples() == use_case_keys.as_tuples()


@patch(
    "sentry.sentry_metrics.indexer.limiters.writes.USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS",
    MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS,
)
def test_writes_limiter_org_limit() -> None:
    with override_options(
        {
            "sentry-metrics.writes-limiter.limits.releasehealth.global": [],
            "sentry-metrics.writes-limiter.limits.releasehealth.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 0}
            ],
            "sentry-metrics.writes-limiter.limits.uc1.global": [],
            "sentry-metrics.writes-limiter.limits.uc1.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 1}
            ],
            "sentry-metrics.writes-limiter.limits.uc2.global": [],
            "sentry-metrics.writes-limiter.limits.uc2.per-org": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 2}
            ],
        },
    ):
        writes_limiter = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        use_case_keys = UseCaseKeyCollection(
            {
                UseCaseID.SESSIONS: {
                    1: {"a"},
                    2: {"b"},
                },
                UseCaseID.METRIC_STATS: {
                    3: {"c", "d"},
                    4: {"e", "f"},
                },
                UseCaseID.PROFILES: {
                    5: {"g", "h", "i"},
                    6: {"j", "k", "l"},
                },
            }
        )

        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert len(state.dropped_strings) == 6
            assert sorted(ds.use_case_key_result.org_id for ds in state.dropped_strings) == [
                1,
                2,
                3,
                4,
                5,
                6,
            ]
            assert sorted(org_id for _, org_id, _ in state.accepted_keys.as_tuples()) == [
                3,
                4,
                5,
                5,
                6,
                6,
            ]


@patch(
    "sentry.sentry_metrics.indexer.limiters.writes.USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS",
    MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS,
)
def test_writes_limiter_global_limit() -> None:
    with override_options(
        {
            "sentry-metrics.writes-limiter.limits.releasehealth.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 1}
            ],
            "sentry-metrics.writes-limiter.limits.releasehealth.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc1.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 2}
            ],
            "sentry-metrics.writes-limiter.limits.uc1.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc2.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 3}
            ],
            "sentry-metrics.writes-limiter.limits.uc2.per-org": [],
        },
    ):
        writes_limiter = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        # edgecase: each organization's quota fits into the global quota
        # individually, but not in total.
        use_case_keys = UseCaseKeyCollection(
            {
                UseCaseID.SESSIONS: {
                    1: {"a"},
                    2: {"b"},
                },
                UseCaseID.METRIC_STATS: {
                    3: {"c", "d"},
                    4: {"e", "f"},
                },
                UseCaseID.PROFILES: {
                    5: {"g", "h", "i"},
                    6: {"j", "k", "l"},
                },
            }
        )

        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert len(state.dropped_strings) == 6


# The limiter counts in fixed 10-second windows aligned to the clock. Freeze the clock
# so every check_write_limits call lands in the same window, instead of a later call
# getting a fresh quota when the test runs across a window boundary.
@freeze_time("2000-01-01")
@patch(
    "sentry.sentry_metrics.indexer.limiters.writes.USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS",
    MOCK_USE_CASE_ID_WRITES_LIMIT_QUOTA_OPTIONS,
)
def test_writes_limiter_respects_use_case_id() -> None:
    """
    Here we test that a use_case_id currently exceededing quota results in
    dropping all strings for subsequent calls to check_write_limits
    """
    with override_options(
        {
            "sentry-metrics.writes-limiter.limits.releasehealth.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 6}
            ],
            "sentry-metrics.writes-limiter.limits.releasehealth.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc1.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 6}
            ],
            "sentry-metrics.writes-limiter.limits.uc1.per-org": [],
            "sentry-metrics.writes-limiter.limits.uc2.global": [
                {"window_seconds": 10, "granularity_seconds": 10, "limit": 6}
            ],
            "sentry-metrics.writes-limiter.limits.uc2.per-org": [],
        },
    ):
        writes_limiter = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        use_case_keys = UseCaseKeyCollection(
            {
                UseCaseID.SESSIONS: {
                    1: {"a", "b", "c"},
                    2: {"a", "b", "c"},
                },
                UseCaseID.METRIC_STATS: {
                    10: {"x", "y", "z"},
                    11: {"a", "b", "c"},
                },
                UseCaseID.PROFILES: {
                    3: {"x", "y", "z"},
                    4: {"a", "b", "c"},
                },
            }
        )

        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert len(state.dropped_strings) == 0

        with writes_limiter.check_write_limits(use_case_keys) as state:
            assert len(state.dropped_strings) == 18

        writes_limiter_rh = get_writes_limiter(RELEASE_HEALTH_PG_NAMESPACE)

        with writes_limiter_rh.check_write_limits(use_case_keys) as state:
            assert len(state.dropped_strings) == 18
