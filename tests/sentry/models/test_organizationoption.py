from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from django.db import OperationalError, connections, router, transaction

from sentry.cache.backends.reconnectingmemcache import ReconnectingMemcache
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.models.options.organization_option import OrganizationOption
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.testutils.hybrid_cloud import simulated_transaction_watermarks
from sentry.utils.cache import cache


class OrganizationOptionManagerTest(TestCase):
    def test_set_value(self) -> None:
        OrganizationOption.objects.set_value(self.organization, "foo", "bar")
        assert (
            OrganizationOption.objects.get(organization=self.organization, key="foo").value == "bar"
        )

    def test_get_value(self) -> None:
        result = OrganizationOption.objects.get_value(self.organization, "foo")
        assert result is None

        OrganizationOption.objects.create(organization=self.organization, key="foo", value="bar")
        result = OrganizationOption.objects.get_value(self.organization, "foo")
        assert result == "bar"

    def test_unset_value(self) -> None:
        OrganizationOption.objects.unset_value(self.organization, "foo")
        OrganizationOption.objects.create(organization=self.organization, key="foo", value="bar")
        OrganizationOption.objects.unset_value(self.organization, "foo")
        assert not OrganizationOption.objects.filter(
            organization=self.organization, key="foo"
        ).exists()

    def test_get_value_bulk(self) -> None:
        result = OrganizationOption.objects.get_value_bulk([self.organization], "foo")
        assert result == {self.organization: None}

        OrganizationOption.objects.create(organization=self.organization, key="foo", value="bar")
        result = OrganizationOption.objects.get_value_bulk([self.organization], "foo")
        assert result == {self.organization: "bar"}


class OrganizationOptionCacheTest(TransactionTestCase):
    def test_reload_task_local_cache_takes_values_saved_by_another_process(self) -> None:
        OrganizationOption.objects.set_value(self.organization, "foo", "bar")
        cache_key = OrganizationOption.objects._make_key(self.organization.id)
        stale = dict(OrganizationOption.objects.get_all_values(self.organization))

        # Another process saves a new value and reads it back into the shared cache.
        OrganizationOption.objects.set_value(self.organization, "foo", "baz")
        assert self.organization.get_option("foo") == "baz"
        OrganizationOption.objects._option_cache[cache_key] = stale
        assert OrganizationOption.objects.get_value(self.organization, "foo") == "bar"

        with self.assertNumQueries(0):
            OrganizationOption.objects.reload_task_local_cache(self.organization.id)
            assert self.organization.get_option("foo") == "baz"

    def test_reload_task_local_cache_without_shared_cache_reads_the_database(self) -> None:
        OrganizationOption.objects.set_value(self.organization, "foo", "bar")
        cache_key = OrganizationOption.objects._make_key(self.organization.id)
        stale = dict(OrganizationOption.objects.get_all_values(self.organization))

        OrganizationOption.objects.set_value(self.organization, "foo", "baz")
        OrganizationOption.objects._option_cache[cache_key] = stale
        assert cache.get(cache_key) is None

        OrganizationOption.objects.reload_task_local_cache(self.organization.id)

        with self.assertNumQueries(1):
            assert self.organization.get_option("foo") == "baz"


class OrganizationOptionTransactionTest(TransactionTestCase):
    @pytest.fixture(autouse=True)
    def disable_simulated_commits(self) -> Iterator[None]:
        # Run callbacks only at real database commits, including manual transactions.
        with (
            patch.dict(
                simulated_transaction_watermarks.state, {alias: -1 for alias in connections}
            ),
            in_test_hide_transaction_boundary(),
        ):
            yield

    def setUp(self) -> None:
        super().setUp()
        self.manager = OrganizationOption.objects
        self.using = router.db_for_write(OrganizationOption)
        self.cache_key = self.manager._make_key(self.organization.id)
        self.manager.set_value(self.organization, "foo", "old")
        self.before = dict(self.manager.get_all_values(self.organization))

    def test_commit_evicts_before_relay_and_first_read_repopulates(self) -> None:
        observed: list[tuple[bool, bool]] = []

        def record_cached_options(**kwargs: object) -> None:
            observed.append(
                (
                    cache.get(self.cache_key) is not None,
                    self.cache_key in self.manager._option_cache,
                )
            )

        with patch(
            "sentry.tasks.relay.schedule_invalidate_project_config",
            side_effect=record_cached_options,
        ) as invalidate:
            with transaction.atomic(using=self.using):
                assert self.organization.update_option("foo", "new") is True
                assert self.organization.get_option("foo") == "new"
                assert self.cache_key not in self.manager._option_cache
                assert cache.get(self.cache_key) == self.before
                invalidate.assert_not_called()

            invalidate.assert_called_once_with(
                organization_id=self.organization.id,
                trigger="organizationoption.post_save",
                transaction_db=self.using,
                retry_option_eviction=False,
            )
        assert observed == [(False, False)]
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        expected = self.before | {"foo": "new"}
        with self.assertNumQueries(1, using=self.using):
            assert self.manager.get_all_values(self.organization) == expected
        assert cache.get(self.cache_key) == expected
        self.manager.clear_local_cache()
        with self.assertNumQueries(0, using=self.using):
            assert self.organization.get_option("foo") == "new"

    @patch("sentry.tasks.relay.schedule_invalidate_project_config")
    def test_late_commit_callback_only_evicts(self, invalidate: Mock) -> None:
        with (
            patch.object(transaction, "on_commit") as on_commit,
            transaction.atomic(using=self.using),
        ):
            self.organization.update_option("foo", "first")
        on_commit.assert_called_once()
        first_callback = on_commit.call_args.args[0]

        self.organization.update_option("foo", "second")
        assert self.organization.get_option("foo") == "second"
        assert cache.get(self.cache_key)["foo"] == "second"

        # A delayed callback may evict a newer cache entry, but cannot publish an old value.
        with self.assertNumQueries(0, using=self.using):
            first_callback()
        assert invalidate.call_count == 2
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        assert self.organization.get_option("foo") == "second"

    def test_rollback_preserves_cached_options(self) -> None:
        with (
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            transaction.atomic(using=self.using),
        ):
            self.manager.set_value(self.organization, "foo", "new")
            self.manager.set_value(self.organization, "created", True)
            transaction.set_rollback(True, using=self.using)

        invalidate.assert_not_called()
        assert self.manager.get(organization=self.organization, key="foo").value == "old"
        assert cache.get(self.cache_key)["foo"] == "old"
        assert self.organization.get_option("foo") == "old"
        assert self.organization.get_option("created") is None

    def test_nested_rollback_only_exposes_committed_state(self) -> None:
        with (
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            transaction.atomic(using=self.using),
        ):
            self.organization.update_option("foo", "outer")
            with transaction.atomic(using=self.using):
                self.organization.delete_option("foo")
                assert self.organization.get_option("foo") is None
                transaction.set_rollback(True, using=self.using)
            assert self.organization.get_option("foo") == "outer"
            assert cache.get(self.cache_key)["foo"] == "old"

        invalidate.assert_called_once()
        assert cache.get(self.cache_key) is None
        assert self.organization.get_option("foo") == "outer"
        assert cache.get(self.cache_key)["foo"] == "outer"

    def test_delete_evicts_once_after_commit(self) -> None:
        with (
            patch.object(cache, "delete", wraps=cache.delete) as evict,
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            transaction.atomic(using=self.using),
        ):
            self.organization.delete_option("foo")
            assert self.organization.get_option("foo") is None
            assert cache.get(self.cache_key)["foo"] == "old"
            evict.assert_not_called()
            invalidate.assert_not_called()

        evict.assert_called_once_with(self.cache_key)
        invalidate.assert_called_once_with(
            organization_id=self.organization.id,
            trigger="organizationoption.post_delete",
            transaction_db=self.using,
            retry_option_eviction=False,
        )
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        assert self.organization.get_option("foo") is None
        assert "foo" not in cache.get(self.cache_key)

    def test_delete_missing_option_evicts_stale_value(self) -> None:
        cache.set(self.cache_key, self.before | {"missing": "stale"})
        self.manager.reload_task_local_cache(self.organization.id)
        with (
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            transaction.atomic(using=self.using),
        ):
            self.organization.delete_option("missing")
            assert cache.get(self.cache_key)["missing"] == "stale"
            invalidate.assert_not_called()

        invalidate.assert_called_once_with(
            organization_id=self.organization.id,
            trigger="organizationoption.unset_value",
            transaction_db=self.using,
            retry_option_eviction=False,
        )
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        assert self.organization.get_option("missing") is None

    def test_transactional_read_bypasses_warm_caches(self) -> None:
        with transaction.atomic(using=self.using):
            # QuerySet.update skips post_save, so both caches still contain the old value.
            self.manager.filter(organization=self.organization, key="foo").update(value="new")
            assert self.organization.get_option("foo") == "new"
            assert self.manager._option_cache[self.cache_key]["foo"] == "old"
            assert cache.get(self.cache_key)["foo"] == "old"
            transaction.set_rollback(True, using=self.using)

        assert self.organization.get_option("foo") == "old"

    def test_cold_read_does_not_publish_uncommitted_data(self) -> None:
        cache.delete(self.cache_key)
        self.manager.clear_local_cache()
        with transaction.atomic(using=self.using):
            self.manager.filter(organization=self.organization, key="foo").update(value="new")
            assert self.organization.get_option("foo") == "new"
            assert cache.get(self.cache_key) is None
            assert self.cache_key not in self.manager._option_cache
            transaction.set_rollback(True, using=self.using)

        with patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate:
            assert self.organization.get_option("foo") == "old"
            assert cache.get(self.cache_key)["foo"] == "old"
            invalidate.assert_not_called()

    def test_manual_transactions(self) -> None:
        connection = transaction.get_connection(self.using)
        connection.set_autocommit(False)
        try:
            self.organization.update_option("foo", "committed")
            assert self.organization.get_option("foo") == "committed"
            assert cache.get(self.cache_key)["foo"] == "old"
            connection.commit()
            connection.set_autocommit(True)
            assert cache.get(self.cache_key) is None
            assert self.organization.get_option("foo") == "committed"
            assert cache.get(self.cache_key)["foo"] == "committed"

            connection.set_autocommit(False)
            self.organization.update_option("foo", "discarded")
            assert self.organization.get_option("foo") == "discarded"
        finally:
            connection.rollback()
            connection.set_autocommit(True)

        assert cache.get(self.cache_key)["foo"] == "committed"
        assert self.organization.get_option("foo") == "committed"

    def test_records_unconfirmed_memcached_eviction_only_after_commit(self) -> None:
        backend = Mock(spec=ReconnectingMemcache)
        backend.delete_confirmed.return_value = False
        with (
            patch("sentry.db.models.manager.option.caches", {"default": backend}),
            patch("sentry.db.models.manager.option.metrics") as metrics,
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
        ):
            with transaction.atomic(using=self.using):
                self.organization.update_option("foo", "new")
                metrics.incr.assert_not_called()

        backend.delete_confirmed.assert_called_once_with(self.cache_key)
        metrics.incr.assert_called_once_with(
            "cache.memcache.option_eviction",
            tags={"scope": "organization", "outcome": "unconfirmed"},
            sample_rate=1.0,
        )
        invalidate.assert_called_once()
        assert invalidate.call_args.kwargs["retry_option_eviction"] is True

    def test_failed_eviction_still_invalidates_relay(self) -> None:
        sibling_callback = Mock()
        with (
            patch.object(cache, "delete", side_effect=RuntimeError("cache unavailable")),
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            self.assertLogs("sentry.models.options.organization_option", level="ERROR") as logs,
            transaction.atomic(using=self.using),
        ):
            self.organization.update_option("foo", "new")
            transaction.on_commit(sibling_callback, using=self.using)

        assert logs.records[0].getMessage() == "organizationoption.cache_eviction_failed"
        sibling_callback.assert_called_once_with()
        invalidate.assert_called_once()
        assert self.cache_key not in self.manager._option_cache
        assert self.manager.get(organization=self.organization, key="foo").value == "new"

    def test_failed_relay_invalidation_does_not_interrupt_other_callbacks(self) -> None:
        sibling_callback = Mock()
        with (
            patch(
                "sentry.tasks.relay.schedule_invalidate_project_config",
                side_effect=RuntimeError("scheduler unavailable"),
            ),
            self.assertLogs("sentry.models.options.organization_option", level="ERROR") as logs,
            transaction.atomic(using=self.using),
        ):
            self.organization.update_option("foo", "new")
            transaction.on_commit(sibling_callback, using=self.using)

        assert logs.records[0].getMessage() == "organizationoption.relay_invalidation_failed"
        assert cache.get(self.cache_key) is None
        sibling_callback.assert_called_once_with()
        assert self.manager.get(organization=self.organization, key="foo").value == "new"

    def test_immediate_eviction_failure_reaches_caller_and_still_invalidates_relay(self) -> None:
        option = self.manager.get(organization=self.organization, key="foo")
        option.value = "new"
        with (
            patch.object(cache, "delete", side_effect=RuntimeError("cache unavailable")),
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            pytest.raises(RuntimeError, match="cache unavailable"),
        ):
            option.save(using=self.using)

        invalidate.assert_called_once()
        assert self.cache_key not in self.manager._option_cache
        assert self.manager.get(organization=self.organization, key="foo").value == "new"

    def test_cold_read_propagates_database_failure(self) -> None:
        cache.delete(self.cache_key)
        self.manager.clear_local_cache()
        with (
            patch.object(self.manager, "_get_values_from_database", side_effect=OperationalError),
            pytest.raises(OperationalError),
        ):
            self.organization.get_option("foo")
