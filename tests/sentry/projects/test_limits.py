from sentry.constants import ObjectStatus
from sentry.projects.limits import get_max_projects, get_project_limit_error
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options

TIER_LIMITS = {
    "projects.max_per_org.default": 1,
    "projects.max_per_org.team": 2,
    "projects.max_per_org.business": 3,
    "projects.max_per_org.enterprise": 4,
    "projects.max_per_org.extended": 5,
}


class GetMaxProjectsTest(TestCase):
    @override_options(TIER_LIMITS)
    def test_default(self) -> None:
        assert get_max_projects(self.organization) == 1

    @override_options(TIER_LIMITS)
    @with_feature("organizations:projects-limit-team")
    def test_team(self) -> None:
        assert get_max_projects(self.organization) == 2

    @override_options(TIER_LIMITS)
    @with_feature(["organizations:projects-limit-team", "organizations:projects-limit-business"])
    def test_business_wins_over_team(self) -> None:
        assert get_max_projects(self.organization) == 3

    @override_options(TIER_LIMITS)
    @with_feature(
        [
            "organizations:projects-limit-team",
            "organizations:projects-limit-business",
            "organizations:projects-limit-enterprise",
        ]
    )
    def test_enterprise_wins_over_business(self) -> None:
        assert get_max_projects(self.organization) == 4

    @override_options(TIER_LIMITS)
    @with_feature(["organizations:projects-limit-enterprise", "organizations:more-projects"])
    def test_more_projects_wins_over_plan(self) -> None:
        assert get_max_projects(self.organization) == 5


class GetProjectLimitErrorTest(TestCase):
    def test_no_limit_by_default(self) -> None:
        self.create_project(organization=self.organization)
        assert get_project_limit_error(self.organization) is None

    @override_options({"projects.max_per_org.default": 2})
    def test_under_limit(self) -> None:
        self.create_project(organization=self.organization)
        assert get_project_limit_error(self.organization) is None

    @override_options({"projects.max_per_org.default": 2})
    def test_at_limit(self) -> None:
        self.create_project(organization=self.organization)
        self.create_project(organization=self.organization)
        assert (
            get_project_limit_error(self.organization)
            == "You may not exceed 2 projects per organization."
        )

    @override_options({"projects.max_per_org.default": 2})
    def test_ignores_inactive_projects(self) -> None:
        self.create_project(organization=self.organization)
        self.create_project(organization=self.organization, status=ObjectStatus.PENDING_DELETION)
        assert get_project_limit_error(self.organization) is None
