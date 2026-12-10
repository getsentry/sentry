import time
from collections.abc import Iterator
from unittest import mock

import pytest

from sentry.testutils.helpers.datetime import freeze_time
from sentry.utils.kafka import delay_kafka_rebalance


@pytest.fixture
def frozen_time_with_warp() -> Iterator[None]:
    # Patch the module's own `time` reference. Patching `time.sleep` would also let every other
    # thread in the test process move the frozen clock forward when it sleeps.
    with freeze_time() as frozen, mock.patch("sentry.utils.kafka.time") as kafka_time:
        kafka_time.time.side_effect = time.time
        kafka_time.sleep.side_effect = frozen.shift
        yield


@pytest.mark.usefixtures("frozen_time_with_warp")
@pytest.mark.parametrize("configured_delay", [5, 10, 15])
def test_delay_tick(configured_delay: int) -> None:
    delay_kafka_rebalance(configured_delay)

    after_delay_sec = int(time.time())

    assert after_delay_sec % configured_delay == 0
