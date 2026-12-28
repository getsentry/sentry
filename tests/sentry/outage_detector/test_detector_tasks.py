from sentry.outage_detector.detector import last_scored_key
from sentry.outage_detector.detector_tasks import detect_dependency_outages
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils import redis


@django_db_all
def test_task_does_nothing_unless_detect_is_on() -> None:
    client = redis.redis_clusters.get("default")
    key = last_scored_key(30, "backend")
    detect_dependency_outages()
    assert client.get(key) is None

    with override_options({"outage_detector.detect": True}):
        detect_dependency_outages()
    assert client.get(key) is not None
