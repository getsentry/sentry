import time

from sentry import options
from sentry.outage_detector.detector import run_detector
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import outage_detector_tasks


@instrumented_task(
    name="sentry.outage_detector.detector_tasks.detect_dependency_outages",
    namespace=outage_detector_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def detect_dependency_outages() -> None:
    """Score outbound call windows and log outage state changes. It doesn't notify anyone."""
    if not options.get("outage_detector.detect"):
        return
    run_detector(time.time())
