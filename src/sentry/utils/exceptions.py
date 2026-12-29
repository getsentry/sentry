import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import Any, Literal

import sentry_sdk
from redis.exceptions import TimeoutError as RedisTimeoutError
from rediscluster.exceptions import MovedError, RedisClusterException
from taskbroker_client.retry import RetryTaskError
from taskbroker_client.state import current_task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

logger = logging.getLogger(__name__)

# sentry_sdk doesn't export these.
_Event = Any
_ExcInfo = Any

SentryLevel = Literal["error", "warning", "info"]


@contextmanager
def set_sentry_exception_levels(
    exception_levels: dict[type[BaseException], SentryLevel],
) -> Generator[None]:
    """
    Context manager that sets up a Sentry error processor to set
    specific exception types to configured Sentry levels.

    Args:
        exception_levels: Map of exception type to their desired Sentry levels
        Note that type matching is done by equality, not isinstance.
    """

    def process_error(event: _Event, exc_info: _ExcInfo) -> _Event | None:
        exc = exc_info[1]
        exc_type = type(exc)

        # Check if this exception type should have its level overridden
        if exc_type in exception_levels:
            new_level = exception_levels[exc_type]
            event["level"] = new_level

        return event

    with sentry_sdk.new_scope() as scope:
        scope.add_error_processor(process_error)
        yield


@contextmanager
def exception_grouping_context(
    exception_mapping: Mapping[type[BaseException], str], *refinements: str
) -> Generator[None]:
    """
    Context manager that ensures specified exceptions are grouped together on the task level
    using custom fingerprint prefixes.

    Args:
        exception_mapping: Mapping from exception types to their fingerprint prefix strings
        refinements: Additional refinement strings to append to the fingerprint
    """
    task_state = current_task()
    if task_state:

        def process_error(event: _Event, exc_info: _ExcInfo) -> _Event | None:
            exc = exc_info[1]
            for exc_type, fingerprint_prefix in exception_mapping.items():
                if isinstance(exc, exc_type):
                    event["fingerprint"] = [
                        fingerprint_prefix,
                        task_state.namespace,
                        task_state.taskname,
                        *refinements,
                    ]
                    break
            return event

        with sentry_sdk.new_scope() as scope:
            scope.add_error_processor(process_error)
            yield
    else:
        logger.info("No task state found in exception_grouping_context")
        yield


@contextmanager
def timeout_grouping_context(*refinements: str) -> Generator[None]:
    """
    Context manager that ensures that ProcessingDeadlineExceeded errors are grouped together on the task level.
    Grouping based on specific stacktrace is usually inappropriate because once we've past the deadline, any
    subsequent line of code executed may be running when it is raised.
    Defaulting to grouping by task is more accurate, and where there's a need to subdivide that, we
    offer the ability to refine.
    """
    with exception_grouping_context(
        {ProcessingDeadlineExceeded: "task.processing_deadline_exceeded"}, *refinements
    ):
        yield


@contextmanager
def quiet_retriable_timeouts() -> Generator[None]:
    """
    Context manager for tasks where ProcessingDeadlineExceeded is occasionally expected
    and safe to retry. When retries remain, the timeout is silently retried with no Sentry
    event. On the final attempt, the exception propagates normally so it is reported as an
    error by the framework.

    Must be used inside a task with retries configured.
    """
    try:
        yield
    except ProcessingDeadlineExceeded:
        task_state = current_task()
        if task_state and task_state.retries_remaining:
            raise RetryTaskError()
        else:
            raise


@contextmanager
def quiet_redis_noise(*, report_cluster_exceptions_to_sentry: bool = True) -> Generator[None]:
    """
    Context manager that sets up a Sentry error processor to quiet Redis noise.
    Specifically, the current library versions report TimeoutError and MovedError
    internally even when they're being appropriately handled, and it's incorrect for
    those to be treated as errors in Sentry.

    RedisClusterException always propagates. By default, report it to Sentry here
    so failures in the same task group together regardless of the Redis call site.
    Disable reporting only when the caller handles it, for example when Taskbroker
    groups exhausted retries by namespace and task name.
    """
    with (
        exception_grouping_context({RedisClusterException: "redis.redis_cluster_exception"}),
        set_sentry_exception_levels({RedisTimeoutError: "info", MovedError: "info"}),
    ):
        try:
            yield
        except RedisClusterException:
            if report_cluster_exceptions_to_sentry:
                sentry_sdk.capture_exception()
            raise
