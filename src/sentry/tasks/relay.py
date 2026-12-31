from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, TypedDict

import sentry_sdk
from django.db import connections, router, transaction
from sentry_sdk import traces
from taskbroker_client.retry import Retry

from sentry.constants import DataCategory
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.relay import projectconfig_cache, projectconfig_debounce_cache
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import relay_invalidation_tasks, relay_tasks
from sentry.utils import metrics
from sentry.utils.exceptions import quiet_redis_noise
from sentry.utils.sdk import set_current_event_project

if TYPE_CHECKING:
    from sentry.models.projectkey import ProjectKey

logger = logging.getLogger(__name__)


class _DebounceKeys(TypedDict):
    public_key: str | None
    project_id: int | None
    organization_id: int | None


# Project options that don't trigger a project config invalidation.
NON_INVALIDATING_PROJECT_OPTIONS = [
    "sentry:_last_auto_resolve",
    # This option is updated very often, but only keeps track of transaction clusterer internal metadata.
    "sentry:transaction_name_cluster_meta",
    # This project option is used in getsentry:
    # https://github.com/getsentry/getsentry/blob/cb3a1a43999e920e4023f8ee7236e121960caea0/getsentry/consumers/outcomes_consumer.py#L399
    *[f"quotas:{category.value}-spike-protection-currently-active" for category in DataCategory],
]


# The time_limit here should match the `debounce_ttl` of the projectconfig_debounce_cache
# service.
@instrumented_task(
    name="sentry.tasks.relay.build_project_config",
    namespace=relay_tasks,
    expires=30,
    processing_deadline_duration=30,
)
def build_project_config(public_key: str, **kwargs: object) -> None:
    """Build a project config and put it in the Redis cache.

    This task is used to compute missing project configs, it is aggressively
    deduplicated to avoid running duplicate computations and thus should only
    be invoked using :func:`schedule_build_project_config`. Because of this
    deduplication it is not suitable for re-computing a project config when
    an option changed, use :func:`schedule_invalidate_project_config` for this.

    Do not invoke this task directly, instead use :func:`schedule_build_project_config`.
    """
    sentry_sdk.set_tag("public_key", public_key)
    sentry_sdk.set_attribute("public_key", public_key)

    try:
        from sentry.models.projectkey import ProjectKey

        try:
            key = ProjectKey.objects.get(public_key=public_key)
        except ProjectKey.DoesNotExist:
            # In this particular case, where a project key got deleted and
            # triggered an update, we know that key doesn't exist and we want to
            # avoid creating more tasks for it.
            projectconfig_cache.backend.set_many({public_key: {"disabled": True}})
        else:
            config = compute_projectkey_config(key)
            projectconfig_cache.backend.set_many({public_key: config})

    finally:
        # Delete the key in this `finally` block to make sure the debouncing key
        # is always deleted. Deleting the key at the end of the task also makes
        # debouncing more effective.
        projectconfig_debounce_cache.backend.mark_task_done(
            organization_id=None, project_id=None, public_key=public_key
        )


def schedule_build_project_config(public_key: str) -> None:
    """Schedule the `build_project_config` with debouncing applied.

    See documentation of `build_project_config` for documentation of parameters.
    """
    tmp_scheduled = time.time()
    if projectconfig_debounce_cache.backend.is_debounced(
        public_key=public_key, project_id=None, organization_id=None
    ):
        metrics.incr(
            "relay.projectconfig_cache.skipped",
            tags={"reason": "debounce", "task": "build"},
        )
        # If this task is already in the queue, do not schedule another task.
        return

    metrics.incr(
        "relay.projectconfig_cache.scheduled",
        tags={"task": "build"},
    )
    build_project_config.delay(public_key=public_key, tmp_scheduled=tmp_scheduled)

    # Checking if the project is debounced and debouncing it are two separate
    # actions that aren't atomic. If the process marks a project as debounced
    # and dies before scheduling it, the cache will be stale for the whole TTL.
    # To avoid that, make sure we first schedule the task, and only then mark
    # the project as debounced.
    projectconfig_debounce_cache.backend.debounce(
        public_key=public_key, project_id=None, organization_id=None
    )


def validate_args(
    organization_id: int | None = None,
    project_id: int | None = None,
    public_key: str | None = None,
) -> None:
    """Validates arguments for the tasks and sets sentry scope.

    The tasks should be invoked for only one of these arguments, however because tasks
    only support JSON encodable types we want to use primitive types for the arguments.
    This is the common validation to make sure only one is provided.
    """
    if [bool(organization_id), bool(project_id), bool(public_key)].count(True) != 1:
        raise TypeError("Must provide exactly one of organzation_id, project_id or public_key")


def compute_configs(
    organization_id: int | None = None,
    project_id: int | None = None,
    public_key: str | None = None,
) -> Iterator[tuple[str, Mapping[str, object]]]:
    """Computes all configs for the org, project or single public key.

    You must only provide one single argument, not all.

    :returns: An iterator of ``(public_key, config)`` pairs.  Each pair is yielded as soon
       as its config is computed, so the caller can write it to the cache without waiting
       for the rest.  Keys which should be retained in the cache unchanged are not yielded.
    """
    from sentry.models.project import Project
    from sentry.models.projectkey import ProjectKey

    validate_args(organization_id, project_id, public_key)

    if organization_id:
        # We want to re-compute all projects in an organization, instead of simply
        # removing the configs and rely on relay requests to lazily re-compute them.  This
        # is done because we do want want to delete project configs in `invalidate_project_config`
        # which might cause the key to disappear and trigger the task again.  Without this behavior
        # it could be possible that refrequent invalidations cause the task to take excessive time
        # to complete.
        for organization in Organization.objects.filter(id=organization_id):
            projects = list(Project.objects.filter(organization_id=organization_id))
            keys_by_project_id: dict[int, list[ProjectKey]] = defaultdict(list)
            for key in ProjectKey.objects.filter(project__organization_id=organization_id):
                keys_by_project_id[key.project_id].append(key)
            for project in projects:
                project.set_cached_field_value("organization", organization)
                for key in keys_by_project_id.get(project.id, []):
                    key.set_cached_field_value("project", project)
                    assert key.public_key is not None
                    # If we find the config in the cache it means it was active.  As such we want to
                    # recalculate it.  If the config was not there at all, we leave it and avoid the
                    # cost of re-computation.
                    if projectconfig_cache.backend.get(key.public_key) is not None:
                        yield key.public_key, compute_projectkey_config(key)
                        action = "recompute"
                    else:
                        action = "not-cached"
                    metrics.incr(
                        "relay.projectconfig_cache.invalidation.recompute",
                        tags={"action": action, "scope": "organization"},
                    )
    elif project_id:
        for project in Project.objects.filter(id=project_id):
            for key in ProjectKey.objects.filter(project_id=project_id):
                key.set_cached_field_value("project", project)
                assert key.public_key is not None
                # If we find the config in the cache it means it was active.  As such we want to
                # recalculate it.  If the config was not there at all, we leave it and avoid the
                # cost of re-computation.
                if projectconfig_cache.backend.get(key.public_key) is not None:
                    yield key.public_key, compute_projectkey_config(key)
                    action = "recompute"
                else:
                    action = "not-cached"
                    metrics.incr(
                        "relay.projectconfig_cache.invalidation.recompute",
                        tags={"action": action, "scope": "project"},
                    )
    elif public_key:
        try:
            key = ProjectKey.objects.get(public_key=public_key)
        except ProjectKey.DoesNotExist:
            # The invalidation task was triggered for a deletion and the
            # ProjectKey should be deleted from the cache.
            #
            # This used to delete the cache entry instead of disabling it. The
            # reason for that was to work around a bug in our model signal
            # handlers that sent off the invalidation tasks before the DB
            # transaction was committed, causing us to write stale caches. That
            # bug was fixed in https://github.com/getsentry/sentry/pull/35671
            yield public_key, {"disabled": True}
        else:
            yield public_key, compute_projectkey_config(key)

    else:
        raise TypeError("One of the arguments must not be None")


def compute_projectkey_config(key: ProjectKey) -> dict[str, Any]:
    """Computes a single config for the given :class:`ProjectKey`.

    :returns: A dict with the project config.
    """
    from sentry.models.projectkey import ProjectKeyStatus
    from sentry.relay.config import get_project_config

    if key.status != ProjectKeyStatus.ACTIVE:
        return {"disabled": True}
    else:
        # Refresh the local option caches from the shared cache: a long-running worker
        # would otherwise build the config from options it read before they changed.
        OrganizationOption.objects.reload_task_local_cache(key.project.organization_id)
        ProjectOption.objects.reload_task_local_cache(key.project_id)

        return dict(get_project_config(key.project, project_keys=[key]).to_dict())


@instrumented_task(
    name="sentry.tasks.relay.invalidate_project_config",
    namespace=relay_invalidation_tasks,
    alias_namespace=relay_tasks,
    processing_deadline_duration=25 * 60 + 5,
    silo_mode=SiloMode.CELL,
)
def invalidate_project_config(
    organization_id: int | None = None,
    project_id: int | None = None,
    public_key: str | None = None,
    trigger: str = "invalidated",
    trigger_details: str | None = None,
    **kwargs: object,
) -> None:
    """Task which re-computes an invalidated project config.

    This task can be scheduled regardless of whether the :func:`build_project_config` task
    is scheduled as well.  It is designed to make sure a new project config is computed if
    scheduled on an invalidation trigger.  Use :func:`schedule_invalidation_task` to
    schedule this task as that will take care of the queueing semantics.

    Note that this can also be invoked for a config which does not yet exist.  E.g. this
    task will also trigger for newly created projects when they are saved to the database.
    There is also no guarantee the project was in the cache if the task is triggered if it
    already existed.

    The current implementation has some limitations:
    - The task does not synchronise with the :func:`build_project_config`.
    - The task does not synchronise with more recent invocations of itself.

    Both these mean that an outdated version of the project config could still end up in the
    cache.  These will be addressed in the future using config revisions tracked in Redis.
    """
    # Make sure we start by deleting the deduplication key so that new invalidation triggers
    # can schedule a new message while we already started computing the project config.
    projectconfig_debounce_cache.invalidation.mark_task_done(
        organization_id=organization_id, project_id=project_id, public_key=public_key
    )

    if project_id:
        set_current_event_project(project_id)
    if organization_id:
        # Cannot use bind_organization_context here because we do not have a
        # model and don't want to fetch one
        sentry_sdk.set_tag("organization_id", organization_id)
        sentry_sdk.set_attribute("organization_id", organization_id)
    if public_key:
        sentry_sdk.set_tag("public_key", public_key)
        sentry_sdk.set_attribute("public_key", public_key)
    sentry_sdk.set_tag("trigger", trigger)
    sentry_sdk.set_attribute("trigger", trigger)
    sentry_sdk.set_tag("trigger_details", trigger_details)
    if trigger_details is not None:
        sentry_sdk.set_attribute("trigger_details", trigger_details)
    sentry_sdk.set_context("kwargs", kwargs)
    sentry_sdk.set_attribute("kwargs", str(kwargs))

    for updated_public_key, config in compute_configs(
        organization_id=organization_id, project_id=project_id, public_key=public_key
    ):
        projectconfig_cache.backend.set_many({updated_public_key: config})


@instrumented_task(
    name="sentry.tasks.relay.recover_option_cache",
    namespace=relay_invalidation_tasks,
    retry=Retry(times=4, delay=30, on=(Exception,)),
    silo_mode=SiloMode.CELL,
)
def recover_option_cache(
    *,
    organization_id: int | None = None,
    project_id: int | None = None,
    invalidate_relay: bool = True,
) -> None:
    """Repair a failed eviction without replaying a possibly outdated option value."""
    validate_args(organization_id=organization_id, project_id=project_id)
    if organization_id is not None:
        evicted = OrganizationOption.objects.evict_shared_cache(
            organization_id, scope="organization"
        )
    else:
        assert project_id is not None
        evicted = ProjectOption.objects.evict_shared_cache(project_id, scope="project")
    if not evicted:
        raise RuntimeError("Could not evict cached options")

    if not invalidate_relay:
        return

    # A queued invalidation will see the eviction. A running one has already
    # cleared its debounce key, so we can schedule a fresh rebuild.
    schedule_invalidate_project_config(
        organization_id=organization_id,
        project_id=project_id,
        trigger="option.cache_eviction_recovered",
    )


@traces.trace
def schedule_invalidate_project_config(
    *,
    trigger: str,
    trigger_details: str | None = None,
    organization_id: int | None = None,
    project_id: int | None = None,
    public_key: str | None = None,
    countdown: int = 5,
    transaction_db: str | None = None,
    retry_option_eviction: bool = False,
) -> None:
    """Schedules the :func:`invalidate_project_config` task.

    Pass exactly one of ``organization_id``, ``project_id`` or ``public_key``. If none or
    more than one is passed, a :exc:`TypeError` is raised.

    If an invalidation task is already scheduled, this task will not schedule another one.

    If this function is called from within a database transaction, the caller must
    supply the database associated with the transaction via the ``transaction_db``
    parameter. This delays the project config until that ongoing transaction is
    committed to ensure the invalidation builds the most up-to-date project config.

    ``transaction_db`` should match the wrapping transaction's `using` parameter,
     which is already required to open a transaction:

    >>> from django.db import router, transaction
    >>> using_db = router.db_for_write(<ModelClass>)
    >>> with transaction.atomic(using=using_db):
    >>>     schedule_invalidate_project_config(
    >>>         transaction_db=using_db
    >>>     )

    If there is no active database transaction open for the provided ``transaction_db``,
    the project config task is executed immediately.

    :param trigger: The reason for the invalidation.  This is used to tag metrics.
    :param trigger_details: Additional information about what triggered the invalidation.
        This is used to tag metrics.
    :param organization_id: Invalidates all project keys for all projects in an organization.
    :param project_id: Invalidates all project keys for a project.
    :param public_key: Invalidate a single public key.
    :param countdown: The time to delay running this task in seconds.  Normally there is a
        slight delay to increase the likelihood of deduplicating invalidations but you can
        tweak this, like e.g. the :func:`invalidate_all` task does.
    :param transaction_db: The database currently being used by an active transaction.
        This directs the on_commit handler for the task to the correct transaction.
    :param retry_option_eviction: Retry a failed project or organization option eviction
        even when its Relay invalidation is already queued or unnecessary.
    """

    from sentry.models.project import Project

    skip_relay = (
        trigger
        in [
            "projectoption.post_delete",
            "projectoption.post_save",
            "projectoption.set_value",
            "projectoption.unset_value",
        ]
        and trigger_details in NON_INVALIDATING_PROJECT_OPTIONS
    )
    if skip_relay and not retry_option_eviction:
        return

    if transaction_db is None:
        transaction_db = router.db_for_write(Project)

    def _do_schedule() -> None:
        if retry_option_eviction:
            # A pending rebuild can still read stale options. Debounce Relay
            # invalidations, but always queue the eviction independently.
            try:
                recover_option_cache.apply_async(
                    countdown=countdown,
                    kwargs={
                        "organization_id": organization_id,
                        "project_id": project_id,
                        "invalidate_relay": not skip_relay,
                    },
                )
            except Exception:
                logger.exception(
                    "relay.option_cache_recovery_schedule_failed",
                    extra={"organization_id": organization_id, "project_id": project_id},
                )

        if skip_relay:
            return
        _schedule_invalidate_project_config(
            trigger=trigger,
            trigger_details=trigger_details,
            organization_id=organization_id,
            project_id=project_id,
            public_key=public_key,
            countdown=countdown,
        )

    with traces.start_span(
        name="relay.projectconfig_cache.invalidation.schedule_after_db_transaction",
        attributes={
            "sentry.op": "relay.projectconfig_cache.invalidation.schedule_after_db_transaction",
            "transaction_db": transaction_db,
        },
    ):
        connection = connections[transaction_db]
        # Outside an atomic block, on_commit() runs the callback immediately under
        # autocommit, but raises TransactionManagementError under manual transaction
        # management, which is how the taskworker runs. Schedule directly in that case.
        if not connection.in_atomic_block and not connection.get_autocommit():
            _do_schedule()
        else:
            transaction.on_commit(_do_schedule, using=transaction_db)


def _schedule_invalidate_project_config(
    *,
    trigger: str,
    trigger_details: str | None = None,
    organization_id: int | None = None,
    project_id: int | None = None,
    public_key: str | None = None,
    countdown: int = 5,
) -> None:
    """For param docs, see :func:`schedule_invalidate_project_config`."""
    from sentry.models.project import Project
    from sentry.models.projectkey import ProjectKey

    validate_args(organization_id, project_id, public_key)

    # The keys we need to check for to see if this is debounced, we want to check all
    # levels.
    check_debounce_keys: _DebounceKeys = {
        "public_key": public_key,
        "project_id": project_id,
        "organization_id": organization_id,
    }
    if public_key:
        try:
            proj_id, org_id = (
                ProjectKey.objects.select_related("project__organization")
                .values_list("project__id", "project__organization__id")
                .get(public_key=public_key)
            )
        except ProjectKey.DoesNotExist:
            pass
        else:
            check_debounce_keys["project_id"] = proj_id
            check_debounce_keys["organization_id"] = org_id
    elif project_id:
        try:
            (org_id,) = Project.objects.values_list("organization__id").get(id=project_id)
        except Project.DoesNotExist:
            pass
        else:
            check_debounce_keys["organization_id"] = org_id

    with quiet_redis_noise():
        if projectconfig_debounce_cache.invalidation.is_debounced(**check_debounce_keys):
            # If this task is already in the queue, do not schedule another task.
            metrics.incr(
                "relay.projectconfig_cache.skipped",
                tags={"reason": "debounce", "update_reason": trigger, "task": "invalidation"},
            )
            return

        metrics.incr(
            "relay.projectconfig_cache.scheduled",
            tags={
                "update_reason": trigger,
                "update_reason_details": trigger_details,
                "task": "invalidation",
            },
        )

        invalidate_project_config.apply_async(
            countdown=countdown,
            kwargs={
                "project_id": project_id,
                "organization_id": organization_id,
                "public_key": public_key,
                "trigger": trigger,
                "trigger_details": trigger_details,
            },
        )

        # Use the original arguments to this function to set the debounce key.
        projectconfig_debounce_cache.invalidation.debounce(
            organization_id=organization_id, project_id=project_id, public_key=public_key
        )
