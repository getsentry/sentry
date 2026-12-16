from __future__ import annotations

import logging
import uuid

from sentry.api.serializers import serialize
from sentry.api.serializers.models.group import SimpleGroupSerializer
from sentry.event_manager import EventManager
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.task_runner import TaskRunner
from sentry.testutils.silo import cell_silo_test
from sentry.testutils.skips import requires_snuba
from sentry.types.group import PriorityLevel

pytestmark = [requires_snuba]


@cell_silo_test
class TestEventManagerPriority(TestCase):
    def test_initial_priority_from_log_level(self) -> None:
        for level, expected_priority in (
            (logging.DEBUG, PriorityLevel.LOW),
            (logging.INFO, PriorityLevel.LOW),
            (logging.WARNING, PriorityLevel.MEDIUM),
            (logging.ERROR, PriorityLevel.HIGH),
            (logging.FATAL, PriorityLevel.HIGH),
        ):
            with self.subTest(level=level):
                event = EventManager(
                    {
                        "event_id": uuid.uuid4().hex,
                        "level": level,
                        "fingerprint": [str(level)],
                        "platform": "python",
                    }
                ).save(self.project.id)

                assert event.group is not None
                assert event.group.priority == expected_priority
                metadata = event.group.get_event_metadata()
                assert metadata["initial_priority"] == expected_priority
                assert "severity" not in metadata
                assert "severity_reason" not in metadata

    def test_existing_issue_keeps_priority_and_severity_metadata(self) -> None:
        with TaskRunner():
            first_event = EventManager(
                {
                    "event_id": uuid.uuid4().hex,
                    "level": logging.WARNING,
                    "fingerprint": ["existing-issue"],
                    "platform": "python",
                }
            ).save(self.project.id)
            group = first_event.group
            assert group is not None

            # Before scoring was retired, a high score raised warning events to high priority.
            group.update(
                priority=PriorityLevel.HIGH,
                data={
                    **group.data,
                    "metadata": {
                        **group.get_event_metadata(),
                        "initial_priority": PriorityLevel.HIGH,
                        "severity": 0.1121,
                        "severity_reason": "ml",
                    },
                },
            )

            next_event = EventManager(
                {
                    "event_id": uuid.uuid4().hex,
                    "level": logging.INFO,
                    "fingerprint": ["existing-issue"],
                    "platform": "python",
                }
            ).save(self.project.id)

            assert next_event.group_id == group.id
            group.refresh_from_db()
            assert group.level == logging.INFO
            assert group.priority == PriorityLevel.HIGH
            metadata = serialize(group, self.user, SimpleGroupSerializer())["metadata"]
            assert metadata["initial_priority"] == PriorityLevel.HIGH
            assert metadata["severity"] == 0.1121
            assert metadata["severity_reason"] == "ml"
