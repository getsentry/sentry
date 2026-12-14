from unittest import mock

import pytest
import sentry_sdk
from click.testing import CliRunner

from sentry.metrics import middleware
from sentry.runner.commands import run
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.viewer_context import Actor, ActorType, ViewerContext, get_viewer_context


@pytest.mark.parametrize(
    ("value", "expected"),
    (
        (None, (None, None)),
        ("192.168.1.1", ("192.168.1.1", None)),
        ("192.168.1.1:9001", ("192.168.1.1", 9001)),
    ),
)
def test_address_validate(value: str | None, expected: tuple[str | None, int | None]) -> None:
    ctx, param = mock.Mock(), mock.Mock()
    assert run._address_validate(ctx, param, value) == expected


def test_taskworker_scheduler_tick_sets_system_viewer_context() -> None:
    runner = mock.Mock()

    def tick() -> float:
        assert get_viewer_context() == ViewerContext(actor=Actor(type=ActorType.SYSTEM))
        return 1.0

    runner.tick.side_effect = tick

    assert run._tick_taskworker_scheduler(runner) == 1.0
    assert get_viewer_context() is None


@django_db_all
def test_consumer_tags_its_metrics_with_its_name() -> None:
    with (
        mock.patch.object(middleware, "_GLOBAL_TAGS", []),
        mock.patch("sentry.consumers.get_stream_processor"),
        mock.patch.object(run, "run_processor_with_signals"),
        sentry_sdk.isolation_scope(),
    ):
        result = CliRunner().invoke(
            run.basic_consumer, ["ingest-occurrences", "--consumer-group", "ingest-occurrences-0"]
        )
        global_tags = middleware.get_current_global_tags()

    assert result.exit_code == 0, result.output
    assert global_tags["consumer_name"] == "ingest-occurrences"
