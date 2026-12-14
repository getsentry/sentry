from sentry.monitors.utils import ensure_cron_detector
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OrganizationMonitorDetectorIndexGetTest(APITestCase):
    endpoint = "sentry-api-0-organization-monitor-detector-index"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.monitor = self.create_monitor(project=self.project)
        detector = ensure_cron_detector(self.monitor)
        assert detector is not None
        self.detector = detector

    def test_returns_detector_by_project_slug(self) -> None:
        response = self.get_success_response(
            self.organization.slug, project=self.project.slug, monitor_slug=self.monitor.slug
        )
        assert response.data == {
            "detectorId": str(self.detector.id),
            "monitorSlug": self.monitor.slug,
            "projectSlug": self.project.slug,
        }

    def test_returns_detector_by_project_id(self) -> None:
        response = self.get_success_response(
            self.organization.slug, project=str(self.project.id), monitor_slug=self.monitor.slug
        )
        assert response.data["detectorId"] == str(self.detector.id)

    def test_monitor_without_detector(self) -> None:
        monitor = self.create_monitor(project=self.project)
        self.get_error_response(
            self.organization.slug,
            project=self.project.slug,
            monitor_slug=monitor.slug,
            status_code=404,
        )

    def test_unknown_monitor_slug(self) -> None:
        self.get_error_response(
            self.organization.slug,
            project=self.project.slug,
            monitor_slug="does-not-exist",
            status_code=404,
        )

    def test_monitor_in_another_project(self) -> None:
        other_project = self.create_project(organization=self.organization)
        self.get_error_response(
            self.organization.slug,
            project=other_project.slug,
            monitor_slug=self.monitor.slug,
            status_code=404,
        )

    def test_unknown_project(self) -> None:
        self.get_error_response(
            self.organization.slug,
            project="does-not-exist",
            monitor_slug=self.monitor.slug,
            status_code=404,
        )

    def test_missing_params(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400)
        self.get_error_response(self.organization.slug, project=self.project.slug, status_code=400)
        self.get_error_response(
            self.organization.slug, monitor_slug=self.monitor.slug, status_code=400
        )

    def test_monitor_in_another_organization(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_monitor = self.create_monitor(organization=other_org, project=other_project)
        ensure_cron_detector(other_monitor)

        self.get_error_response(
            self.organization.slug,
            project=other_project.slug,
            monitor_slug=other_monitor.slug,
            status_code=404,
        )
        self.get_error_response(
            self.organization.slug,
            project=str(other_project.id),
            monitor_slug=other_monitor.slug,
            status_code=404,
        )

    def test_requires_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user(is_superuser=False)
        self.create_member(user=member, organization=self.organization, role="member", teams=[])
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            project=self.project.slug,
            monitor_slug=self.monitor.slug,
            status_code=404,
        )

        self.create_team_membership(team=self.team, user=member)
        response = self.get_success_response(
            self.organization.slug, project=self.project.slug, monitor_slug=self.monitor.slug
        )
        assert response.data["detectorId"] == str(self.detector.id)
