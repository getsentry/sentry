import datetime
import logging
from datetime import timedelta
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from dateutil.parser import parse as parse_datetime
from django.utils import timezone

from sentry import features, options
from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.locks import locks
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import uptime_tasks
from sentry.uptime.autodetect.ranking import (
    delete_candidate_projects_for_org,
    delete_candidate_urls_for_project,
    delete_organization_bucket,
    get_candidate_projects_for_org,
    get_candidate_urls_for_project,
    get_organization_bucket,
    is_failed_onboarding_organization,
    should_autodetect_for_organization,
    should_autodetect_for_project,
)
from sentry.uptime.subscriptions.subscriptions import (
    create_uptime_detector,
    delete_uptime_detector,
    get_auto_monitored_detectors_for_project,
    is_url_auto_monitored_for_project,
)
from sentry.uptime.types import DEFAULT_2XX_STATUS_ASSERTION, UptimeMonitorMode
from sentry.uptime.utils import get_cluster
from sentry.utils import metrics
from sentry.utils.hashlib import md5_text
from sentry.utils.locking import UnableToAcquireLock
from sentry.workflow_engine.models.detector import Detector

UPTIME_USER_AGENT = "SentryUptimeBot/1.0 (+http://docs.sentry.io/product/alerts/uptime-monitoring/)"
LAST_PROCESSED_KEY = "uptime_detector_last_processed"
SCHEDULER_LOCK_KEY = "uptime_detector_scheduler_lock"
FAILED_URL_RETRY_FREQ = timedelta(days=7)
URL_MIN_TIMES_SEEN = 5
URL_MIN_PERCENT = 0.05
# Default value for how often we should run these subscriptions when onboarding them
ONBOARDING_SUBSCRIPTION_INTERVAL_SECONDS = int(timedelta(minutes=60).total_seconds())
# Default timeout for auto-detected uptime monitors
ONBOARDING_SUBSCRIPTION_TIMEOUT_MS = 10_000

logger = logging.getLogger("sentry.uptime-url-autodetection")


@instrumented_task(
    name="sentry.uptime.detectors.tasks.schedule_detections",
    namespace=uptime_tasks,
    processing_deadline_duration=60,
)
def schedule_autodetections() -> None:
    """
    Runs regularly and fires off a task for each autodetection bucket that needs to be run since
    this task last ran.
    """
    lock = locks.get(
        SCHEDULER_LOCK_KEY,
        duration=60,
        name="uptime.detection.schedule_detections",
    )
    try:
        with lock.acquire():
            cluster = get_cluster()
            last_processed = cluster.get(LAST_PROCESSED_KEY)
            if last_processed is None:
                last_processed = timezone.now().replace(second=0, microsecond=0)
            else:
                last_processed = datetime.datetime.fromtimestamp(
                    int(last_processed), tz=datetime.UTC
                )

            minutes_since_last_processed = int(
                (timezone.now() - last_processed) / timedelta(minutes=1)
            )
            for _ in range(minutes_since_last_processed):
                metrics.incr("uptime.detectors.scheduler.scheduled_bucket")
                last_processed = last_processed + timedelta(minutes=1)
                process_autodetection_bucket.delay(last_processed.isoformat())

            cluster.set(LAST_PROCESSED_KEY, int(last_processed.timestamp()), timedelta(hours=1))
    except UnableToAcquireLock:
        # If we can't acquire the lock it just means another task is already handling scheduling,
        # so just exit
        metrics.incr("uptime.detectors.scheduler.unable_to_acquire_lock")


@instrumented_task(
    name="sentry.uptime.detectors.tasks.process_detection_bucket",
    namespace=uptime_tasks,
)
def process_autodetection_bucket(bucket: str) -> None:
    """
    Schedules url autodetection for all projects in this time bucket that saw promising urls.
    """
    date_bucket = parse_datetime(bucket)

    for organization_id in get_organization_bucket(date_bucket):
        metrics.incr("uptime.detectors.scheduler.scheduled_organization")
        process_organization_url_ranking.delay(organization_id)
    delete_organization_bucket(date_bucket)


@instrumented_task(
    name="sentry.uptime.detectors.tasks.process_organization_url_ranking",
    namespace=uptime_tasks,
    processing_deadline_duration=20,
)
def process_organization_url_ranking(organization_id: int) -> None:
    org = Organization.objects.get_from_cache(id=organization_id)
    logger.info(
        "uptime.process_organization",
        extra={"organization_id": org.id},
    )
    # The failed onboarding pause is checked here rather than in `should_autodetect_for_organization`, which
    # also runs for every error event in post_process.
    should_autodetect = should_autodetect_for_organization(
        org
    ) and not is_failed_onboarding_organization(org.id)

    for project_id, project_count in get_candidate_projects_for_org(org):
        project = Project.objects.get_from_cache(id=project_id)
        if not should_autodetect:
            # We still want to clear up these urls even if we're no longer autodetecting
            delete_candidate_urls_for_project(project)
        else:
            if process_project_url_ranking(project, project_count):
                metrics.incr("uptime.detectors.scheduler.detected_url_for_organization")
                should_autodetect = False

    delete_candidate_projects_for_org(org)


def process_project_url_ranking(project: Project, project_url_count: int) -> bool:
    """
    Looks at candidate urls for a project and determines whether we should start monitoring them
    """
    logger.info(
        "uptime.process_project",
        extra={
            "project_id": project.id,
            "project_url_count": project_url_count,
        },
    )
    if not should_autodetect_for_project(project):
        metrics.incr("uptime.detectors.project_detection_skipped")
        return False

    found_url = False

    for url, url_count in get_candidate_urls_for_project(project, limit=5):
        if process_candidate_url(project, project_url_count, url, url_count):
            found_url = True
            break
    else:
        # TODO: If we don't find any urls to monitor, we want to increment a counter in redis and check the value.
        # After a number of failures, we want to stop checking for this project for a while.
        pass

    delete_candidate_urls_for_project(project)
    return found_url


def process_candidate_url(
    project: Project, project_url_count: int, url: str, url_count: int
) -> bool:
    """
    Takes a candidate url for a project and determines whether we should create an uptime subscription for it.
    Checks that:
     - URL has been seen at least `URL_MIN_TIMES_SEEN` times and is seen in at least `URL_MIN_PERCENT` of events with urls
     - URL hasn't already been checked and failed recently
     - Whether we are already monitoring this url for this project
     - Whether the url's robots.txt will allow us to monitor this url

    If the url passes, and we don't already have a subscription for it, then create a new remote subscription for the
    url and delete any existing automated monitors.
    """
    logger.info(
        "uptime.process_project_url",
        extra={
            "project_id": project.id,
            "project_url_count": project_url_count,
            "url": url,
            "url_count": url_count,
        },
    )
    # The url has to be seen a minimum number of times, and make up at least
    # a certain percentage of all urls seen in this project
    if url_count < URL_MIN_TIMES_SEEN or url_count / project_url_count < URL_MIN_PERCENT:
        metrics.incr("uptime.detectors.candidate_url.failed", tags={"reason": "below_thresholds"})
        return False

    # See if we're already auto monitoring this url on this project
    if is_url_auto_monitored_for_project(project, url):
        # Just mark this successful so `process_project_url_ranking` will choose to not process urls for this project
        # for a week
        metrics.incr("uptime.detectors.candidate_url.failed", tags={"reason": "already_monitored"})
        return True

    # Check whether we've recently attempted to monitor this url recently and failed.
    if is_failed_url(url):
        metrics.incr("uptime.detectors.candidate_url.failed", tags={"reason": "previously_failed"})
        return False

    # Check robots.txt to see if it's ok for us to attempt to monitor this url
    if not check_url_robots_txt(url):
        metrics.incr("uptime.detectors.candidate_url.failed", tags={"reason": "robots_txt"})
        logger.info(
            "uptime.url_failed_robots_txt_check",
            extra={
                "url": url,
                "project": project.id,
            },
        )
        set_failed_url(url)
        return False

    logger.info(
        "uptime.url_autodetected",
        extra={
            "url": url,
            "project": project.id,
        },
    )
    if options.get("uptime.automatic-subscription-creation") and features.has(
        "organizations:uptime", project.organization
    ):
        # If we hit this point, then the url looks worth monitoring. Create an uptime subscription in monitor mode.
        # Autodetection stays enabled until the monitor graduates, so a monitor that fails onboarding doesn't
        # opt the organization out for good. See `handle_onboarding_result`.
        monitor_url_for_project(project, url)

    metrics.incr("uptime.detectors.candidate_url.succeeded", sample_rate=1.0)
    return True


def monitor_url_for_project(project: Project, url: str) -> Detector:
    """
    Start monitoring a url for a project. Creates a subscription using our onboarding interval and links the project to
    it. Also deletes any other auto-detected monitors since this one should replace them.
    """
    for uptime_detector in get_auto_monitored_detectors_for_project(project):
        delete_uptime_detector(uptime_detector)
    metrics.incr("uptime.detectors.candidate_url.monitor_created", sample_rate=1.0)
    return create_uptime_detector(
        project,
        # TODO(epurkhiser): This is where we would put the environment object
        # from autodetection if we decide to do that.
        environment=None,
        url=url,
        interval_seconds=ONBOARDING_SUBSCRIPTION_INTERVAL_SECONDS,
        timeout_ms=ONBOARDING_SUBSCRIPTION_TIMEOUT_MS,
        name=f"Uptime Monitoring for {url}",
        mode=UptimeMonitorMode.AUTO_DETECTED_ONBOARDING,
        assertion=DEFAULT_2XX_STATUS_ASSERTION,
    )


def is_failed_url(url: str) -> bool:
    key = get_failed_url_key(url)
    return get_cluster().exists(key) == 1


def set_failed_url(url: str) -> None:
    """
    If we failed to monitor a url for some reason, skip processing it for FAILED_URL_RETRY_FREQ
    """
    key = get_failed_url_key(url)
    # TODO: Jitter the expiry here, so we don't retry all at the same time.
    get_cluster().set(key, 1, ex=FAILED_URL_RETRY_FREQ)


def get_failed_url_key(url: str) -> str:
    return f"f:u:{md5_text(url).hexdigest()}"


def check_url_robots_txt(url: str) -> bool:
    try:
        return get_robots_txt_parser(url).can_fetch(UPTIME_USER_AGENT, url)
    except RestrictedIPAddress:
        logger.warning("Blocked robots.txt fetch to restricted IP", exc_info=True)
        return False
    except Exception:
        logger.warning("Failed to check robots.txt", exc_info=True)
        return True


def get_robots_txt_parser(url: str) -> RobotFileParser:
    robots_url = urljoin(url, "robots.txt")
    response = safe_urlopen(robots_url, timeout=10, allow_redirects=True)
    robot_parser = RobotFileParser(url=robots_url)
    if response.status_code in (401, 403):
        robot_parser.parse(["User-agent: *", "Disallow: /"])
    elif response.status_code >= 400:
        robot_parser.parse([])
    else:
        robot_parser.parse(response.text.splitlines())
    return robot_parser
