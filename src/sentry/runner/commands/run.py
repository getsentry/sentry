from __future__ import annotations

import logging
import multiprocessing
import os
import random
import signal
import threading
import time
from multiprocessing.synchronize import Event
from typing import Any

import click
import taskbroker_client.constants as taskworker_constants
from taskbroker_client.scheduler import RunStorage, ScheduleRunner

from sentry import options as sentry_options
from sentry.bgtasks.api import managed_bgtasks
from sentry.runner.decorators import configuration, log_options
from sentry.utils.kafka import run_processor_with_signals
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

DEFAULT_BLOCK_SIZE = int(32 * 1e6)
logger = logging.getLogger("sentry.runner.commands.run")


def _address_validate(
    ctx: object, param: object, value: str | None
) -> tuple[None, None] | tuple[str, int | None]:
    if value is None:
        return (None, None)

    if ":" in value:
        host, port_s = value.split(":", 1)
        port: int | None = int(port_s)
    else:
        host = value
        port = None
    return host, port


def _tick_taskworker_scheduler(runner: ScheduleRunner) -> float:
    # The scheduler initiates this work on Sentry's behalf.
    with viewer_context_scope(ViewerContext(actor=Actor(type=ActorType.SYSTEM))):
        return runner.tick()


@click.group()
def run() -> None:
    "Run a service."


@run.command()
@click.option(
    "--bind",
    "-b",
    default=None,
    help="Bind address.",
    metavar="ADDRESS",
    callback=_address_validate,
)
@click.option(
    "--workers", "-w", default=0, help="The number of worker processes for handling requests."
)
@click.option("--upgrade", default=False, is_flag=True, help="Upgrade before starting.")
@click.option(
    "--with-lock", default=False, is_flag=True, help="Use a lock if performing an upgrade."
)
@click.option(
    "--noinput", default=False, is_flag=True, help="Do not prompt the user for input of any kind."
)
@log_options()
@configuration
def web(
    bind: tuple[None, None] | tuple[str, int | None],
    workers: int,
    upgrade: bool,
    with_lock: bool,
    noinput: bool,
) -> None:
    "Run web service."
    if upgrade:
        click.echo("Performing upgrade before service startup...")
        from sentry.runner import call_command

        try:
            call_command(
                "sentry.runner.commands.upgrade.upgrade",
                verbosity=0,
                noinput=noinput,
                lock=with_lock,
            )
        except click.ClickException:
            if with_lock:
                click.echo("!! Upgrade currently running from another process, skipping.", err=True)
            else:
                raise

    with managed_bgtasks(role="web"):
        from sentry.services.http import SentryHTTPServer

        SentryHTTPServer(host=bind[0], port=bind[1], workers=workers).run()


@run.command()
@click.option(
    "--redis-cluster",
    help="The rediscluster name to store run state in.",
    default="default",
)
@log_options()
@configuration
def taskworker_scheduler(redis_cluster: str, **options: Any) -> None:
    """
    Run a scheduler for taskworkers

    All tasks defined in settings.TASKWORKER_SCHEDULES will be scheduled as required.
    """
    from django.conf import settings

    from sentry.taskworker.runtime import app
    from sentry.utils.redis import redis_clusters

    app.load_modules()
    run_storage = RunStorage(metrics=app.metrics, redis=redis_clusters.get(redis_cluster))

    with managed_bgtasks(role="taskworker-scheduler"):
        runner = ScheduleRunner(app, run_storage)
        for key, schedule_data in settings.TASKWORKER_SCHEDULES.items():
            runner.add(key, schedule_data)

        logger.info(
            "taskworker.scheduler.schedule_data",
            extra={
                "schedule_keys": list(settings.TASKWORKER_SCHEDULES.keys()),
            },
        )

        runner.log_startup()
        while True:
            sleep_time = _tick_taskworker_scheduler(runner)
            time.sleep(sleep_time)


@run.command()
@click.option(
    "--push-mode", help="Whether to run in PUSH or PULL mode.", default=False, is_flag=True
)
@click.option(
    "--batch-push-mode", help="Whether to run in BATCH PUSH mode.", default=False, is_flag=True
)
@click.option(
    "--rpc-host",
    help="The hostname and port for the taskbroker gRPC server. When using num-brokers the hostname will be appended with `-{i}` to connect to individual brokers.",
    default="127.0.0.1:50051",
)
@click.option(
    "--worker-rpc-port",
    help="Port for the taskworker gRPC server to listen on when it is running in push mode.",
    default=50052,
    type=int,
)
@click.option(
    "--health-port",
    help="Port for gRPC health checks in push mode, served apart from the push server. When set, pushes beyond --concurrency are rejected instead of queueing.",
    default=None,
    type=int,
)
@click.option(
    "--num-brokers", help="Number of brokers available to connect to", default=None, type=int
)
@click.option(
    "--rpc-host-list",
    help="Provide a comma separated list of broker RPC host:ports. Use when your broker host names are not compatible with `rpc-host`",
    default=None,
)
@click.option(
    "--max-child-task-count",
    help="Number of tasks child processes execute before being restart",
    default=taskworker_constants.DEFAULT_CHILD_TASK_COUNT,
)
@click.option("--concurrency", help="Number of child processes to create.", default=1)
@click.option(
    "--min-concurrency", help="Minimum number of children that should always be active.", default=0
)
@click.option(
    "--namespace", help="The dedicated task namespace that this worker processes", default=None
)
@click.option(
    "--result-queue-maxsize",
    help="Size of multiprocessing queue for child process results",
    default=taskworker_constants.DEFAULT_WORKER_QUEUE_SIZE,
)
@click.option(
    "--child-tasks-queue-maxsize",
    help="Size of multiprocessing queue for pending tasks for child processes",
    default=taskworker_constants.DEFAULT_WORKER_QUEUE_SIZE,
)
@click.option(
    "--rebalance-after",
    help="The number of tasks to process before choosing a new broker instance. Requires num-brokers > 1",
    default=taskworker_constants.DEFAULT_REBALANCE_AFTER,
)
@click.option(
    "--processing-pool-name",
    help="The name of the processing pool being used",
    default="unknown",
)
@click.option(
    "--pod-name",
    help="The name of the pod running this worker",
    default="unknown",
)
@click.option(
    "--health-check-file-path",
    help="Full path of the health check file if health check is to be enabled",
)
@click.option(
    "--health-check-sec-per-touch",
    help="The number of seconds before touching the health check file",
    default=taskworker_constants.DEFAULT_WORKER_HEALTH_CHECK_SEC_PER_TOUCH,
)
@click.option(
    "--push-timeout-sec",
    help="The timeout in seconds for the worker to wait to push a task into the child queue",
    default=5.0,
    type=float,
)
@click.option(
    "--future-checking-frequency",
    help="How long the future checking thread in each worker child sleeps between iterations"
    "to take pressure off the GIL",
    default=0.1,
    type=float,
)
@click.option(
    "--prometheus-port",
    help="Expose worker occupancy on this port for Prometheus scraping. Unset = disabled.",
    default=None,
    type=int,
)
@click.option(
    "--autoreload",
    is_flag=True,
    default=False,
    help="Restart the worker when Python files change. For local development only.",
)
@log_options()
@configuration
def taskworker(**options: Any) -> None:
    """
    Run a taskworker worker
    """
    os.environ["GRPC_ENABLE_FORK_SUPPORT"] = "0"
    if options.pop("autoreload"):
        _run_taskworker_with_autoreload(**options)
    else:
        run_taskworker(**options)


def _run_taskworker_with_autoreload(**options: Any) -> None:
    # watchfiles pulls in anyio, which CLI startup must not import.
    import watchfiles

    import sentry
    from sentry.runner.settings import discover_configs

    # Run the worker in its own process so its signal handlers get the main thread.
    # Known gap: a task still running 5s after SIGINT orphans its child and gets redelivered.
    ready = multiprocessing.get_context("spawn").Event()
    try:
        watchfiles.run_process(
            os.path.dirname(sentry.__file__),
            discover_configs()[0],
            target=_run_reloaded_taskworker,
            kwargs={"ready": ready, **options},
            callback=lambda _: _wait_for_reloaded_taskworker(ready),
            watch_filter=watchfiles.PythonFilter(),
        )
    except KeyboardInterrupt:
        # Stopped while waiting on a restart. watchfiles has already stopped
        # the worker on its way out.
        pass


def _wait_for_reloaded_taskworker(ready: Event) -> None:
    # A SIGINT before the worker registers its handler skips the shutdown that
    # stops its children, which are then orphaned when watchfiles kills it.
    # So hold off restarting until the handler is in place.
    while not ready.wait(timeout=0.1):
        if not multiprocessing.active_children():
            break
    ready.clear()


def _run_reloaded_taskworker(ready: Event, **options: Any) -> None:
    # Runs in a fresh spawned process, which has to configure Sentry again.
    from sentry.runner import configure

    threading.Thread(
        target=_set_when_sigint_handled,
        args=(ready, signal.getsignal(signal.SIGINT)),
        daemon=True,
    ).start()
    try:
        configure()
        run_taskworker(**options)
    except KeyboardInterrupt:
        # A Ctrl-C arrived before the worker registered its SIGINT handler.
        # Ignore the second SIGINT watchfiles sends while we exit.
        signal.signal(signal.SIGINT, signal.SIG_IGN)


def _set_when_sigint_handled(ready: Event, initial_handler: Any) -> None:
    # The worker registers its handler deep inside start(), with no hook to
    # tell us, so watch for it to replace the initial one.
    while signal.getsignal(signal.SIGINT) is initial_handler:
        time.sleep(0.05)
    ready.set()


def run_taskworker(
    push_mode: bool,
    batch_push_mode: bool,
    worker_rpc_port: int,
    health_port: int | None,
    rpc_host: str,
    num_brokers: int | None,
    rpc_host_list: str | None,
    max_child_task_count: int,
    namespace: str | None,
    concurrency: int,
    min_concurrency: int,
    child_tasks_queue_maxsize: int,
    result_queue_maxsize: int,
    rebalance_after: int,
    processing_pool_name: str,
    pod_name: str,
    health_check_file_path: str | None,
    health_check_sec_per_touch: float,
    push_timeout_sec: float,
    future_checking_frequency: float,
    prometheus_port: int | None,
    **options: Any,
) -> None:
    """
    taskworker factory that can be reloaded
    """
    from taskbroker_client.worker import PushTaskWorker, TaskWorker
    from taskbroker_client.worker.client import make_broker_hosts

    skip_awaiting_futures = sentry_options.get("taskworker.skip.awaiting.futures")
    with managed_bgtasks(role="taskworker"):
        if push_mode or batch_push_mode:
            worker: PushTaskWorker | TaskWorker = PushTaskWorker(
                app_module="sentry.taskworker.bootstrap:app",
                broker_service=rpc_host,
                max_child_task_count=max_child_task_count,
                namespace=namespace,
                concurrency=concurrency,
                min_concurrency=min_concurrency,
                child_tasks_queue_maxsize=child_tasks_queue_maxsize,
                result_queue_maxsize=result_queue_maxsize,
                rebalance_after=rebalance_after,
                processing_pool_name=processing_pool_name,
                pod_name=pod_name,
                health_check_file_path=health_check_file_path,
                health_check_sec_per_touch=health_check_sec_per_touch,
                grpc_port=worker_rpc_port,
                health_port=health_port,
                push_task_timeout=push_timeout_sec,
                skip_awaiting_futures=skip_awaiting_futures,
                future_checking_frequency=future_checking_frequency,
                prometheus_port=prometheus_port,
            )
        else:
            worker = TaskWorker(
                app_module="sentry.taskworker.bootstrap:app",
                broker_hosts=make_broker_hosts(
                    host_prefix=rpc_host, num_brokers=num_brokers, host_list=rpc_host_list
                ),
                max_child_task_count=max_child_task_count,
                namespace=namespace,
                concurrency=concurrency,
                min_concurrency=min_concurrency,
                child_tasks_queue_maxsize=child_tasks_queue_maxsize,
                result_queue_maxsize=result_queue_maxsize,
                rebalance_after=rebalance_after,
                processing_pool_name=processing_pool_name,
                health_check_file_path=health_check_file_path,
                health_check_sec_per_touch=health_check_sec_per_touch,
                skip_awaiting_futures=skip_awaiting_futures,
                future_checking_frequency=future_checking_frequency,
            )
        exitcode = worker.start()
        raise SystemExit(exitcode)


@run.command()
@log_options()
@configuration
@click.option(
    "--repeat",
    type=int,
    help="Number of messages to send to the kafka topic",
    default=1,
    show_default=True,
)
@click.option(
    "--infinite",
    is_flag=True,
    default=False,
    help="Send tasks indefinitely",
)
@click.option(
    "--infinite-delay-ms",
    type=int,
    help="The delay in milliseconds between each task",
    default=0,
)
@click.option(
    "--kwargs",
    type=str,
    help="Task function keyword arguments",
)
@click.option(
    "--args",
    type=str,
    help="Task function arguments",
)
@click.option(
    "--task-function-path",
    type=str,
    help="The path to the function name of the task to execute",
    required=True,
)
@click.option(
    "--bootstrap-servers",
    type=str,
    help="The bootstrap servers to use for the kafka topic",
    default="127.0.0.1:9092",
)
@click.option(
    "--kafka-topic",
    type=str,
    help="The kafka topic to use for the task",
    default=None,
)
@click.option(
    "--namespace",
    type=str,
    help="The namespace that the task is registered in",
    default=None,
)
@click.option(
    "--application",
    type=str,
    help="Override the application field on generated task activations",
    default=None,
)
@click.option(
    "--extra-arg-bytes",
    type=int,
    help="Generater random args of specified size in bytes",
    default=None,
)
def taskbroker_send_tasks(
    task_function_path: str,
    args: str,
    kwargs: str,
    repeat: int,
    infinite: bool,
    infinite_delay_ms: int,
    bootstrap_servers: str,
    kafka_topic: str,
    namespace: str,
    application: str | None,
    extra_arg_bytes: int | None,
) -> None:
    from taskbroker_client.canary import CANARY_TASK_NAME
    from taskbroker_client.constants import INTERNAL_NAMESPACE

    from sentry.conf.server import KAFKA_CLUSTERS
    from sentry.taskworker.adapters import set_route_overrides
    from sentry.taskworker.runtime import app
    from sentry.utils.imports import import_string

    if bootstrap_servers:
        KAFKA_CLUSTERS["default"]["common"]["bootstrap.servers"] = bootstrap_servers

    if kafka_topic and namespace:
        set_route_overrides({namespace: kafka_topic})

    if task_function_path == CANARY_TASK_NAME and namespace == INTERNAL_NAMESPACE:
        func = app.get_task(namespace, task_function_path)
    else:
        try:
            func = import_string(task_function_path)
        except Exception as e:
            click.echo(f"Error: {e}")
            raise click.Abort()

    task_args = [] if not args else eval(args)
    task_kwargs = {} if not kwargs else eval(kwargs)

    if extra_arg_bytes is not None:
        extra_padding_arg = "".join(
            [chr(ord("a") + random.randint(0, ord("z") - ord("a"))) for _ in range(extra_arg_bytes)]
        )
        task_args.append(extra_padding_arg)

    if application is not None:
        func.namespace.application = application

    if not infinite:
        checkmarks = {int(repeat * (i / 10)) for i in range(1, 10)}
        for i in range(repeat):
            func.delay(*task_args, **task_kwargs)
            if i in checkmarks:
                click.echo(message=f"{int((i / repeat) * 100)}% complete")

        click.echo(message=f"Successfully sent {repeat} messages.")
    else:
        sent = 0.0
        start_time = time.time()
        while True:
            func.delay(*task_args, **task_kwargs)
            sent += 1.0
            interval = time.time() - start_time
            if sent % 1000 == 0 and interval > 10:
                throughput = sent / interval
                click.echo(
                    message=f"Sent {sent} messages in {interval} seconds. Throughput: {throughput} messages/second."
                )
                start_time = time.time()
                sent = 0.0

            if infinite_delay_ms > 0:
                time.sleep(infinite_delay_ms / 1000.0)


@run.command("consumer")
@log_options()
@click.argument(
    "consumer_name",
)
@click.argument("consumer_args", nargs=-1)
@click.option(
    "--topic",
    type=str,
    help="Which physical topic to use for this consumer. This can be a topic name that is not specified in settings. The logical topic is still hardcoded in sentry.consumers.",
)
@click.option(
    "--kafka-slice-id",
    type=int,
    help="Which sliced kafka topic to use. This only applies if the target topic is configured in SLICED_KAFKA_TOPICS.",
)
@click.option(
    "--consumer-group",
    "group_id",
    required=True,
    help="Kafka consumer group for the consumer.",
)
@click.option(
    "--auto-offset-reset",
    "auto_offset_reset",
    default="earliest",
    type=click.Choice(["earliest", "latest", "error"]),
    help="Position in the commit log topic to begin reading from when no prior offset has been recorded.",
)
@click.option("--join-timeout", type=float, help="Join timeout in seconds.", default=None)
@click.option(
    "--max-poll-interval-ms",
    type=int,
    default=30000,
)
@click.option(
    "--group-instance-id",
    type=str,
    default=None,
)
@click.option(
    "--synchronize-commit-log-topic",
    help="Topic that the Snuba writer is publishing its committed offsets to.",
)
@click.option(
    "--synchronize-commit-group",
    help="Consumer group that the Snuba writer is committing its offset as.",
)
@click.option(
    "--healthcheck-file-path",
    help="A file to touch roughly every second to indicate that the consumer is still alive. See https://getsentry.github.io/arroyo/strategies/healthcheck.html for more information.",
)
@click.option(
    "--enable-dlq/--disable-dlq",
    help="Enable dlq to route invalid messages to the dlq topic. See https://getsentry.github.io/arroyo/dlqs.html#arroyo.dlq.DlqPolicy for more information.",
    is_flag=True,
    default=True,
)
@click.option(
    "--stale-threshold-sec",
    type=click.IntRange(min=120),
    help="Enable backlog queue to route stale messages to the blq topic.",
)
@click.option(
    "--log-level",
    type=click.Choice(["debug", "info", "warning", "error", "critical"], case_sensitive=False),
    help="log level to pass to the arroyo consumer",
)
@click.option(
    "--strict-offset-reset/--no-strict-offset-reset",
    default=True,
    help=(
        "--strict-offset-reset, the default, means that the kafka consumer "
        "still errors in case the offset is out of range.\n\n"
        "--no-strict-offset-reset will use the auto offset reset even in that case. "
        "This is useful in development, but not desirable in production since expired "
        "offsets mean data-loss.\n\n"
    ),
)
@click.option(
    "--max-dlq-buffer-length",
    type=int,
    help="The maximum number of messages to buffer in the dlq before dropping messages. Defaults to unbounded.",
)
@click.option(
    "--quantized-rebalance-delay-secs",
    type=int,
    default=None,
    help="Quantized rebalancing means that during deploys, rebalancing is triggered across all pods within a consumer group at the same time. The value is used by the pods to align their group join/leave activity to some multiple of the delay",
)
@click.option(
    "--profile-consumer-join",
    is_flag=True,
    default=False,
    help="Adds a ProcessingStrategy to the start of a consumer that records a transaction of the consumer's join() method.",
)
@click.option(
    "--arroyo-arg",
    "arroyo_args",
    multiple=True,
    help="Override StreamProcessor arguments. Format: --arroyo-arg='key:value'. Example: --arroyo-arg='join_timeout:60'",
)
@configuration
def basic_consumer(
    consumer_name: str,
    consumer_args: tuple[str, ...],
    topic: str | None,
    kafka_slice_id: int | None,
    quantized_rebalance_delay_secs: int | None,
    arroyo_args: tuple[str, ...],
    **options: Any,
) -> None:
    """
    Launch a "new-style" consumer based on its "consumer name".

    Example:

        sentry run consumer ingest-occurrences --consumer-group ingest-occurrences

    runs the ingest-occurrences consumer with the consumer group ingest-occurrences.

    Consumers are defined in 'sentry.consumers'. Each consumer can take
    additional CLI options. Those can be passed after '--':

        sentry run consumer ingest-occurrences --consumer-group occurrence-consumer -- --processes 1

    Consumer-specific arguments can be viewed with:

        sentry run consumer ingest-occurrences --consumer-group occurrence-consumer -- --help
    """
    from sentry.consumers import get_stream_processor
    from sentry.metrics.middleware import add_global_tags
    from sentry.options import get

    log_level = options.pop("log_level", None)
    if log_level is not None:
        logging.getLogger("arroyo").setLevel(log_level.upper())

    # Savepoint overflow reports name the consumer; Arroyo's spawned workers inherit the environment.
    os.environ["SENTRY_CONSUMER_NAME"] = consumer_name

    add_global_tags(
        all_threads=True,
        set_sentry_tags=True,
        tags={
            "kafka_topic": topic,
            "consumer_group": options["group_id"],
            "kafka_slice_id": kafka_slice_id,
        },
    )

    processor = get_stream_processor(
        consumer_name,
        consumer_args,
        topic=topic,
        kafka_slice_id=kafka_slice_id,
        add_global_tags=True,
        arroyo_args=arroyo_args,
        **options,
    )

    dump_stacktrace_on_shutdown = consumer_name in get("consumer.dump_stacktrace_on_shutdown", [])
    verbose_multiprocessing_logs = consumer_name in get("consumer.verbose_multiprocessing_logs", [])

    run_processor_with_signals(
        processor,
        quantized_rebalance_delay_secs,
        dump_stacktrace_on_shutdown,
        verbose_multiprocessing_logs,
    )


@run.command("dev-consumer")
@click.argument("consumer_names", nargs=-1)
@log_options()
@configuration
def dev_consumer(consumer_names: tuple[str, ...]) -> None:
    """
    Launch multiple "new-style" consumers in the same thread.

    This does the same thing as 'sentry run consumer', but is not configurable,
    hardcodes consumer groups and is highly imperformant.
    """

    from sentry.consumers import get_stream_processor

    processors = [
        get_stream_processor(
            consumer_name,
            [],
            topic=None,
            group_id="sentry-consumer",
            auto_offset_reset="latest",
            strict_offset_reset=False,
            join_timeout=None,
            max_poll_interval_ms=None,
            synchronize_commit_group=None,
            synchronize_commit_log_topic=None,
            enable_dlq=False,
            stale_threshold_sec=None,
            healthcheck_file_path=None,
            enforce_schema=True,
            profile_consumer_join=False,
        )
        for consumer_name in consumer_names
    ]

    def handler(signum: object, frame: object) -> None:
        for processor in processors:
            processor.signal_shutdown()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)

    while True:
        for processor in processors:
            processor._run_once()


@run.command("backpressure-monitor")
@log_options()
@configuration
def backpressure_monitor() -> None:
    from sentry.processing.backpressure.monitor import start_service_monitoring

    start_service_monitoring()
