from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from django.db import connections, router, transaction

from sentry.cache.backends.reconnectingmemcache import ReconnectingMemcache
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.models.options.project_option import ProjectOption
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.testutils.hybrid_cloud import simulated_transaction_watermarks
from sentry.utils.cache import cache


class ProjectOptionManagerTest(TestCase):
    def test_set_value(self) -> None:
        assert ProjectOption.objects.set_value(self.project, "foo", "bar") is True
        assert ProjectOption.objects.set_value(self.project, "foo", "bar") is False
        assert ProjectOption.objects.get(project=self.project, key="foo").value == "bar"

    def test_get_value(self) -> None:
        result = ProjectOption.objects.get_value(self.project, "foo")
        assert result is None

        ProjectOption.objects.create(project=self.project, key="foo", value="bar")
        result = ProjectOption.objects.get_value(self.project, "foo")
        assert result == "bar"

    def test_unset_value(self) -> None:
        ProjectOption.objects.unset_value(self.project, "foo")
        ProjectOption.objects.create(project=self.project, key="foo", value="bar")
        ProjectOption.objects.unset_value(self.project, "foo")
        assert not ProjectOption.objects.filter(project=self.project, key="foo").exists()

    def test_get_value_bulk(self) -> None:
        result = ProjectOption.objects.get_value_bulk([self.project], "foo")
        assert result == {self.project: None}

        ProjectOption.objects.create(project=self.project, key="foo", value="bar")
        result = ProjectOption.objects.get_value_bulk([self.project], "foo")
        assert result == {self.project: "bar"}


class ProjectOptionCacheTest(TransactionTestCase):
    def test_reload_task_local_cache_takes_values_saved_by_another_process(self) -> None:
        ProjectOption.objects.set_value(self.project, "foo", "bar")
        cache_key = ProjectOption.objects._make_key(self.project.id)
        stale = dict(ProjectOption.objects.get_all_values(self.project))

        # Another process saves a new value and reads it back into the shared cache.
        ProjectOption.objects.set_value(self.project, "foo", "baz")
        assert self.project.get_option("foo") == "baz"
        ProjectOption.objects._option_cache[cache_key] = stale
        assert ProjectOption.objects.get_value(self.project, "foo") == "bar"

        with self.assertNumQueries(0):
            ProjectOption.objects.reload_task_local_cache(self.project.id)
            assert self.project.get_option("foo") == "baz"

    def test_reload_task_local_cache_without_shared_cache_reads_the_database(self) -> None:
        ProjectOption.objects.set_value(self.project, "foo", "bar")
        cache_key = ProjectOption.objects._make_key(self.project.id)
        stale = dict(ProjectOption.objects.get_all_values(self.project))

        ProjectOption.objects.set_value(self.project, "foo", "baz")
        ProjectOption.objects._option_cache[cache_key] = stale
        assert cache.get(cache_key) is None

        ProjectOption.objects.reload_task_local_cache(self.project.id)

        with self.assertNumQueries(1):
            assert self.project.get_option("foo") == "baz"


class ProjectOptionTransactionTest(TransactionTestCase):
    @pytest.fixture(autouse=True)
    def disable_simulated_commits(self) -> Iterator[None]:
        # Use real commits, including when autocommit is managed manually.
        with (
            patch.dict(
                simulated_transaction_watermarks.state, {alias: -1 for alias in connections}
            ),
            in_test_hide_transaction_boundary(),
        ):
            yield

    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project(organization=self.create_organization(), teams=[])
        self.manager = ProjectOption.objects
        self.using = router.db_for_write(ProjectOption)
        self.cache_key = self.manager._make_key(self.project.id)
        self.manager.set_value(self.project, "foo", "old")
        self.before = dict(self.manager.get_all_values(self.project))

    def test_commit_evicts_and_first_read_repopulates(self) -> None:
        expected = self.before | {"foo": "new", "created": True}
        with transaction.atomic(using=self.using):
            # Only the writes, locking reads, and savepoints.
            with self.assertNumQueries(10):
                self.manager.set_value(self.project, "foo", "new")
                self.manager.set_value(self.project, "created", True)
            assert self.manager.get_all_values(self.project) == expected
            assert cache.get(self.cache_key) == self.before

        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        with self.assertNumQueries(1, using=self.using):
            assert self.manager.get_all_values(self.project) == expected
        assert cache.get(self.cache_key) == expected
        self.manager.clear_local_cache()
        with self.assertNumQueries(0, using=self.using):
            assert self.manager.get_all_values(self.project) == expected

    @patch("sentry.tasks.relay.schedule_invalidate_project_config")
    def test_late_commit_callback_only_evicts(self, invalidate: Mock) -> None:
        with (
            patch.object(transaction, "on_commit") as on_commit,
            transaction.atomic(using=self.using),
        ):
            self.project.update_option("foo", "first")
        on_commit.assert_called_once()
        first_callback = on_commit.call_args.args[0]

        self.project.update_option("foo", "second")
        assert self.project.get_option("foo") == "second"
        assert cache.get(self.cache_key)["foo"] == "second"

        # A delayed callback can discard a newer cache entry but must never publish a snapshot.
        with self.assertNumQueries(0, using=self.using):
            first_callback()
        assert invalidate.call_count == 2
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        assert self.project.get_option("foo") == "second"

    def test_delete_evicts_cached_value(self) -> None:
        self.project.delete_option("foo")
        assert cache.get(self.cache_key) is None
        assert self.cache_key not in self.manager._option_cache
        assert self.project.get_option("foo", "default") == "default"
        assert "foo" not in cache.get(self.cache_key)

    def test_delete_existing_option_invalidates_once_after_commit(self) -> None:
        self._assert_delete_invalidation("foo", "projectoption.post_delete")

    def test_delete_missing_option_invalidates_once_after_commit(self) -> None:
        self._assert_delete_invalidation("missing", "projectoption.unset_value")

    def _assert_delete_invalidation(self, key: str, trigger: str) -> None:
        with (
            patch.object(cache, "delete", wraps=cache.delete) as evict,
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
        ):
            with transaction.atomic(using=self.using):
                self.project.delete_option(key)
                evict.assert_not_called()
                invalidate.assert_not_called()

        evict.assert_called_once_with(self.cache_key)
        invalidate.assert_called_once_with(
            project_id=self.project.id,
            trigger=trigger,
            trigger_details=key,
            transaction_db=self.using,
            retry_option_eviction=False,
        )

    def test_epoch_default_uses_already_loaded_options(self) -> None:
        with transaction.atomic(using=self.using):
            self.project.update_option("sentry:option-epoch", 14)
            with self.assertNumQueries(1, using=self.using):
                assert self.project.get_option("sentry:default_loader_version") == "9.x"

            self.project.delete_option("sentry:option-epoch")
            with self.assertNumQueries(1, using=self.using):
                assert self.project.get_option("sentry:default_loader_version") == "4.x"

    def test_records_confirmed_memcached_eviction_in_autocommit(self) -> None:
        backend = Mock(spec=ReconnectingMemcache)
        backend.delete_confirmed.return_value = True
        with (
            patch("sentry.db.models.manager.option.caches", {"default": backend}),
            patch("sentry.db.models.manager.option.metrics") as metrics,
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
        ):
            self.project.update_option("foo", "new")

        backend.delete_confirmed.assert_called_once_with(self.cache_key)
        metrics.incr.assert_called_once_with(
            "cache.memcache.option_eviction",
            tags={"scope": "project", "outcome": "confirmed"},
            sample_rate=1.0,
        )
        invalidate.assert_called_once()
        assert invalidate.call_args.kwargs["retry_option_eviction"] is False

    def test_immediate_eviction_failure_reaches_caller_and_still_invalidates_relay(self) -> None:
        backend = Mock(spec=ReconnectingMemcache)
        backend.delete_confirmed.side_effect = RuntimeError("cache unavailable")
        with (
            patch("sentry.db.models.manager.option.caches", {"default": backend}),
            patch("sentry.db.models.manager.option.metrics") as metrics,
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            pytest.raises(RuntimeError, match="cache unavailable"),
        ):
            self.project.update_option("foo", "new")

        metrics.incr.assert_called_once_with(
            "cache.memcache.option_eviction",
            tags={"scope": "project", "outcome": "unconfirmed"},
            sample_rate=1.0,
        )
        invalidate.assert_called_once()
        assert invalidate.call_args.kwargs["retry_option_eviction"] is True
        assert self.cache_key not in self.manager._option_cache

    def test_failed_eviction_still_invalidates_relay(self) -> None:
        sibling_callback = Mock()
        with (
            patch.object(cache, "delete", side_effect=RuntimeError("cache unavailable")),
            patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
            patch("sentry.models.options.project_option.logger") as logger,
        ):
            with transaction.atomic(using=self.using):
                self.manager.set_value(self.project, "foo", "new")
                transaction.on_commit(sibling_callback, using=self.using)

        assert self.manager.get(project=self.project, key="foo").value == "new"
        invalidate.assert_called_once_with(
            project_id=self.project.id,
            trigger="projectoption.set_value",
            trigger_details="foo",
            transaction_db=self.using,
            retry_option_eviction=True,
        )
        logger.exception.assert_called_once_with(
            "projectoption.cache_eviction_failed",
            extra={
                "project_id": self.project.id,
                "using": self.using,
                "update_reason": "projectoption.set_value",
                "option_key": "foo",
            },
        )
        sibling_callback.assert_called_once_with()
        assert self.cache_key not in self.manager._option_cache

    def test_failed_relay_invalidation_does_not_interrupt_commit_callbacks(self) -> None:
        sibling_callback = Mock()
        with (
            patch(
                "sentry.tasks.relay.schedule_invalidate_project_config",
                side_effect=RuntimeError("scheduler unavailable"),
            ),
            self.assertLogs("sentry.models.options.project_option", level="ERROR") as logs,
        ):
            with transaction.atomic(using=self.using):
                self.manager.set_value(self.project, "foo", "new")
                transaction.on_commit(sibling_callback, using=self.using)

        assert self.manager.get(project=self.project, key="foo").value == "new"
        assert cache.get(self.cache_key) is None
        assert [record.getMessage() for record in logs.records] == [
            "projectoption.relay_invalidation_failed"
        ]
        sibling_callback.assert_called_once_with()

    def test_rollback_preserves_cached_options(self) -> None:
        with transaction.atomic(using=self.using):
            self.manager.set_value(self.project, "foo", "new")
            self.manager.set_value(self.project, "created", True)
            assert cache.get(self.cache_key) == self.before
            transaction.set_rollback(True, using=self.using)

        assert cache.get(self.cache_key) == self.before
        assert self.manager.get_all_values(self.project) == self.before

    def test_nested_rollback_only_exposes_committed_state(self) -> None:
        with transaction.atomic(using=self.using):
            self.manager.set_value(self.project, "foo", "outer")
            with transaction.atomic(using=self.using):
                self.manager.set_value(self.project, "foo", "inner")
                self.manager.set_value(self.project, "rolled-back-option", True)
                transaction.set_rollback(True, using=self.using)
            assert self.project.get_option("foo") == "outer"
            assert cache.get(self.cache_key)["foo"] == "old"

        assert cache.get(self.cache_key) is None
        assert self.project.get_option("foo") == "outer"
        assert "rolled-back-option" not in cache.get(self.cache_key)

    def test_cold_read_does_not_publish_uncommitted_data(self) -> None:
        with transaction.atomic(using=self.using):
            self.manager.set_value(self.project, "foo", "new")
            cache.delete(self.cache_key)
            self.manager.clear_local_cache()
            assert self.project.get_option("foo") == "new"
            assert cache.get(self.cache_key) is None
            assert self.cache_key not in self.manager._option_cache
            transaction.set_rollback(True, using=self.using)

        assert self.project.get_option("foo") == "old"
        assert cache.get(self.cache_key)["foo"] == "old"

    def test_manual_transactions(self) -> None:
        connection = transaction.get_connection(self.using)
        connection.set_autocommit(False)
        try:
            self.manager.set_value(self.project, "foo", "committed")
            assert cache.get(self.cache_key)["foo"] == "old"
            connection.commit()
            connection.set_autocommit(True)
            assert cache.get(self.cache_key) is None
            assert self.project.get_option("foo") == "committed"
            assert cache.get(self.cache_key)["foo"] == "committed"

            connection.set_autocommit(False)
            self.manager.set_value(self.project, "foo", "rolled-back")
            assert self.project.get_option("foo") == "rolled-back"
            assert cache.get(self.cache_key)["foo"] == "committed"
        finally:
            connection.rollback()
            connection.set_autocommit(True)

        assert cache.get(self.cache_key)["foo"] == "committed"
        assert self.project.get_option("foo") == "committed"
