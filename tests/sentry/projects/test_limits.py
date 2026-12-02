from sentry.constants import ObjectStatus
from sentry.projects.limits import check_project_limit_error, get_max_projects
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options

TIER_LIMITS = {
    "projects.max_per_org.default": 1,
    "projects.max_per_org.large": 2,
    "projects.max_per_org.xlarge": 3,
}


class GetMaxProjectsTest(TestCase):
    @override_options(TIER_LIMITS)
    def test_default(self) -> None:
        assert get_max_projects(self.organization) == 1

    @override_options(TIER_LIMITS)
    @with_feature("organizations:projects-limit-large")
    def test_large(self) -> None:
        assert get_max_projects(self.organization) == 2

    @override_options(TIER_LIMITS)
    @with_feature(["organizations:projects-limit-large", "organizations:projects-limit-xlarge"])
    def test_xlarge_wins_over_large(self) -> None:
        assert get_max_projects(self.organization) == 3


class CheckProjectLimitErrorTest(TestCase):
    def test_no_limit_by_default(self) -> None:
        self.create_project(organization=self.organization)
        assert check_project_limit_error(self.organization) is None

    @override_options({"projects.max_per_org.default": 2})
    def test_under_limit(self) -> None:
        self.create_project(organization=self.organization)
        assert check_project_limit_error(self.organization) is None

    @override_options({"projects.max_per_org.default": 2})
    def test_at_limit(self) -> None:
        self.create_project(organization=self.organization)
        self.create_project(organization=self.organization)
        assert (
            check_project_limit_error(self.organization)
            == "You may not exceed 2 projects per organization."
        )

    @override_options({"projects.max_per_org.default": 2})
    def test_ignores_inactive_projects(self) -> None:
        self.create_project(organization=self.organization)
        self.create_project(organization=self.organization, status=ObjectStatus.PENDING_DELETION)
        assert check_project_limit_error(self.organization) is None
