from sentry.sentry_metrics.configuration import UseCaseKey
from sentry.sentry_metrics.indexer.base import UseCaseKeyCollection
from sentry.sentry_metrics.indexer.cache import CachingIndexer
from sentry.sentry_metrics.indexer.postgres.postgres_v2 import (
    PGStringIndexerV2,
    PostgresIndexer,
    indexer_cache,
)
from sentry.sentry_metrics.indexer.strings import SHARED_STRINGS
from sentry.sentry_metrics.use_case_id_registry import UseCaseID
from sentry.testutils.cases import TestCase
from sentry.utils.cache import cache


class PostgresIndexerV2Test(TestCase):
    def setUp(self) -> None:
        self.strings = {"hello", "hey", "hi"}
        self.indexer = CachingIndexer(indexer_cache, PGStringIndexerV2())
        self.org2 = self.create_organization()
        self.use_case_id = UseCaseID.SESSIONS
        self.use_case_key = UseCaseKey.RELEASE_HEALTH
        self.cache_namespace = self.use_case_id.value

    def tearDown(self) -> None:
        cache.clear()

    def test_get_db_records(self) -> None:
        """
        Make sure that calling `_get_db_records` doesn't populate the cache
        """
        key = f"{self.use_case_id.value}:123:oop"

        assert indexer_cache.get("br", key) is None

        assert isinstance(self.indexer.indexer, PGStringIndexerV2)
        self.indexer.indexer._get_db_records(
            UseCaseKeyCollection({self.use_case_id: {123: {"oop"}}})
        )

        assert indexer_cache.get("br", key) is None

    def test_resolve_unsupported_use_case_returns_none(self) -> None:
        assert (
            PGStringIndexerV2().resolve(
                UseCaseID.SESSIONS, self.org2.id, "c:custom/checkout.failed@none"
            )
            is None
        )

    def test_bulk_resolve(self) -> None:
        indexer = PostgresIndexer()
        a = indexer.record(self.use_case_id, self.org2.id, "aaa")
        b = indexer.record(self.use_case_id, self.org2.id, "bbb")

        with self.assertNumQueries(1):
            assert indexer.bulk_resolve(
                self.use_case_id, self.org2.id, ["aaa", "production", "bbb", "not-indexed"]
            ) == {"aaa": a, "bbb": b, "production": SHARED_STRINGS["production"]}

    def test_bulk_resolve_nothing(self) -> None:
        with self.assertNumQueries(0):
            assert PostgresIndexer().bulk_resolve(self.use_case_id, self.org2.id, []) == {}

    def test_bulk_resolve_unsupported_use_case_returns_nothing(self) -> None:
        assert (
            PGStringIndexerV2().bulk_resolve(UseCaseID.PROFILES, self.org2.id, ["production"]) == {}
        )
