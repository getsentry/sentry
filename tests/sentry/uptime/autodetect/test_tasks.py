from __future__ import annotations

import re
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta
from unittest import mock
from unittest.mock import call
from urllib.robotparser import RobotFileParser

import pytest
import responses
from django.utils import timezone

from sentry.deletions.tasks.scheduled import run_scheduled_deletions
from sentry.locks import locks
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.testutils.cases import UptimeTestCase
from sentry.testutils.helpers import override_blocklist, with_feature
from sentry.testutils.helpers.datetime import freeze_time
from sentry.uptime.autodetect.ranking import (
    NUMBER_OF_BUCKETS,
    add_base_url_to_rank,
    get_organization_bucket,
    get_project_base_url_rank_key,
    set_failed_onboarding_organization,
)
from sentry.uptime.autodetect.tasks import (
    LAST_PROCESSED_KEY,
    SCHEDULER_LOCK_KEY,
    check_url_robots_txt,
    get_robots_txt_parser,
    is_failed_url,
    monitor_url_for_project,
    process_autodetection_bucket,
    process_candidate_url,
    process_organization_url_ranking,
    process_project_url_ranking,
    schedule_autodetections,
    set_failed_url,
)
from sentry.uptime.models import get_uptime_subscription
from sentry.uptime.subscriptions.subscriptions import (
    get_auto_monitored_detectors_for_project,
    is_url_auto_monitored_for_project,
)
from sentry.uptime.types import DEFAULT_2XX_STATUS_ASSERTION, UptimeMonitorMode
from sentry.uptime.utils import get_cluster
from sentry.workflow_engine.models import Detector


def make_unique_test_url() -> str:
    """Generate a unique test URL to avoid Redis pollution between tests."""
    unique_id = uuid.uuid4().hex[:8]
    return f"https://sentry-{unique_id}.io"


@freeze_time()
class ScheduleDetectionsTest(UptimeTestCase):
    def test_no_last_processed(self) -> None:
        # The first time this runs we don't expect much to happen,
        # just that it'll update the last processed date in redis
        cluster = get_cluster()
        assert not cluster.get(LAST_PROCESSED_KEY)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_autodetection_bucket"
        ) as mock_process_autodetection_bucket:
            schedule_autodetections()
            mock_process_autodetection_bucket.delay.assert_not_called()
        last_processed = cluster.get(LAST_PROCESSED_KEY)
        assert last_processed is not None
        assert int(last_processed) == int(
            timezone.now().replace(second=0, microsecond=0).timestamp()
        )

    def test_processes(self) -> None:
        cluster = get_cluster()
        current_bucket = timezone.now().replace(second=0, microsecond=0)
        last_processed_bucket = current_bucket - timedelta(minutes=10)
        cluster.set(LAST_PROCESSED_KEY, int(last_processed_bucket.timestamp()))
        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_autodetection_bucket"
        ) as mock_process_autodetection_bucket:
            schedule_autodetections()
            mock_process_autodetection_bucket.delay.assert_has_calls(
                [
                    call((last_processed_bucket + timedelta(minutes=i)).isoformat())
                    for i in range(1, 11)
                ]
            )
        last_processed = cluster.get(LAST_PROCESSED_KEY)
        assert last_processed is not None
        assert int(last_processed) == int(
            timezone.now().replace(second=0, microsecond=0).timestamp()
        )

    def test_lock(self) -> None:
        lock = locks.get(
            SCHEDULER_LOCK_KEY,
            duration=60,
            name="uptime.detection.schedule_detections",
        )
        with lock.acquire(), mock.patch("sentry.uptime.autodetect.tasks.metrics") as metrics:
            schedule_autodetections()
            metrics.incr.assert_called_once_with(
                "uptime.detectors.scheduler.unable_to_acquire_lock"
            )


@freeze_time()
class ProcessDetectionBucketTest(UptimeTestCase):
    def test_empty_bucket(self) -> None:
        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_organization_url_ranking"
        ) as mock_process_project_url_ranking:
            now = timezone.now().replace(second=0, microsecond=0)
            process_autodetection_bucket(now.isoformat())
            mock_process_project_url_ranking.delay.assert_not_called()

    def test_bucket(self) -> None:
        bucket = datetime(2024, 7, 18, 0, 21)
        dummy_organization_id = 21

        self.project.organization = Organization(id=dummy_organization_id)

        other_project = Project(
            id=1245, organization=Organization(id=dummy_organization_id + NUMBER_OF_BUCKETS)
        )
        shared_url = make_unique_test_url()
        add_base_url_to_rank(self.project, shared_url)
        add_base_url_to_rank(other_project, shared_url)

        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_organization_url_ranking"
        ) as mock_process_organization_url_ranking:
            process_autodetection_bucket(bucket.isoformat())
            mock_process_organization_url_ranking.delay.assert_has_calls(
                [call(self.project.organization.id), call(other_project.organization.id)],
                any_order=True,
            )

        assert get_organization_bucket(bucket) == set()


@freeze_time()
class ProcessOrganizationUrlRankingTest(UptimeTestCase):
    def test(self) -> None:
        # TODO: Better testing for this function when we implement things that happen on success
        url_1 = make_unique_test_url()
        url_2 = make_unique_test_url()
        project_2 = self.create_project()
        add_base_url_to_rank(self.project, url_2)
        add_base_url_to_rank(self.project, url_1)
        add_base_url_to_rank(self.project, url_1)
        add_base_url_to_rank(project_2, url_1)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_project_url_ranking",
            return_value=False,
        ) as mock_process_project_url_ranking:
            process_organization_url_ranking(self.organization.id)
            mock_process_project_url_ranking.assert_has_calls(
                [
                    call(self.project, 3),
                    call(project_2, 1),
                ]
            )

    def test_should_not_detect_project(self) -> None:
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_candidate_urls_for_project"
        ) as mock_get_candidate_urls_for_project:
            self.project.update_option("sentry:uptime_autodetection", False)
            assert not process_project_url_ranking(self.project, 5)
            mock_get_candidate_urls_for_project.assert_not_called()

    def test_should_not_detect_organization(self) -> None:
        url_1 = make_unique_test_url()
        url_2 = make_unique_test_url()
        project_2 = self.create_project()
        add_base_url_to_rank(self.project, url_2)
        add_base_url_to_rank(self.project, url_1)
        add_base_url_to_rank(self.project, url_1)
        add_base_url_to_rank(project_2, url_1)

        keys = [
            get_project_base_url_rank_key(self.project),
            get_project_base_url_rank_key(project_2),
        ]
        redis = get_cluster()
        assert all(redis.exists(key) for key in keys)

        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_candidate_urls_for_project"
        ) as mock_get_candidate_urls_for_project:
            self.organization.update_option("sentry:uptime_autodetection", False)
            assert not process_organization_url_ranking(self.organization.id)
            mock_get_candidate_urls_for_project.assert_not_called()
            assert all(not redis.exists(key) for key in keys)

    def test_failed_onboarding_organization(self) -> None:
        url = make_unique_test_url()
        add_base_url_to_rank(self.project, url)
        set_failed_onboarding_organization(self.organization.id)

        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_candidate_urls_for_project"
        ) as mock_get_candidate_urls_for_project:
            process_organization_url_ranking(self.organization.id)
            mock_get_candidate_urls_for_project.assert_not_called()
        assert not get_cluster().exists(get_project_base_url_rank_key(self.project))

    @with_feature("organizations:uptime")
    def test_onboarding_monitor_blocks_another(self) -> None:
        url = make_unique_test_url()
        project_2 = self.create_project()
        onboarding_detector = self.create_uptime_detector(
            project=project_2,
            uptime_subscription=self.create_uptime_subscription(url=make_unique_test_url()),
            mode=UptimeMonitorMode.AUTO_DETECTED_ONBOARDING,
        )
        for _ in range(10):
            add_base_url_to_rank(self.project, url)

        with mock.patch(
            "sentry.uptime.autodetect.tasks.check_url_robots_txt", return_value=True
        ) as mock_check_url_robots_txt:
            process_organization_url_ranking(self.organization.id)
            mock_check_url_robots_txt.assert_not_called()

        assert not is_url_auto_monitored_for_project(self.project, url)
        assert list(
            Detector.objects.filter(
                project__organization=self.organization,
                config__mode=UptimeMonitorMode.AUTO_DETECTED_ONBOARDING.value,
            )
        ) == [onboarding_detector]


@freeze_time()
class ProcessProjectUrlRankingTest(UptimeTestCase):
    def test(self) -> None:
        # TODO: Better testing for this function when we implement things that happen on success
        url_1 = make_unique_test_url()
        url_2 = make_unique_test_url()
        add_base_url_to_rank(self.project, url_2)
        add_base_url_to_rank(self.project, url_1)
        add_base_url_to_rank(self.project, url_1)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.process_candidate_url",
            return_value=False,
        ) as mock_process_candidate_url:
            assert not process_project_url_ranking(self.project, 5)
            mock_process_candidate_url.assert_has_calls(
                [
                    call(self.project, 5, url_1, 2),
                    call(self.project, 5, url_2, 1),
                ]
            )

    def test_should_not_detect(self) -> None:
        self.project.update_option("sentry:uptime_autodetection", False)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_candidate_urls_for_project"
        ) as mock_get_candidate_urls_for_project:
            assert not process_project_url_ranking(self.project, 5)
            mock_get_candidate_urls_for_project.assert_not_called()


@freeze_time()
class ProcessCandidateUrlTest(UptimeTestCase):
    @pytest.fixture(autouse=True)
    def mock_robots_txt_not_found(self) -> Generator[None]:
        # The generated test domains don't exist, so give them no robots.txt
        # rather than letting the fetch go out to the network.
        with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
            rsps.add(
                responses.GET, re.compile(r"https://sentry-[0-9a-f]{8}\.io/robots\.txt"), status=404
            )
            yield

    @with_feature("organizations:uptime")
    def test_succeeds_new(self) -> None:
        url = make_unique_test_url()
        assert not is_url_auto_monitored_for_project(self.project, url)
        assert process_candidate_url(self.project, 100, url, 50)
        assert is_url_auto_monitored_for_project(self.project, url)
        # Autodetection is only turned off once the onboarding monitor graduates
        assert self.project.get_option("sentry:uptime_autodetection") is None
        assert self.organization.get_option("sentry:uptime_autodetection") is None

    def test_succeeds_new_no_option(self) -> None:
        url = make_unique_test_url()
        with (
            self.options({"uptime.automatic-subscription-creation": False}),
            mock.patch(
                "sentry.uptime.autodetect.tasks.monitor_url_for_project"
            ) as mock_monitor_url_for_project,
        ):
            assert process_candidate_url(self.project, 100, url, 50)
            mock_monitor_url_for_project.assert_not_called()
            assert self.project.get_option("sentry:uptime_autodetection") is None
            assert self.organization.get_option("sentry:uptime_autodetection") is None

        with (
            self.options({"uptime.automatic-subscription-creation": False}),
            self.feature("organizations:uptime"),
        ):
            assert process_candidate_url(self.project, 100, url, 50)
            mock_monitor_url_for_project.assert_not_called()

    @with_feature("organizations:uptime")
    def test_succeeds_existing_subscription_other_project(self) -> None:
        other_project = self.create_project()
        url = make_unique_test_url()
        uptime_subscription = self.create_uptime_subscription(url=url, interval_seconds=3600)
        self.create_uptime_detector(project=other_project, uptime_subscription=uptime_subscription)
        assert not is_url_auto_monitored_for_project(self.project, url)
        assert process_candidate_url(self.project, 100, url, 50)
        assert is_url_auto_monitored_for_project(self.project, url)
        # Autodetection is only turned off once the onboarding monitor graduates
        assert self.project.get_option("sentry:uptime_autodetection") is None
        assert self.organization.get_option("sentry:uptime_autodetection") is None

    @with_feature("organizations:uptime")
    def test_succeeds_existing_subscription_this_project(self) -> None:
        url = make_unique_test_url()
        assert process_candidate_url(self.project, 100, url, 50)
        detector = get_auto_monitored_detectors_for_project(self.project)[0]
        assert process_candidate_url(self.project, 100, url, 50)
        new_detector = get_auto_monitored_detectors_for_project(self.project)[0]
        assert detector.id == new_detector.id
        assert self.project.get_option("sentry:uptime_autodetection") is None
        assert self.organization.get_option("sentry:uptime_autodetection") is None

    def test_below_thresholds(self) -> None:
        url = make_unique_test_url()
        assert not process_candidate_url(self.project, 500, url, 1)
        assert not process_candidate_url(self.project, 500, url, 10)

    def test_failed_url(self) -> None:
        url = make_unique_test_url()
        set_failed_url(url)
        assert not process_candidate_url(self.project, 100, url, 50)

    def test_failed_robots_txt(self) -> None:
        url = make_unique_test_url()
        test_robot_parser = RobotFileParser()
        robots_txt = ["User-agent: *", "Disallow: /"]
        test_robot_parser.parse(robots_txt)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_robots_txt_parser",
            return_value=test_robot_parser,
        ):
            assert not process_candidate_url(self.project, 100, url, 50)
        assert is_failed_url(url)

    def test_failed_robots_txt_user_agent(self) -> None:
        url = make_unique_test_url()
        test_robot_parser = RobotFileParser()
        robots_txt = ["User-agent: SentryUptimeBot", "Disallow: /"]
        test_robot_parser.parse(robots_txt)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_robots_txt_parser",
            return_value=test_robot_parser,
        ):
            assert not process_candidate_url(self.project, 100, url, 50)
        assert is_failed_url(url)

    def test_succeeded_robots_txt(self) -> None:
        url = make_unique_test_url()
        test_robot_parser = RobotFileParser()
        robots_txt = ["User-agent: *", "Allow: /", "Disallow: /no-robos"]
        test_robot_parser.parse(robots_txt)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_robots_txt_parser",
            return_value=test_robot_parser,
        ):
            assert process_candidate_url(self.project, 100, url, 50)

    def test_no_robots_txt(self) -> None:
        # Supplying no robots txt should allow all urls
        url = make_unique_test_url()
        test_robot_parser = RobotFileParser()
        robots_txt: list[str] = []
        test_robot_parser.parse(robots_txt)
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_robots_txt_parser",
            return_value=test_robot_parser,
        ):
            assert process_candidate_url(self.project, 100, url, 50)

    def test_error_robots_txt(self) -> None:
        # Supplying no robots txt should allow all urls
        url = make_unique_test_url()
        with mock.patch(
            "sentry.uptime.autodetect.tasks.get_robots_txt_parser",
            side_effect=Exception("Robots.txt fetch failed"),
        ):
            assert process_candidate_url(self.project, 100, url, 50)


class TestFailedUrl(UptimeTestCase):
    def test(self) -> None:
        url = make_unique_test_url()
        assert not is_failed_url(url)
        set_failed_url(url)
        assert is_failed_url(url)
        assert not is_failed_url(make_unique_test_url())


class TestCheckUrlRobotsTxt(UptimeTestCase):
    @override_blocklist("127.0.0.0/8")
    def test_loopback_blocked(self) -> None:
        assert check_url_robots_txt("http://127.0.0.1/page") is False

    @override_blocklist("10.0.0.0/8")
    def test_private_10_network_blocked(self) -> None:
        assert check_url_robots_txt("http://10.0.0.1/page") is False

    @override_blocklist("172.16.0.0/12")
    def test_private_172_network_blocked(self) -> None:
        assert check_url_robots_txt("http://172.16.0.1/page") is False

    @override_blocklist("192.168.0.0/16")
    def test_private_192_168_network_blocked(self) -> None:
        assert check_url_robots_txt("http://192.168.1.1/page") is False

    def test_public_robots_txt_allowed(self) -> None:
        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.text = "User-agent: *\nAllow: /"
        with mock.patch(
            "sentry.uptime.autodetect.tasks.safe_urlopen",
            return_value=mock_response,
        ):
            assert check_url_robots_txt("https://example.com/page") is True

    def test_public_robots_txt_disallowed(self) -> None:
        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.text = "User-agent: *\nDisallow: /"
        with mock.patch(
            "sentry.uptime.autodetect.tasks.safe_urlopen",
            return_value=mock_response,
        ):
            assert check_url_robots_txt("https://example.com/page") is False


class TestGetRobotsTxtParser(UptimeTestCase):
    def test_401_treated_as_disallow_all(self) -> None:
        mock_response = mock.Mock()
        mock_response.status_code = 401
        with mock.patch(
            "sentry.uptime.autodetect.tasks.safe_urlopen",
            return_value=mock_response,
        ):
            parser = get_robots_txt_parser("https://example.com/page")
            assert parser.can_fetch("SentryUptimeBot", "https://example.com/page") is False

    def test_403_treated_as_disallow_all(self) -> None:
        mock_response = mock.Mock()
        mock_response.status_code = 403
        with mock.patch(
            "sentry.uptime.autodetect.tasks.safe_urlopen",
            return_value=mock_response,
        ):
            parser = get_robots_txt_parser("https://example.com/page")
            assert parser.can_fetch("SentryUptimeBot", "https://example.com/page") is False

    def test_404_treated_as_allow_all(self) -> None:
        mock_response = mock.Mock()
        mock_response.status_code = 404
        with mock.patch(
            "sentry.uptime.autodetect.tasks.safe_urlopen",
            return_value=mock_response,
        ):
            parser = get_robots_txt_parser("https://example.com/page")
            assert parser.can_fetch("SentryUptimeBot", "https://example.com/page") is True


class TestMonitorUrlForProject(UptimeTestCase):
    def test(self) -> None:
        url = make_unique_test_url()
        assert not is_url_auto_monitored_for_project(self.project, url)
        detector = monitor_url_for_project(self.project, url)
        assert is_url_auto_monitored_for_project(self.project, url)
        assert detector.name == f"Uptime Monitoring for {url}"
        uptime_subscription = get_uptime_subscription(detector)
        assert uptime_subscription.assertion == DEFAULT_2XX_STATUS_ASSERTION

    def test_existing(self) -> None:
        url = make_unique_test_url()
        with self.tasks():
            detector_1 = monitor_url_for_project(self.project, url)
        assert is_url_auto_monitored_for_project(self.project, url)
        assert detector_1.name == f"Uptime Monitoring for {url}"

        url_2 = make_unique_test_url()
        with self.tasks():
            detector_2 = monitor_url_for_project(self.project, url_2)
        # Execute scheduled deletions to ensure the first detector is cleaned
        # up when re-detecting
        with self.tasks():
            run_scheduled_deletions()
        assert not is_url_auto_monitored_for_project(self.project, url)
        assert is_url_auto_monitored_for_project(self.project, url_2)
        assert detector_2.name == f"Uptime Monitoring for {url_2}"

    def test_manual_existing(self) -> None:
        manual_url = make_unique_test_url()
        self.create_uptime_detector(
            uptime_subscription=self.create_uptime_subscription(url=manual_url),
            mode=UptimeMonitorMode.MANUAL,
        )
        url = make_unique_test_url()
        monitor_url_for_project(self.project, url)
        assert is_url_auto_monitored_for_project(self.project, url)
        detectors = Detector.objects.filter(
            project=self.project,
            config__mode=UptimeMonitorMode.MANUAL.value,
        )
        assert detectors.exists()
        assert any(get_uptime_subscription(detector).url == manual_url for detector in detectors)
