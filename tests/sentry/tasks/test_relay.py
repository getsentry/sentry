import contextlib
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any, cast
from unittest import mock

import pytest
from django.db import connections, router, transaction
from django.test import override_settings

from sentry.cache.backends.reconnectingmemcache import ReconnectingMemcache
from sentry.db.models.manager.option import OptionManager
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey, ProjectKeyStatus
from sentry.relay.projectconfig_cache.redis import RedisProjectConfigCache
from sentry.relay.projectconfig_debounce_cache.redis import RedisProjectConfigDebounceCache
from sentry.tasks.relay import (
    _schedule_invalidate_project_config,
    build_project_config,
    compute_projectkey_config,
    invalidate_project_config,
    recover_option_cache,
    schedule_build_project_config,
    schedule_invalidate_project_config,
)
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.task_runner import BurstTaskRunner
from sentry.testutils.hybrid_cloud import simulated_transaction_watermarks
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.thread_leaks.pytest import thread_leak_allowlist
from sentry.utils.cache import cache


def _cache_keys_for_project(project: Project) -> Iterator[str]:
    for key in ProjectKey.objects.filter(project_id=project.id):
        assert key.public_key is not None
        yield key.public_key


@pytest.fixture(autouse=True)
def disable_auto_on_commit() -> Iterator[None]:
    simulated_transaction_watermarks.state["default"] = -1
    with in_test_hide_transaction_boundary():
        yield


@pytest.fixture
def emulate_transactions(
    django_capture_on_commit_callbacks: Callable[..., AbstractContextManager[list[object]]],
) -> Callable[..., AbstractContextManager[None]]:
    # This contraption helps in testing the usage of `transaction.on_commit` in
    # schedule_build_project_config. Normally tests involving transactions would
    # require us to use the transactional testcase (or
    # `pytest.mark.django_db(transaction=True)`), but that incurs a 2x slowdown
    # in test speed and we're trying to keep our testcases fast.
    @contextlib.contextmanager
    def inner(assert_num_callbacks: int = 1) -> Iterator[None]:
        with BurstTaskRunner() as burst:
            with django_capture_on_commit_callbacks(execute=True) as callbacks:
                yield

                # Assert there are no relay-related jobs in the queue yet, as we should have
                # some on_commit callbacks instead. If we don't, then the model
                # hook has scheduled the build_project_config task prematurely.
                #
                # Remove any other jobs from the queue that may have been triggered via model hooks
                assert not any("relay" in task.name for task, _, _ in burst.queue)
                burst.queue.clear()

            # for some reason, the callbacks array is only populated by
            # pytest-django's implementation after the context manager has
            # exited, not while they are being registered
            assert len(callbacks) == assert_num_callbacks

            # Callbacks have been executed, job(s) should've been scheduled now, so
            # let's execute them.
            #
            # Note: We can't directly assert that the data race has not occured, as
            # there are no real DB transactions available in this testcase. The
            # entire test runs in one transaction because that's how pytest-django
            # sets up things unless one uses
            # pytest.mark.django_db(transaction=True).
            burst(max_jobs=20)

    return inner


@pytest.fixture
def redis_cache() -> Iterator[RedisProjectConfigCache]:
    cache = RedisProjectConfigCache()
    with (
        mock.patch(
            "django.conf.settings.SENTRY_RELAY_PROJECTCONFIG_CACHE",
            "sentry.relay.projectconfig_cache.redis.RedisProjectConfigCache",
        ),
        mock.patch("sentry.relay.projectconfig_cache.set_many", cache.set_many),
        mock.patch("sentry.relay.projectconfig_cache.get", cache.get),
    ):
        yield cache


@pytest.fixture
def debounce_cache() -> Iterator[RedisProjectConfigDebounceCache]:
    cache = RedisProjectConfigDebounceCache()
    with (
        mock.patch(
            "django.conf.settings.SENTRY_RELAY_PROJECTCONFIG_DEBOUNCE_CACHE",
            "sentry.relay.projectconfig_debounce_cache.redis.RedisProjectConfigDebounceCache",
        ),
        mock.patch(
            "sentry.relay.projectconfig_debounce_cache.backend.mark_task_done", cache.mark_task_done
        ),
        mock.patch("sentry.relay.projectconfig_debounce_cache.backend.debounce", cache.debounce),
        mock.patch(
            "sentry.relay.projectconfig_debounce_cache.backend.is_debounced", cache.is_debounced
        ),
    ):
        yield cache


@pytest.fixture
def invalidation_debounce_cache() -> Iterator[RedisProjectConfigDebounceCache]:
    debounce_cache = RedisProjectConfigDebounceCache()
    with (
        mock.patch(
            "sentry.relay.projectconfig_debounce_cache.invalidation.mark_task_done",
            debounce_cache.mark_task_done,
        ),
        mock.patch(
            "sentry.relay.projectconfig_debounce_cache.invalidation.debounce",
            debounce_cache.debounce,
        ),
        mock.patch(
            "sentry.relay.projectconfig_debounce_cache.invalidation.is_debounced",
            debounce_cache.is_debounced,
        ),
    ):
        yield debounce_cache


@django_db_all
def test_debounce(
    default_projectkey: ProjectKey,
    default_organization: Organization,
    debounce_cache: RedisProjectConfigDebounceCache,
    django_cache: object,
) -> None:
    tasks: list[dict[str, object]] = []

    def signal_send(self: object, task: object, args: object, kwargs: dict[str, object]) -> None:
        assert not args
        tasks.append(kwargs)

    with mock.patch("taskbroker_client.task.Task._signal_send", signal_send):
        schedule_build_project_config(public_key=cast(str, default_projectkey.public_key))
        schedule_build_project_config(public_key=cast(str, default_projectkey.public_key))

    assert len(tasks) == 1
    assert tasks[0]["public_key"] == default_projectkey.public_key


@django_db_all
def test_generate(
    default_project: Project,
    default_organization: Organization,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    assert not redis_cache.get(cast(str, default_projectkey.public_key))

    build_project_config(cast(str, default_projectkey.public_key))

    cfg = redis_cache.get(cast(str, default_projectkey.public_key))

    assert cfg["organizationId"] == default_organization.id
    assert cfg["projectId"] == default_project.id
    assert cfg["publicKeys"] == [
        {
            "isEnabled": True,
            "publicKey": default_projectkey.public_key,
            "numericId": default_projectkey.id,
        }
    ]


@django_db_all
def test_project_update_option(
    default_projectkey: ProjectKey,
    default_project: Project,
    emulate_transactions: Callable[..., AbstractContextManager[None]],
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    # Put something in the cache, otherwise triggers/the invalidation task won't compute
    # anything.
    redis_cache.set_many({cast(str, default_projectkey.public_key): {"dummy": "dummy"}})

    # The post_save callback evicts the options and schedules one Relay invalidation.
    with emulate_transactions(assert_num_callbacks=2):
        default_project.update_option(
            "sentry:relay_pii_config", '{"applications": {"$string": ["@creditcard:mask"]}}'
        )

    assert redis_cache.get(cast(str, default_projectkey.public_key))["config"]["piiConfig"] == {
        "applications": {"$string": ["@creditcard:mask"]}
    }

    # The post_save callback evicts the organization options and schedules one Relay invalidation.
    with emulate_transactions(assert_num_callbacks=2):
        default_project.organization.update_option(
            "sentry:relay_pii_config", '{"applications": {"$string": ["@creditcard:mask"]}}'
        )

    # They should be recalculated.  Note that oddly enough we actually get the same rule
    # twice.  once for the org and once for the project
    for cache_key in _cache_keys_for_project(default_project):
        cache = redis_cache.get(cache_key)
        assert cache["config"]["piiConfig"]["applications"] == {
            "$string": ["@creditcard:mask", "@creditcard:mask"]
        }


@django_db_all
def test_project_delete_option(
    default_projectkey: ProjectKey,
    default_project: Project,
    emulate_transactions: Callable[..., AbstractContextManager[None]],
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    # Put something in the cache, otherwise triggers/the invalidation task won't compute
    # anything.
    redis_cache.set_many({cast(str, default_projectkey.public_key): {"dummy": "dummy"}})

    # Evict the option cache, then schedule Relay invalidation.
    with emulate_transactions(assert_num_callbacks=2):
        default_project.delete_option("sentry:relay_pii_config")

    assert redis_cache.get(cast(str, default_projectkey.public_key))["config"]["piiConfig"] == {}


@django_db_all(transaction=True)
def test_project_option_cache_miss_does_not_invalidate_relay(
    default_project: Project,
    django_cache: object,
) -> None:
    ProjectOption.objects.clear_local_cache()
    with (
        mock.patch("sentry.utils.cache.cache.get", return_value=None),
        mock.patch("sentry.tasks.relay.schedule_invalidate_project_config") as invalidate,
    ):
        default_project.get_option("sentry:relay_pii_config")

    invalidate.assert_not_called()


@django_db_all(transaction=True)
def test_compute_projectkey_config_sees_options_saved_by_another_process(
    default_project: Project,
    default_projectkey: ProjectKey,
    django_cache: object,
) -> None:
    organization = default_project.organization
    OrganizationOption.objects.set_value(organization, "sentry:sensitive_fields", ["org_old"])
    ProjectOption.objects.set_value(default_project, "sentry:sensitive_fields", ["project_old"])

    # A long-running task worker computes a config and keeps the options it read
    # in its process-local cache. Nothing ends a request in a worker, so
    # `request_finished` never clears that cache.
    config = compute_projectkey_config(default_projectkey)
    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == [
        "org_old",
        "project_old",
    ]
    org_key = OrganizationOption.objects._make_key(organization.id)
    project_key = ProjectOption.objects._make_key(default_project.id)
    stale_org = OrganizationOption.objects._option_cache[org_key]
    stale_project = ProjectOption.objects._option_cache[project_key]

    # A web request saves new values and evicts the shared project options.
    # The worker still holds the values it read during the previous build.
    OrganizationOption.objects.set_value(organization, "sentry:sensitive_fields", ["org_new"])
    ProjectOption.objects.set_value(default_project, "sentry:sensitive_fields", ["project_new"])
    assert organization.get_option("sentry:sensitive_fields") == ["org_new"]
    OrganizationOption.objects._option_cache[org_key] = stale_org
    ProjectOption.objects._option_cache[project_key] = stale_project

    config = compute_projectkey_config(default_projectkey)

    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == [
        "org_new",
        "project_new",
    ]


@django_db_all
def test_invalidation_project_deleted(
    default_project: Project,
    emulate_transactions: Callable[..., AbstractContextManager[None]],
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    # Ensure we have a ProjectKey
    project_key = next(_cache_keys_for_project(default_project))
    assert project_key

    # Ensure we have a config in the cache.
    build_project_config(public_key=project_key)
    assert redis_cache.get(project_key)["disabled"] is False

    project_id = default_project.id

    # Delete the project normally, this will delete it from the cache.
    # Callbacks: OutboxBase.save, 2x detector cache invalidation (cascade delete),
    # project option cache eviction, 2x schedule_invalidate_project_config, process_resource_change
    with emulate_transactions(assert_num_callbacks=7):
        default_project.delete()
    assert redis_cache.get(project_key)["disabled"]

    # Duplicate invoke the invalidation task, this needs to be fine with the missing project.
    invalidate_project_config(project_id=project_id, trigger="testing-double-delete")
    assert redis_cache.get(project_key)["disabled"]


@django_db_all
def test_projectkeys(
    default_project: Project,
    emulate_transactions: Callable[..., AbstractContextManager[None]],
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    # When a projectkey is deleted the invalidation task should be triggered and the project
    # should be cached as disabled.

    # XXX: there should only be one hook triggered, regardless of debouncing
    # Callbacks: schedule_invalidate_project_config (delete),
    # schedule_invalidate_project_config (save)
    with emulate_transactions(assert_num_callbacks=2):
        deleted_pks = list(ProjectKey.objects.filter(project=default_project))
        for key in deleted_pks:
            key.delete()

        pk = ProjectKey(project=default_project)
        pk.save()

    for key in deleted_pks:
        assert redis_cache.get(cast(str, key.public_key))["disabled"]

    (pk_json,) = redis_cache.get(cast(str, pk.public_key))["publicKeys"]
    assert pk_json["publicKey"] == pk.public_key

    with emulate_transactions(assert_num_callbacks=1):
        pk.status = ProjectKeyStatus.INACTIVE
        pk.save()

    assert redis_cache.get(cast(str, pk.public_key))["disabled"]

    with emulate_transactions():
        pk.delete()

    assert redis_cache.get(cast(str, pk.public_key))["disabled"]

    for key in ProjectKey.objects.filter(project_id=default_project.id):
        assert not redis_cache.get(cast(str, key.public_key))


@django_db_all(transaction=True)
@pytest.mark.parametrize("scope", ["organization", "project"])
@pytest.mark.parametrize("failure", [TimeoutError, False], ids=["timeout", "silent"])
def test_failed_option_eviction_recovers_stale_config(
    scope: str,
    failure: type[TimeoutError] | bool,
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    invalidation_debounce_cache: RedisProjectConfigDebounceCache,
    django_cache: object,
) -> None:
    owners: dict[str, Organization | Project] = {
        "organization": default_project.organization,
        "project": default_project,
    }
    owner = owners[scope]
    public_key = cast(str, default_projectkey.public_key)
    option = "sentry:sensitive_fields"
    with BurstTaskRunner() as run:
        owner.update_option(option, ["old"])
        run()
    build_project_config(public_key)
    config = redis_cache.get(public_key)
    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["old"]

    # Let the normal invalidation finish while the old options are still cached.
    with (
        BurstTaskRunner() as run,
        mock.patch.object(recover_option_cache, "apply_async") as recover,
    ):
        with (
            mock.patch.object(OptionManager, "evict_shared_cache", side_effect=[failure]),
            transaction.atomic(using=router.db_for_write(owner.option_manager.model)),
        ):
            owner.update_option(option, ["old", "new"])
            recover.assert_not_called()
        run()
        config = redis_cache.get(public_key)
        assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["old"]
        recover.assert_called_once()
        recovery = recover.call_args.kwargs["kwargs"]

    with BurstTaskRunner() as run:
        recover_option_cache(**recovery)
        run(max_jobs=1)
    owner.option_manager.clear_local_cache()
    assert cache.get(owner.option_manager._make_key(owner.id))[option] == ["old", "new"]
    assert owner.get_option(option) == ["old", "new"]
    config = redis_cache.get(public_key)
    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["old", "new"]


@django_db_all(transaction=True)
def test_organization_recovery_loads_options_once_for_multiple_keys(
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    django_cache: object,
) -> None:
    organization = default_project.organization
    other_key = ProjectKey.objects.create(project=default_project)
    keys = [cast(str, key.public_key) for key in (default_projectkey, other_key)]
    option = "sentry:sensitive_fields"
    organization.update_option(option, ["committed"])
    manager = OrganizationOption.objects
    cache.set(manager._make_key(organization.id), {option: ["stale"]})
    redis_cache.set_many({key: {"dummy": "dummy"} for key in keys})

    with (
        BurstTaskRunner() as run,
        mock.patch.object(
            manager, "_get_values_from_database", wraps=manager._get_values_from_database
        ) as load_options,
    ):
        recover_option_cache(organization_id=organization.id)
        run()
    load_options.assert_called_once()
    for key in keys:
        config = redis_cache.get(key)
        assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["committed"]


@django_db_all(transaction=True)
def test_pending_organization_invalidation_does_not_suppress_project_recovery(
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    invalidation_debounce_cache: RedisProjectConfigDebounceCache,
    django_cache: object,
) -> None:
    public_key = cast(str, default_projectkey.public_key)
    option = "sentry:sensitive_fields"
    build_project_config(public_key)
    with BurstTaskRunner() as run:
        schedule_invalidate_project_config(
            organization_id=default_project.organization_id, trigger="test"
        )
        with mock.patch.object(OptionManager, "evict_shared_cache", return_value=False):
            default_project.update_option(option, ["new"])
        assert [task.name for task, _, _ in run.queue] == [
            invalidate_project_config.name,
            recover_option_cache.name,
        ]

        # The project recovery can run before the queued organization rebuild.
        # That rebuild will see the eviction and cover the project's keys.
        run.queue.reverse()
        run(max_jobs=2)

    config = redis_cache.get(public_key)
    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["new"]


@django_db_all(transaction=True)
def test_non_invalidating_project_option_only_repairs_the_cache(
    default_project: Project, django_cache: object
) -> None:
    option = "sentry:_last_auto_resolve"
    default_project.update_option(option, "old")
    assert default_project.get_option(option) == "old"

    with BurstTaskRunner() as run:
        with (
            mock.patch.object(cache, "delete", side_effect=TimeoutError),
            pytest.raises(TimeoutError),
        ):
            default_project.update_option(option, "new")
        assert [task.name for task, _, _ in run.queue] == [recover_option_cache.name]
        run(max_jobs=1)
    assert default_project.get_option(option) == "new"


@django_db_all(transaction=True)
def test_recovery_retries_unconfirmed_eviction(
    default_project: Project, django_cache: object
) -> None:
    with (
        override_settings(
            CACHES={
                "default": {
                    "BACKEND": "sentry.cache.backends.reconnectingmemcache.ReconnectingMemcache",
                    "LOCATION": "localhost:11211",
                }
            }
        ),
        mock.patch.object(ReconnectingMemcache, "delete_confirmed", return_value=False) as evict,
        mock.patch.object(invalidate_project_config, "apply_async") as invalidate,
        pytest.raises(RuntimeError, match="Could not evict cached options"),
    ):
        recover_option_cache(project_id=default_project.id)
    evict.assert_called_once_with(ProjectOption.objects._make_key(default_project.id))
    invalidate.assert_not_called()


@django_db_all(transaction=True)
def test_missing_option_cache_entry_needs_no_recovery(
    default_project: Project, django_cache: object
) -> None:
    key = ProjectOption.objects._make_key(default_project.id)
    cache.delete(key)
    with mock.patch.object(recover_option_cache, "apply_async") as recover:
        default_project.update_option("sentry:sensitive_fields", ["new"])
    recover.assert_not_called()
    assert not cache.has_key(key)
    assert default_project.get_option("sentry:sensitive_fields") == ["new"]


@django_db_all(transaction=True)
def test_organization_option_commit_and_rollback(
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    task_runner: Callable[[], AbstractContextManager[None]],
    django_cache: object,
) -> None:
    organization = default_project.organization
    public_key = cast(str, default_projectkey.public_key)
    redis_cache.set_many({public_key: {"dummy": "dummy"}})
    using = router.db_for_write(OrganizationOption)

    with task_runner(), transaction.atomic(using=using):
        organization.update_option("sentry:sensitive_fields", ["committed"])
        assert redis_cache.get(public_key) == {"dummy": "dummy"}

    config = redis_cache.get(public_key)
    assert config["config"]["datascrubbingSettings"]["sensitiveFields"] == ["committed"]

    with task_runner(), transaction.atomic(using=using):
        organization.update_option("sentry:sensitive_fields", ["discarded"])
        transaction.set_rollback(True, using=using)

    assert redis_cache.get(public_key) == config
    OrganizationOption.objects.clear_local_cache()
    assert organization.get_option("sentry:sensitive_fields") == ["committed"]


@django_db_all(transaction=True)
def test_db_transaction(
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    task_runner: Callable[[], AbstractContextManager[None]],
    django_cache: object,
) -> None:
    # Put something in the cache, otherwise triggers/the invalidation task won't compute
    # anything.
    redis_cache.set_many({cast(str, default_projectkey.public_key): {"dummy": "dummy"}})

    with task_runner(), transaction.atomic(router.db_for_write(ProjectOption)):
        default_project.update_option(
            "sentry:relay_pii_config", '{"applications": {"$string": ["@creditcard:mask"]}}'
        )

        # Assert that cache entry hasn't been created yet, only after the
        # transaction has committed.
        assert redis_cache.get(cast(str, default_projectkey.public_key)) == {"dummy": "dummy"}

    assert redis_cache.get(cast(str, default_projectkey.public_key))["config"]["piiConfig"] == {
        "applications": {"$string": ["@creditcard:mask"]}
    }

    try:
        with task_runner(), transaction.atomic(router.db_for_write(ProjectOption)):
            default_project.update_option(
                "sentry:relay_pii_config", '{"applications": {"$string": ["@password:mask"]}}'
            )

            raise Exception("rollback!")

    except Exception:
        pass

    # Assert that database rollback is honored
    assert redis_cache.get(cast(str, default_projectkey.public_key))["config"]["piiConfig"] == {
        "applications": {"$string": ["@creditcard:mask"]}
    }
    ProjectOption.objects.clear_local_cache()
    assert default_project.get_option("sentry:relay_pii_config") == (
        '{"applications": {"$string": ["@creditcard:mask"]}}'
    )


@django_db_all(transaction=True)
class TestInvalidationTask:
    def test_debounce(
        self,
        default_project: Project,
        default_organization: Organization,
        invalidation_debounce_cache: RedisProjectConfigDebounceCache,
        django_cache: object,
    ) -> None:
        tasks = []

        def apply_async(
            args: object = None, kwargs: object = None, countdown: object = None
        ) -> None:
            assert not args
            tasks.append(kwargs)

        with mock.patch("sentry.tasks.relay.invalidate_project_config.apply_async", apply_async):
            invalidation_debounce_cache.mark_task_done(
                public_key=None, project_id=default_project.id, organization_id=None
            )
            schedule_invalidate_project_config(project_id=default_project.id, trigger="test")
            schedule_invalidate_project_config(project_id=default_project.id, trigger="test")

            invalidation_debounce_cache.mark_task_done(
                public_key=None, project_id=None, organization_id=default_organization.id
            )
            schedule_invalidate_project_config(
                organization_id=default_organization.id, trigger="test", trigger_details="more test"
            )
            schedule_invalidate_project_config(
                organization_id=default_organization.id, trigger="test", trigger_details="more test"
            )

        assert tasks == [
            {
                "project_id": default_project.id,
                "organization_id": None,
                "public_key": None,
                "trigger": "test",
                "trigger_details": None,
            },
            {
                "project_id": None,
                "organization_id": default_organization.id,
                "public_key": None,
                "trigger": "test",
                "trigger_details": "more test",
            },
        ]

    def test_invalidate(
        self,
        default_project: Project,
        default_organization: Organization,
        default_projectkey: ProjectKey,
        task_runner: Callable[[], AbstractContextManager[None]],
        redis_cache: RedisProjectConfigCache,
        django_cache: object,
    ) -> None:
        cfg = {"dummy-key": "val"}
        redis_cache.set_many({cast(str, default_projectkey.public_key): cfg})
        assert redis_cache.get(cast(str, default_projectkey.public_key)) == cfg

        with task_runner():
            schedule_invalidate_project_config(project_id=default_project.id, trigger="test")

        for cache_key in _cache_keys_for_project(default_project):
            cfg_from_cache = redis_cache.get(cache_key)
            assert "dummy-key" not in cfg_from_cache
            assert cfg_from_cache["disabled"] is False
            assert cfg_from_cache["projectId"] == default_project.id

    def test_invalidate_org(
        self,
        default_project: Project,
        default_organization: Organization,
        default_projectkey: ProjectKey,
        redis_cache: RedisProjectConfigCache,
        task_runner: Callable[[], AbstractContextManager[None]],
        django_cache: object,
    ) -> None:
        # Currently for org-wide we delete the config instead of computing it.
        cfg = {"dummy-key": "val"}
        redis_cache.set_many({cast(str, default_projectkey.public_key): cfg})
        assert redis_cache.get(cast(str, default_projectkey.public_key)) == cfg

        with task_runner():
            schedule_invalidate_project_config(
                organization_id=default_organization.id, trigger="test"
            )

        for cache_key in _cache_keys_for_project(default_project):
            new_cfg = redis_cache.get(cache_key)
            assert new_cfg is not None
            assert new_cfg != cfg

    def test_invalidate_org_writes_each_config_as_computed(
        self,
        default_organization: Organization,
        default_project: Project,
        default_projectkey: ProjectKey,
        factories: Factories,
        redis_cache: RedisProjectConfigCache,
        task_runner: Callable[[], AbstractContextManager[None]],
        django_cache: object,
    ) -> None:
        other_project = factories.create_project(organization=default_organization)
        other_projectkey = ProjectKey.objects.get(project=other_project)
        seed = {"dummy-key": "val"}
        public_keys = [
            cast(str, default_projectkey.public_key),
            cast(str, other_projectkey.public_key),
        ]
        redis_cache.set_many({public_key: seed for public_key in public_keys})

        fresh_before_each_compute: list[int] = []

        def record_then_compute(key: ProjectKey) -> dict[str, Any]:
            fresh_before_each_compute.append(
                sum(redis_cache.get(public_key) != seed for public_key in public_keys)
            )
            return compute_projectkey_config(key)

        with (
            mock.patch("sentry.tasks.relay.compute_projectkey_config", record_then_compute),
            task_runner(),
        ):
            schedule_invalidate_project_config(
                organization_id=default_organization.id, trigger="test"
            )

        assert fresh_before_each_compute == [0, 1]

    @mock.patch(
        "sentry.tasks.relay._schedule_invalidate_project_config",
        wraps=_schedule_invalidate_project_config,
    )
    @mock.patch("django.db.transaction.on_commit", wraps=transaction.on_commit)
    def test_project_config_invalidations_after_commit(
        self,
        oncommit: mock.MagicMock,
        schedule_inner: mock.MagicMock,
        default_project: Project,
    ) -> None:
        schedule_invalidate_project_config(
            trigger="test", project_id=default_project.id, countdown=2
        )

        assert oncommit.call_count == 1
        assert schedule_inner.call_count == 1
        assert schedule_inner.call_args == mock.call(
            trigger="test",
            trigger_details=None,
            organization_id=None,
            project_id=default_project.id,
            public_key=None,
            countdown=2,
        )

    @mock.patch("sentry.tasks.relay._schedule_invalidate_project_config")
    def test_project_config_invalidations_delayed(
        self,
        schedule_inner: mock.MagicMock,
        default_project: Project,
    ) -> None:
        with transaction.atomic(router.db_for_write(ProjectOption)):
            schedule_invalidate_project_config(
                trigger="inside-transaction", project_id=default_project.id, countdown=2
            )
            assert schedule_inner.call_count == 0

        assert schedule_inner.call_count == 1
        schedule_invalidate_project_config(
            trigger="outside-transaction", project_id=default_project.id, countdown=2
        )
        assert schedule_inner.call_count == 2


@django_db_all(transaction=True)
@thread_leak_allowlist(reason="relay integration tests", issue=97040)
def test_invalidate_hierarchy(
    default_project: Project,
    default_projectkey: ProjectKey,
    redis_cache: RedisProjectConfigCache,
    debounce_cache: RedisProjectConfigDebounceCache,
    invalidation_debounce_cache: RedisProjectConfigDebounceCache,
    django_cache: object,
) -> None:
    # Put something in the cache, otherwise the invalidation task won't compute anything.
    redis_cache.set_many({cast(str, default_projectkey.public_key): {"dummy": "dummy"}})

    orig_apply_async = invalidate_project_config.apply_async
    calls = []

    def proxy(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))
        orig_apply_async(*args, **kwargs)

    with (
        mock.patch.object(invalidate_project_config, "apply_async", proxy),
        BurstTaskRunner() as run,
    ):
        schedule_invalidate_project_config(
            organization_id=default_project.organization.id, trigger="test"
        )
        schedule_invalidate_project_config(project_id=default_project.id, trigger="test")
        run(max_jobs=10)

    assert len(calls) == 1
    cache = redis_cache.get(cast(str, default_projectkey.public_key))
    assert cache["disabled"] is False


@django_db_all(transaction=True)
def test_schedule_invalidate_project_config_without_autocommit(default_project: Project) -> None:
    """
    Regression test: schedule_invalidate_project_config must not raise
    TransactionManagementError when called without autocommit and outside an
    atomic block, as happens in the taskworker.

    See: https://sentry.sentry.io/issues/7223923952/
    """
    conn = connections["default"]
    conn.ensure_connection()
    try:
        conn.set_autocommit(False)
        with mock.patch("sentry.tasks.relay._schedule_invalidate_project_config") as mock_schedule:
            schedule_invalidate_project_config(
                project_id=default_project.id,
                trigger="test",
            )
            # The callback should have been called directly (not via on_commit)
            assert mock_schedule.call_count == 1
            mock_schedule.assert_called_once_with(
                trigger="test",
                trigger_details=None,
                organization_id=None,
                project_id=default_project.id,
                public_key=None,
                countdown=5,
            )
    finally:
        conn.rollback()
        conn.set_autocommit(True)
