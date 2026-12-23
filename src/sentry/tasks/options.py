import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from sentry import options
from sentry.options.manager import UnknownOption
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import options_control_tasks, options_tasks

ONE_HOUR = 60 * 60
logger = logging.getLogger("sentry")


@instrumented_task(
    name="sentry.tasks.options.sync_options_control",
    namespace=options_control_tasks,
    silo_mode=SiloMode.CONTROL,
)
def sync_options_control(cutoff: int = ONE_HOUR) -> None:
    _sync_options(cutoff)


@instrumented_task(
    name="sentry.tasks.options.sync_options",
    namespace=options_tasks,
)
def sync_options(cutoff: int = ONE_HOUR) -> None:
    _sync_options(cutoff)


def _sync_options(cutoff: int) -> None:
    """
    Ensures all options that have been updated (within the database) since
    ``cutoff`` have their correct values stored in the cache.

    This **does not** guarantee that the correct value is written into the cache
    though it will correct itself in the next update window.
    """
    if not settings.SENTRY_SELF_HOSTED:
        return

    cutoff_dt = timezone.now() - timedelta(seconds=cutoff)
    for option in options.default_store.model.objects.filter(
        last_updated__gte=cutoff_dt
    ).iterator():
        try:
            opt = options.default_manager.lookup_key(option.key)
        except UnknownOption as e:
            logger.exception(str(e))
        else:
            options.default_store.set_cache(opt, option.value)
