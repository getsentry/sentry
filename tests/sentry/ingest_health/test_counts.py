from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

from sentry.eventstream.types import EventStreamEventType
from sentry.ingest_health.counts import ERRORS_STORED
from sentry.services.eventstore.models import Event
from sentry.tasks.post_process import post_process_group
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options


def count_every_item() -> Any:
    return mock.patch("sentry.ingest_health.counts.random", mock.Mock(random=lambda: 0.0))


class CountStoredErrorsTest(TestCase):
    def _store(self, received: datetime) -> Event:
        event = self.store_event(
            data={"timestamp": before_now(seconds=5).isoformat()}, project_id=self.project.id
        )
        event.data["received"] = received.timestamp()
        event.data.save()
        return event

    def _post_process(self, event: Event) -> None:
        post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            group_id=event.group_id,
            event_id=event.event_id,
            project_id=event.project_id,
            eventstream_type=EventStreamEventType.Error.value,
        )

    def test_late_errors_count_towards_the_minute_they_were_received(self) -> None:
        minute = before_now(minutes=20).replace(second=0, microsecond=0)
        with (
            override_options({"ingest_health.errors_stored.enabled": True}),
            count_every_item(),
        ):
            self._post_process(self._store(minute + timedelta(seconds=10)))
            self._post_process(self._store(minute + timedelta(seconds=50)))

        # One in 100 errors is counted, so each stands in for 100.
        counts = ERRORS_STORED.get_counts([minute, minute + timedelta(minutes=1)])
        assert counts == [200, None]

    def test_counts_nothing_when_off(self) -> None:
        minute = datetime.now(UTC).replace(second=0, microsecond=0)
        with count_every_item():
            self._post_process(self._store(minute))

        assert ERRORS_STORED.get_counts([minute]) == [None]
