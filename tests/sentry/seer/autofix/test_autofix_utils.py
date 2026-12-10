from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from django.test import override_settings

from sentry.constants import (
    SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT,
    DataCategory,
    ObjectStatus,
)
from sentry.models.group import Group
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.seer.autofix.constants import (
    AutofixAutomationTuningSettings,
    AutofixStatus,
    CodingAgentStatus,
)
from sentry.seer.autofix.trigger import is_issue_eligible_for_seer_automation
from sentry.seer.autofix.utils import (
    MAX_SEER_REPOS_PER_PROJECT,
    SEAT_BASED_STOPPING_POINTS,
    USAGE_BASED_STOPPING_POINTS,
    AgenticTriageCohort,
    AutofixState,
    AutofixStoppingPoint,
    AutomationCodingAgent,
    CodingAgentProviderType,
    add_seer_project_repos,
    bulk_read_preferences_from_sentry_db,
    clear_preference_automation_handoff,
    deduplicate_repositories,
    extract_api_error_message,
    get_agentic_triage_cohort,
    get_event_matched_project_repo_ids,
    get_org_default_seer_automation_handoff,
    get_repo_url_path,
    get_token_based_billing_project_repos,
    get_valid_automated_run_stopping_points,
    has_project_connected_repos,
    is_free_cohort_org,
    is_seer_seat_based_tier_enabled,
    is_seer_seat_or_token_billed_enabled,
    read_preference_from_sentry_db,
    replace_all_seer_project_repos,
    update_seer_project_settings,
    write_preference_to_sentry_db,
)
from sentry.seer.models import (
    AutofixHandoffPoint,
    BranchOverride,
    SeerAutomationHandoffConfiguration,
    SeerCodeMapping,
    SeerProjectPreference,
    SeerRepoDefinition,
)
from sentry.seer.models.project_repository import (
    SeerProjectRepository,
    SeerProjectRepositoryBranchOverride,
)
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.utils.cache import cache


class TestGetRepoUrlPath(TestCase):
    def test_github_returns_name_unchanged(self) -> None:
        repo = self.create_repo(
            project=self.project, name="getsentry/sentry", provider="integrations:github"
        )
        assert get_repo_url_path(repo) == "getsentry/sentry"

    def test_gitlab_returns_path_with_namespace(self) -> None:
        repo = self.create_repo(
            project=self.project, name="My Group / My Project", provider="integrations:gitlab"
        )
        repo.config = {"path": "my-group/my-project"}
        assert get_repo_url_path(repo) == "my-group/my-project"

    def test_gitlab_missing_path_raises(self) -> None:
        repo = self.create_repo(
            project=self.project, name="My Group / My Project", provider="integrations:gitlab"
        )
        # repo.config defaults to {} (no "path"), which should never happen for a
        # real GitLab repo — fail loudly instead of returning the display name.
        with pytest.raises(ValueError):
            get_repo_url_path(repo)


class TestAutofixStateParsing(TestCase):
    def test_autofix_state_validate_parses_nested_structures(self) -> None:
        state_data = {
            "run_id": 1,
            "request": {
                "project_id": 42,
                "organization_id": 123,
                "issue": {"id": 999, "title": "Something broke"},
                "repos": [
                    {
                        "provider": "github",
                        "owner": "getsentry",
                        "name": "sentry",
                        "external_id": "123",
                    }
                ],
            },
            "updated_at": "2025-08-25T12:34:56.000Z",
            "status": "PROCESSING",
            "codebases": {
                "123": {
                    "repo_external_id": "123",
                    "file_changes": [],
                    "is_readable": True,
                    "is_writeable": False,
                }
            },
            "steps": [{"key": "root_cause_analysis", "id": "rca"}],
            "coding_agents": {
                "agent-1": {
                    "id": "agent-1",
                    "status": "completed",
                    "name": "Autofixer",
                    "provider": "cursor_background_agent",
                    "started_at": "2025-08-25T12:00:00.000Z",
                    "results": [],
                }
            },
        }

        state = AutofixState.validate(state_data)

        # Check that stuff is parsed
        assert state.run_id == 1
        assert state.status == AutofixStatus.PROCESSING

        codebase = state.codebases["123"]
        assert codebase.repo_external_id == "123"

        # Top-level coding_agents map is parsed with enum status
        assert state.coding_agents["agent-1"].status == CodingAgentStatus.COMPLETED


@override_settings(SENTRY_SELF_HOSTED=False)
class TestIsIssueEligibleForSeerAutomation(TestCase):
    """Test the is_issue_eligible_for_seer_automation function."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="test-org")
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    def test_returns_false_for_unsupported_issue_categories(self) -> None:
        """Test returns False for unsupported issue categories like FEEDBACK."""
        from sentry.issues.grouptype import FeedbackGroup

        feedback_group = self.create_group(project=self.project, type=FeedbackGroup.type_id)

        assert is_issue_eligible_for_seer_automation(feedback_group) is False

    def test_returns_true_for_supported_issue_categories(self) -> None:
        """Test returns True for supported issue categories when all conditions are met."""
        with patch("sentry.quotas.backend.check_seer_quota") as mock_budget:
            mock_budget.return_value = True
            self.project.update_option("sentry:seer_scanner_automation", True)

            # Test supported categories - using default error group
            result = is_issue_eligible_for_seer_automation(self.group)

            assert result is True

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_returns_false_when_self_hosted(self) -> None:
        """Test returns False when Seer is not available (self-hosted)."""
        result = is_issue_eligible_for_seer_automation(self.group)
        assert result is False

    def test_returns_false_when_ai_features_hidden(self) -> None:
        """Test returns False when sentry:hide_ai_features option is enabled."""
        self.organization.update_option("sentry:hide_ai_features", True)
        result = is_issue_eligible_for_seer_automation(self.group)
        assert result is False

    def test_returns_false_when_scanner_automation_disabled_and_not_always_trigger(self) -> None:
        """Test returns False when scanner automation is disabled and issue type doesn't always trigger."""
        self.project.update_option("sentry:seer_scanner_automation", False)
        result = is_issue_eligible_for_seer_automation(self.group)
        assert result is False

    @patch("sentry.quotas.backend.check_seer_quota")
    def test_returns_false_when_no_budget_available(self, mock_has_budget: MagicMock) -> None:
        """Test returns False when organization has no available budget for scanner."""
        self.project.update_option("sentry:seer_scanner_automation", True)
        mock_has_budget.return_value = False

        result = is_issue_eligible_for_seer_automation(self.group)

        assert result is False
        mock_has_budget.assert_called_once_with(
            org_id=self.organization.id, data_category=DataCategory.SEER_SCANNER
        )

    @patch("sentry.quotas.backend.check_seer_quota")
    def test_returns_true_when_all_conditions_met(self, mock_has_budget: MagicMock) -> None:
        """Test returns True when all eligibility conditions are met."""
        self.project.update_option("sentry:seer_scanner_automation", True)

        mock_has_budget.return_value = True

        result = is_issue_eligible_for_seer_automation(self.group)

        assert result is True
        mock_has_budget.assert_called_once_with(
            org_id=self.organization.id, data_category=DataCategory.SEER_SCANNER
        )

    @patch("sentry.quotas.backend.check_seer_quota")
    def test_returns_true_when_issue_type_always_triggers(
        self,
        mock_has_budget: MagicMock,
    ) -> None:
        """Test returns True when issue type has always_trigger_seer_automation even if scanner automation is disabled."""
        # Disable scanner automation
        self.project.update_option("sentry:seer_scanner_automation", False)

        mock_has_budget.return_value = True

        # Mock the group's issue_type to always trigger
        with patch.object(self.group.issue_type, "always_trigger_seer_automation", True):
            result = is_issue_eligible_for_seer_automation(self.group)

            assert result is True


class TestIsSeerSeatBasedTierEnabled(TestCase):
    """Test the is_seer_seat_based_tier_enabled function."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="test-org")

    def tearDown(self) -> None:
        super().tearDown()
        cache.delete(f"seer:seat-based-tier:{self.organization.id}")

    @patch("sentry.seer.autofix.utils.features.has")
    def test_returns_true_when_seat_based_seer_enabled(self, mock_features_has: MagicMock) -> None:
        """Test returns True when seat-based-seer-enabled feature flag is enabled and caches the result."""

        def features_side_effect(flag: str, org: Organization) -> bool:
            if flag == "organizations:seat-based-seer-enabled":
                return True
            return False

        mock_features_has.side_effect = features_side_effect

        result = is_seer_seat_based_tier_enabled(self.organization)
        assert result is True

        # Verify it was cached
        cache_key = f"seer:seat-based-tier:{self.organization.id}"
        assert cache.get(cache_key) is True

    def test_returns_false_when_no_flags_enabled(self) -> None:
        """Test returns False when neither feature flag is enabled and caches the result."""
        result = is_seer_seat_based_tier_enabled(self.organization)
        assert result is False

        # Verify False was cached
        cache_key = f"seer:seat-based-tier:{self.organization.id}"
        assert cache.get(cache_key) is False

    def test_returns_cached_value(self) -> None:
        """Test returns cached value without checking feature flags."""
        cache_key = f"seer:seat-based-tier:{self.organization.id}"
        cache.set(cache_key, True, timeout=60)

        # Even without feature flags enabled, should return cached True
        result = is_seer_seat_based_tier_enabled(self.organization)
        assert result is True


class TestIsSeerSeatOrTokenBilled(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="test-org")

    def tearDown(self) -> None:
        super().tearDown()
        cache.delete(f"seer:seat-based-tier:{self.organization.id}")

    @with_feature("organizations:seat-based-seer-enabled")
    def test_seat_based(self) -> None:
        assert is_seer_seat_or_token_billed_enabled(self.organization) is True
        assert get_valid_automated_run_stopping_points(self.organization) == (
            SEAT_BASED_STOPPING_POINTS
        )

    @with_feature("organizations:token-billed-seer-enabled")
    def test_token_billed(self) -> None:
        assert is_seer_seat_or_token_billed_enabled(self.organization) is True
        assert get_valid_automated_run_stopping_points(self.organization) == (
            SEAT_BASED_STOPPING_POINTS
        )

    def test_legacy(self) -> None:
        assert is_seer_seat_or_token_billed_enabled(self.organization) is False
        assert get_valid_automated_run_stopping_points(self.organization) == (
            USAGE_BASED_STOPPING_POINTS
        )


class TestIsFreeCohortOrg(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="test-org")
        self.organization.update_option("agentic-triage-free-cohort", True)

    def tearDown(self) -> None:
        super().tearDown()
        cache.delete(f"seer:seat-based-tier:{self.organization.id}")

    def test_legacy(self) -> None:
        assert is_free_cohort_org(self.organization) is True

    @with_feature("organizations:seat-based-seer-enabled")
    def test_seat_based(self) -> None:
        assert is_free_cohort_org(self.organization) is False

    @with_feature("organizations:token-billed-seer-enabled")
    def test_token_billed(self) -> None:
        assert is_free_cohort_org(self.organization) is False


class TestGetAgenticTriageCohort(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="test-org")

    def _set_cohort(self, value: str) -> None:
        self.organization.update_option("sentry:agentic-triage-cohort", value)

    def test_missing_option(self) -> None:
        assert get_agentic_triage_cohort(self.organization) is None

    def test_invalid_option(self) -> None:
        self._set_cohort("enterprise")
        assert get_agentic_triage_cohort(self.organization) is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_token_billed_cohorts(self) -> None:
        for cohort in AgenticTriageCohort:
            self._set_cohort(cohort.value)
            assert get_agentic_triage_cohort(self.organization) is cohort

    def test_legacy_and_seat_need_token_billing(self) -> None:
        for cohort in ("legacy", "seat"):
            self._set_cohort(cohort)
            assert get_agentic_triage_cohort(self.organization) is None

    def test_free_without_token_billing(self) -> None:
        self._set_cohort("free")
        assert get_agentic_triage_cohort(self.organization) is AgenticTriageCohort.FREE

    @with_feature("organizations:agentic-triage-free-cohort-killswitch")
    def test_free_killswitch(self) -> None:
        self._set_cohort("free")
        assert get_agentic_triage_cohort(self.organization) is None


class HasProjectConnectedReposBaseTest(TestCase):
    """Test the has_project_connected_repos function."""

    __test__ = False

    def setUp(self) -> None:
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )

    def test_returns_true_when_repos_exist(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/repo",
        )
        self.create_seer_project_repository(project=self.project, repository=repo)

        assert has_project_connected_repos(self.organization, self.project) is True

    def test_returns_false_when_no_repos(self) -> None:
        assert has_project_connected_repos(self.organization, self.project) is False

    def test_returns_false_when_only_inactive_repos(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/repo",
        )
        repo.status = ObjectStatus.DISABLED
        repo.save()
        self.create_seer_project_repository(project=self.project, repository=repo)

        assert has_project_connected_repos(self.organization, self.project) is False

    def test_returns_true_when_at_least_one_active_repo(self) -> None:
        disabled_repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/disabled",
        )
        disabled_repo.status = ObjectStatus.DISABLED
        disabled_repo.save()
        active_repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="456",
            name="owner/active",
        )
        self.create_seer_project_repository(project=self.project, repository=disabled_repo)
        self.create_seer_project_repository(project=self.project, repository=active_repo)

        assert has_project_connected_repos(self.organization, self.project) is True

    def test_returns_true_via_project_repository_fk(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="789",
            name="owner/fk-repo",
        )
        pr = ProjectRepository.objects.create(project=self.project, repository=repo)
        SeerProjectRepository.objects.create(
            project_repository=pr,
        )

        assert has_project_connected_repos(self.organization, self.project) is True


class TestHasProjectConnectedReposSeatBasedBilling(HasProjectConnectedReposBaseTest):
    __test__ = True

    def test_returns_false_when_repo_has_no_seer_config(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/repo",
        )
        self.create_project_repository(project=self.project, repository=repo)

        assert has_project_connected_repos(self.organization, self.project) is False


@with_feature("organizations:token-billed-seer-enabled")
class TestHasProjectConnectedReposTokenBasedBilling(HasProjectConnectedReposBaseTest):
    __test__ = True

    def test_returns_true_when_repo_has_no_seer_config(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/repo",
        )
        self.create_project_repository(project=self.project, repository=repo)

        assert has_project_connected_repos(self.organization, self.project) is True

    def test_returns_false_when_project_inactive(self) -> None:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
            name="owner/repo",
        )
        self.create_project_repository(project=self.project, repository=repo)
        self.project.update(status=ObjectStatus.PENDING_DELETION)

        assert has_project_connected_repos(self.organization, self.project) is False


class TestDeduplicateRepositories(TestCase):
    def test_keys_by_provider_and_external_id(self) -> None:
        repositories: list[dict[str, Any]] = [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": None,
            },
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": 42,
            },
        ]

        result = deduplicate_repositories(repositories)

        assert result == [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": None,
            }
        ]

    def test_also_keys_by_org_id(self) -> None:
        repositories: list[dict[str, Any]] = [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": None,
            },
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": 42,
            },
        ]

        result = deduplicate_repositories(repositories, key_by_org_id=True)

        assert result == [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": None,
            },
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
                "organization_id": 42,
            },
        ]

    def test_normalizes_provider_alias_in_key(self) -> None:
        repositories: list[dict[str, Any]] = [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
            },
            {
                "provider": "integrations:github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
            },
        ]

        result = deduplicate_repositories(repositories)

        assert result == [
            {
                "provider": "github",
                "owner": "test-org",
                "name": "test-repo",
                "external_id": "ext123",
            }
        ]


class TestWritePreferencesToSentryDb(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="ext123",
            name="test-org/test-repo",
        )

    def test_writes_project_options(self) -> None:
        preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[],
            automated_run_stopping_point="open_pr",
            automation_handoff=SeerAutomationHandoffConfiguration(
                handoff_point="root_cause",
                target="cursor_background_agent",
                integration_id=42,
                auto_create_pr=True,
            ),
        )

        write_preference_to_sentry_db(preference)

        assert self.project.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        assert self.project.get_option("sentry:seer_automation_handoff_point") == "root_cause"
        assert (
            self.project.get_option("sentry:seer_automation_handoff_target")
            == "cursor_background_agent"
        )
        assert self.project.get_option("sentry:seer_automation_handoff_integration_id") == 42
        assert self.project.get_option("sentry:seer_automation_handoff_auto_create_pr") is True
        assert (
            SeerProjectRepository.objects.filter(project_repository__project=self.project).count()
            == 0
        )

    def test_deletes_project_options_when_defaults(self) -> None:
        preference = SeerProjectPreference(
            organization_id=self.organization.id, project_id=self.project.id, repositories=[]
        )

        write_preference_to_sentry_db(preference)

        assert self.project.get_option("sentry:seer_automated_run_stopping_point") == "code_changes"
        assert self.project.get_option("sentry:seer_automation_handoff_point") is None
        assert self.project.get_option("sentry:seer_automation_handoff_target") is None
        assert self.project.get_option("sentry:seer_automation_handoff_integration_id") is None
        assert self.project.get_option("sentry:seer_automation_handoff_auto_create_pr") is False

    def test_creates_seer_project_repository_with_branch_overrides(self) -> None:
        preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=self.repo.id,
                    provider="github",
                    owner="test-org",
                    name="test-repo",
                    external_id="ext123",
                    branch_name="develop",
                    instructions="Use conventional commits",
                    branch_overrides=[
                        BranchOverride(
                            tag_name="environment",
                            tag_value="production",
                            branch_name="main",
                        ),
                        BranchOverride(
                            tag_name="environment",
                            tag_value="staging",
                            branch_name="staging",
                        ),
                    ],
                ),
            ],
        )

        write_preference_to_sentry_db(preference)

        seer_repo = SeerProjectRepository.objects.get(project_repository__project=self.project)
        assert seer_repo.project_repository.repository_id == self.repo.id
        assert seer_repo.branch_name == "develop"
        assert seer_repo.instructions == "Use conventional commits"
        assert seer_repo.project_repository is not None
        assert ProjectRepository.objects.filter(project=self.project, repository=self.repo).exists()

        overrides = SeerProjectRepositoryBranchOverride.objects.filter(
            seer_project_repository=seer_repo
        ).order_by("tag_value")
        assert len(overrides) == 2
        assert overrides[0].tag_name == "environment"
        assert overrides[0].tag_value == "production"
        assert overrides[0].branch_name == "main"
        assert overrides[1].tag_name == "environment"
        assert overrides[1].tag_value == "staging"
        assert overrides[1].branch_name == "staging"

    def test_replaces_existing_preference_on_write(self) -> None:
        preference_to_replace = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=self.repo.id,
                    provider="github",
                    owner="test-org",
                    name="test-repo",
                    external_id="ext123",
                    branch_overrides=[
                        BranchOverride(
                            tag_name="environment",
                            tag_value="production",
                            branch_name="main",
                        ),
                    ],
                ),
            ],
        )
        write_preference_to_sentry_db(preference_to_replace)

        assert (
            SeerProjectRepository.objects.filter(project_repository__project=self.project).count()
            == 1
        )
        assert (
            SeerProjectRepositoryBranchOverride.objects.filter(
                seer_project_repository__project_repository__project=self.project
            ).count()
            == 1
        )

        # Replace with a different repo, no overrides
        repo2 = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="ext456",
            name="test-org/other-repo",
        )
        new_preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=repo2.id,
                    provider="github",
                    owner="test-org",
                    name="other-repo",
                    external_id="ext456",
                ),
            ],
        )
        write_preference_to_sentry_db(new_preference)

        repos = SeerProjectRepository.objects.filter(project_repository__project=self.project)
        assert len(repos) == 1
        assert repos[0].project_repository.repository_id == repo2.id
        assert (
            SeerProjectRepositoryBranchOverride.objects.filter(
                seer_project_repository__project_repository__project=self.project
            ).count()
            == 0
        )

    def test_multiple_repos_for_one_project(self) -> None:
        repo2 = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="ext456",
            name="test-org/other-repo",
        )

        preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=self.repo.id,
                    provider="github",
                    owner="test-org",
                    name="test-repo",
                    external_id="ext123",
                    branch_name="develop",
                ),
                SeerRepoDefinition(
                    repository_id=repo2.id,
                    provider="github",
                    owner="test-org",
                    name="other-repo",
                    external_id="ext456",
                    instructions="Deploy carefully",
                ),
            ],
        )

        write_preference_to_sentry_db(preference)

        repos = SeerProjectRepository.objects.filter(
            project_repository__project=self.project
        ).order_by("project_repository__repository_id")
        assert len(repos) == 2
        assert repos[0].project_repository.repository_id == self.repo.id
        assert repos[0].branch_name == "develop"
        assert repos[1].project_repository.repository_id == repo2.id
        assert repos[1].instructions == "Deploy carefully"

    def test_preserves_existing_seer_project_repository_for_inactive_repo(self) -> None:
        """Test that SeerProjectRepository rows pointing at inactive repos
        don't get deleted when omitted from the payload."""
        disabled_repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="ext_disabled",
            name="test-org/disabled-repo",
        )
        disabled_repo.status = ObjectStatus.DISABLED
        disabled_repo.save()
        self.create_seer_project_repository(
            project=self.project,
            repository=disabled_repo,
            branch_name="branch-1",
            instructions="kept across writes",
        )

        new_preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=self.repo.id,
                    provider="github",
                    owner="test-org",
                    name="test-repo",
                    external_id="ext123",
                    branch_name="branch-2",
                ),
            ],
        )
        write_preference_to_sentry_db(new_preference)

        project_repos = SeerProjectRepository.objects.filter(
            project_repository__project=self.project
        ).order_by("project_repository__repository_id")
        assert len(project_repos) == 2
        project_repos_by_repo_id = {r.project_repository.repository_id: r for r in project_repos}
        assert project_repos_by_repo_id[disabled_repo.id].branch_name == "branch-1"
        assert project_repos_by_repo_id[disabled_repo.id].instructions == "kept across writes"
        assert project_repos_by_repo_id[self.repo.id].branch_name == "branch-2"

    def test_skips_new_seer_project_repository_for_inactive_repo(self) -> None:
        """If a repo is disabled and its ID appears in the payload, any
        existing SeerProjectRepository for that repo should be preserved
        and no new row should be created."""
        self.create_seer_project_repository(
            project=self.project,
            repository=self.repo,
            branch_name="original",
            instructions="original instructions",
        )
        self.repo.status = ObjectStatus.DISABLED
        self.repo.save()

        new_preference = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.project.id,
            repositories=[
                SeerRepoDefinition(
                    repository_id=self.repo.id,
                    provider="github",
                    owner="test-org",
                    name="test-repo",
                    external_id="ext123",
                    branch_name="should-be-ignored",
                ),
            ],
        )
        write_preference_to_sentry_db(new_preference)

        repos = list(SeerProjectRepository.objects.filter(project_repository__project=self.project))
        assert len(repos) == 1
        assert repos[0].project_repository.repository_id == self.repo.id
        assert repos[0].branch_name == "original"
        assert repos[0].instructions == "original instructions"


class TestClearPreferenceAutomationHandoff(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="ext123",
            name="test-org/test-repo",
        )

    def _assert_handoff_options_cleared(self) -> None:
        assert self.project.get_option("sentry:seer_automation_handoff_point") is None
        assert self.project.get_option("sentry:seer_automation_handoff_target") is None
        assert self.project.get_option("sentry:seer_automation_handoff_integration_id") is None

    def test_clears_handoff_options(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)

        clear_preference_automation_handoff(self.project)

        self._assert_handoff_options_cleared()

    def test_preserves_auto_create_pr(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)
        self.project.update_option("sentry:seer_automation_handoff_auto_create_pr", True)

        clear_preference_automation_handoff(self.project)

        self._assert_handoff_options_cleared()
        assert self.project.get_option("sentry:seer_automation_handoff_auto_create_pr") is True

    def test_preserves_unrelated_preference_fields(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)
        self.project.update_option("sentry:seer_automation_handoff_auto_create_pr", True)
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project.update_option("sentry:autofix_automation_tuning", "high")
        self.create_seer_project_repository(
            project=self.project,
            repository_id=self.repo.id,
            branch_name="develop",
            instructions="Use conventional commits",
        )

        clear_preference_automation_handoff(self.project)

        self._assert_handoff_options_cleared()
        assert self.project.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        assert self.project.get_option("sentry:autofix_automation_tuning") == "high"

        seer_repo = SeerProjectRepository.objects.get(project_repository__project=self.project)
        assert seer_repo.project_repository.repository_id == self.repo.id
        assert seer_repo.branch_name == "develop"
        assert seer_repo.instructions == "Use conventional commits"

    def test_preserves_no_handoff(self) -> None:
        clear_preference_automation_handoff(self.project)

        self._assert_handoff_options_cleared()

    def test_clears_partial_handoff(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)

        clear_preference_automation_handoff(self.project)

        self._assert_handoff_options_cleared()


class TestGetTokenBasedBillingProjectRepos(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )

    def _create_project_repo(
        self,
        name: str,
        project: Project | None = None,
        provider: str = "integrations:github",
        has_integration: bool = True,
        has_external_id: bool = True,
    ) -> ProjectRepository:
        project = project or self.project
        repo = self.create_repo(
            project=project,
            name=name,
            provider=provider,
            integration_id=self.integration.id if has_integration else None,
            external_id=name if has_external_id else None,
        )
        return self.create_project_repository(project=project, repository=repo)

    def test_returns_linked_repos_with_and_without_config(self) -> None:
        configured = self._create_project_repo("owner/configured")
        SeerProjectRepository.objects.create(project_repository=configured, branch_name="main")
        unconfigured = self._create_project_repo("owner/unconfigured")

        assert set(
            list(get_token_based_billing_project_repos(self.organization, [self.project.id]))
        ) == {configured, unconfigured}

    def test_excludes_inactive_repos(self) -> None:
        project_repo = self._create_project_repo("owner/repo")
        project_repo.repository.status = ObjectStatus.DISABLED
        project_repo.repository.save()

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )

    def test_excludes_unsupported_providers(self) -> None:
        self._create_project_repo("owner/repo", provider="integrations:bitbucket")

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )

    def test_excludes_repos_without_integration(self) -> None:
        self._create_project_repo("owner/repo", has_integration=False)

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )

    def test_excludes_repos_without_external_id(self) -> None:
        self._create_project_repo("owner/null-external-id", has_external_id=False)
        empty_external_id_repo = self.create_repo(
            project=self.project,
            name="owner/empty-external-id",
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="",
        )
        self.create_project_repository(project=self.project, repository=empty_external_id_repo)

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )

    def test_excludes_other_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)
        self._create_project_repo("owner/repo", project=other_project)

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )

    def test_excludes_other_organizations(self) -> None:
        other_project = self.create_project(organization=self.create_organization())
        other_repo = self.create_repo(
            project=other_project,
            name="owner/repo",
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="123",
        )
        self.create_project_repository(project=self.project, repository=other_repo)

        assert (
            list(get_token_based_billing_project_repos(self.organization, [self.project.id])) == []
        )


class ReadPreferenceFromSentryDbBaseTest(TestCase):
    __test__ = False

    def setUp(self) -> None:
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )
        self.repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext123",
            name="test-org/test-repo",
        )
        self.repo2 = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext456",
            name="test-org/other-repo",
        )

    def test_unconfigured_project_returns_default_preference(self) -> None:
        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.repositories == []
        assert result.automated_run_stopping_point == "code_changes"
        assert result.automation_handoff is None
        assert result.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF

    def test_project_with_repos_only(self) -> None:
        spr = self.create_seer_project_repository(
            project=self.project,
            repository=self.repo,
            branch_name="main",
            instructions="Be helpful",
        )
        SeerProjectRepositoryBranchOverride.objects.create(
            seer_project_repository=spr,
            tag_name="environment",
            tag_value="production",
            branch_name="release",
        )
        self.create_seer_project_repository(
            project=self.project,
            repository=self.repo2,
            branch_name="develop",
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.project_id == self.project.id
        assert result.organization_id == self.organization.id
        assert len(result.repositories) == 2
        repo_by_name = {r.name: r for r in result.repositories}
        assert repo_by_name["test-repo"].owner == "test-org"
        assert repo_by_name["test-repo"].branch_name == "main"
        assert repo_by_name["test-repo"].instructions == "Be helpful"
        assert len(repo_by_name["test-repo"].branch_overrides) == 1
        assert repo_by_name["test-repo"].branch_overrides[0].tag_name == "environment"
        assert repo_by_name["test-repo"].branch_overrides[0].tag_value == "production"
        assert repo_by_name["test-repo"].branch_overrides[0].branch_name == "release"
        assert repo_by_name["other-repo"].owner == "test-org"
        assert repo_by_name["other-repo"].branch_name == "develop"
        assert repo_by_name["other-repo"].instructions is None
        assert repo_by_name["other-repo"].branch_overrides == []
        assert result.automated_run_stopping_point == "code_changes"
        assert result.automation_handoff is None

    def test_reads_via_project_repository_fk(self) -> None:
        pr = ProjectRepository.objects.create(project=self.project, repository=self.repo)
        SeerProjectRepository.objects.create(
            project_repository=pr,
            branch_name="main",
        )

        result = read_preference_from_sentry_db(self.project)
        assert len(result.repositories) == 1
        assert result.repositories[0].branch_name == "main"

    def test_includes_link_source_and_code_mappings(self) -> None:
        self.create_seer_project_repository(project=self.project, repository=self.repo)
        self.create_seer_project_repository(project=self.project, repository=self.repo2)
        self.create_code_mapping(
            project=self.project,
            repo=self.repo,
            stack_root="app/",
            source_root="services/api/app/",
        )

        result = read_preference_from_sentry_db(self.project)
        repo_by_name = {r.name: r for r in result.repositories}
        assert repo_by_name["test-repo"].project_repository_source == "seer_preference"
        assert repo_by_name["test-repo"].code_mappings == [
            SeerCodeMapping(stack_root="app/", source_root="services/api/app/")
        ]
        assert repo_by_name["other-repo"].code_mappings == []

    def test_excludes_other_projects_code_mappings(self) -> None:
        other_project = self.create_project(organization=self.organization)
        self.create_seer_project_repository(project=self.project, repository=self.repo)
        self.create_code_mapping(
            project=other_project,
            repo=self.repo,
            stack_root="web/",
            source_root="services/web/",
        )

        result = read_preference_from_sentry_db(self.project)
        assert len(result.repositories) == 1
        assert result.repositories[0].code_mappings == []

    def test_autofix_automation_tuning_default(self) -> None:
        self.create_seer_project_repository(
            project=self.project, repository=self.repo, branch_name="main"
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF

    def test_autofix_automation_tuning_explicit(self) -> None:
        self.create_seer_project_repository(
            project=self.project, repository=self.repo, branch_name="main"
        )
        self.project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.MEDIUM
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.autofix_automation_tuning == AutofixAutomationTuningSettings.MEDIUM

    def test_autofix_automation_tuning_alone_creates_preference(self) -> None:
        self.project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.HIGH
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.autofix_automation_tuning == AutofixAutomationTuningSettings.HIGH
        assert result.repositories == []

    def test_project_with_stopping_point_only(self) -> None:
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.automated_run_stopping_point == "open_pr"
        assert result.repositories == []
        assert result.automation_handoff is None

    def test_project_with_handoff_only(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)
        self.project.update_option("sentry:seer_automation_handoff_auto_create_pr", True)

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.automation_handoff is not None
        assert result.automation_handoff.handoff_point == "root_cause"
        assert result.automation_handoff.target == "cursor_background_agent"
        assert result.automation_handoff.integration_id == 42
        assert result.automation_handoff.auto_create_pr is True

    def test_project_with_repos_and_options(self) -> None:
        self.create_seer_project_repository(
            project=self.project,
            repository=self.repo,
            branch_name="main",
        )
        self.create_seer_project_repository(
            project=self.project,
            repository=self.repo2,
            branch_name="develop",
        )
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 42)

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert len(result.repositories) == 2
        assert result.automated_run_stopping_point == "open_pr"
        assert result.automation_handoff is not None
        assert result.automation_handoff.handoff_point == "root_cause"
        assert result.automation_handoff.target == "cursor_background_agent"
        assert result.automation_handoff.integration_id == 42
        assert result.automation_handoff.auto_create_pr is False

    def test_excludes_other_projects_data(self) -> None:
        other_project = self.create_project(organization=self.organization)
        other_repo = self.create_repo(
            project=other_project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext789",
            name="test-org/other-project-repo",
        )
        self.create_seer_project_repository(
            project=other_project, repository=other_repo, branch_name="main"
        )
        other_project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")

        self.create_seer_project_repository(
            project=self.project, repository=self.repo, branch_name="develop"
        )
        self.project.update_option("sentry:seer_automated_run_stopping_point", "root_cause")

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert len(result.repositories) == 1
        assert result.repositories[0].name == "test-repo"
        assert result.automated_run_stopping_point == "root_cause"

    def test_partial_handoff_returns_none_handoff(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert result.automation_handoff is None

    def test_excludes_invalid_repo_names(self) -> None:
        bad_repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext_bad",
            name="no-slash-repo",
        )
        self.create_seer_project_repository(
            project=self.project, repository=bad_repo, branch_name="main"
        )
        self.create_seer_project_repository(
            project=self.project, repository=self.repo, branch_name="main"
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert len(result.repositories) == 1
        assert result.repositories[0].name == "test-repo"

    def test_excludes_inactive_repos(self) -> None:
        self.create_seer_project_repository(
            project=self.project, repository=self.repo, branch_name="main"
        )

        self.repo2.status = ObjectStatus.DISABLED
        self.repo2.save()
        self.create_seer_project_repository(
            project=self.project, repository=self.repo2, branch_name="develop"
        )

        result = read_preference_from_sentry_db(self.project)
        assert result is not None
        assert len(result.repositories) == 1
        assert result.repositories[0].name == "test-repo"


class TestReadPreferenceFromSentryDbSeatBasedBilling(ReadPreferenceFromSentryDbBaseTest):
    __test__ = True

    def test_excludes_repos_without_seer_config(self) -> None:
        self.create_project_repository(project=self.project, repository=self.repo)

        result = read_preference_from_sentry_db(self.project)
        assert result.repositories == []

    def test_limit_repos_does_not_apply(self) -> None:
        for i in range(MAX_SEER_REPOS_PER_PROJECT + 2):
            repo = self.create_repo(
                project=self.project,
                provider="integrations:github",
                integration_id=self.integration.id,
                external_id=f"ext-{i}",
                name=f"test-org/repo-{i}",
            )
            self.create_seer_project_repository(project=self.project, repository=repo)

        result = read_preference_from_sentry_db(self.project, limit_repos=True)
        assert len(result.repositories) == MAX_SEER_REPOS_PER_PROJECT + 2

    def test_orders_repos_as_configured(self) -> None:
        # Configure the repos in the opposite order to the one they were created in, then edit
        # the first one, which moves its row behind the other. Neither table then stores the
        # rows in the configured order, so the read only returns it if it sorts.
        first = self.create_seer_project_repository(project=self.project, repository=self.repo2)
        self.create_seer_project_repository(project=self.project, repository=self.repo)
        first.update(instructions="Be brief")

        result = read_preference_from_sentry_db(self.project)
        assert [r.name for r in result.repositories] == ["other-repo", "test-repo"]


@with_feature("organizations:token-billed-seer-enabled")
class TestReadPreferenceFromSentryDbTokenBasedBilling(ReadPreferenceFromSentryDbBaseTest):
    __test__ = True

    """Runs the tests above under token-based billing, plus token-based billing only cases."""

    def test_includes_repos_without_seer_config(self) -> None:
        self.create_project_repository(project=self.project, repository=self.repo)

        result = read_preference_from_sentry_db(self.project)
        assert len(result.repositories) == 1
        assert result.repositories[0].name == "test-repo"
        assert result.repositories[0].branch_name is None
        assert result.repositories[0].instructions is None
        assert result.repositories[0].branch_overrides == []

    def test_includes_auto_link_source(self) -> None:
        self.create_project_repository(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.AUTO_NAME_MATCH,
        )

        result = read_preference_from_sentry_db(self.project)
        assert len(result.repositories) == 1
        assert result.repositories[0].project_repository_source == "auto_name_match"

    def _link_repo(self, name: str, source: ProjectRepositorySource) -> ProjectRepository:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id=name,
            name=f"test-org/{name}",
        )
        return self.create_project_repository(project=self.project, repository=repo, source=source)

    def _repo_names(self, limit_repos: bool = False) -> list[str]:
        result = read_preference_from_sentry_db(self.project, limit_repos=limit_repos)
        return [r.name for r in result.repositories]

    def test_orders_by_link_confidence_then_id(self) -> None:
        self._link_repo("name-match", ProjectRepositorySource.AUTO_NAME_MATCH)
        self._link_repo("event-1", ProjectRepositorySource.AUTO_EVENT)
        self._link_repo("manual", ProjectRepositorySource.MANUAL)
        self._link_repo("event-2", ProjectRepositorySource.AUTO_EVENT)
        self._link_repo("seer-preference", ProjectRepositorySource.SEER_PREFERENCE)

        assert self._repo_names() == [
            "manual",
            "seer-preference",
            "event-1",
            "event-2",
            "name-match",
        ]

    def test_link_with_seer_config_counts_as_user_created(self) -> None:
        self._link_repo("name-match", ProjectRepositorySource.AUTO_NAME_MATCH)
        self._link_repo("event", ProjectRepositorySource.AUTO_EVENT)
        configured = self._link_repo("configured", ProjectRepositorySource.AUTO_NAME_MATCH)
        SeerProjectRepository.objects.create(project_repository=configured)

        assert self._repo_names() == ["configured", "event", "name-match"]

    def test_limit_keeps_every_user_created_link(self) -> None:
        manual = [f"manual-{i}" for i in range(MAX_SEER_REPOS_PER_PROJECT + 2)]
        for name in manual:
            self._link_repo(name, ProjectRepositorySource.MANUAL)
        self._link_repo("event", ProjectRepositorySource.AUTO_EVENT)
        configured = self._link_repo("configured", ProjectRepositorySource.AUTO_NAME_MATCH)
        SeerProjectRepository.objects.create(project_repository=configured)

        assert self._repo_names(limit_repos=True) == [*manual, "configured"]

    def test_limit_fills_automatic_links_up_to_max(self) -> None:
        self._link_repo("name-match", ProjectRepositorySource.AUTO_NAME_MATCH)
        events = [f"event-{i}" for i in range(MAX_SEER_REPOS_PER_PROJECT)]
        for name in events:
            self._link_repo(name, ProjectRepositorySource.AUTO_EVENT)
        self._link_repo("manual", ProjectRepositorySource.MANUAL)

        assert self._repo_names(limit_repos=True) == [
            "manual",
            *events[: MAX_SEER_REPOS_PER_PROJECT - 1],
        ]

    def test_no_limit_returns_every_link(self) -> None:
        for i in range(MAX_SEER_REPOS_PER_PROJECT + 2):
            self._link_repo(f"event-{i}", ProjectRepositorySource.AUTO_EVENT)

        assert len(self._repo_names()) == MAX_SEER_REPOS_PER_PROJECT + 2


class BulkReadPreferencesFromSentryDbBaseTest(TestCase):
    __test__ = False

    def setUp(self) -> None:
        self.organization = self.create_organization()
        self.project1 = self.create_project(organization=self.organization)
        self.project2 = self.create_project(organization=self.organization)
        self.project3 = self.create_project(organization=self.organization)
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )
        self.repo = self.create_repo(
            project=self.project1,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext123",
            name="test-org/test-repo",
        )
        self.repo2 = self.create_repo(
            project=self.project1,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext456",
            name="test-org/other-repo",
        )

    def test_empty_project_ids_returns_empty(self) -> None:
        result = bulk_read_preferences_from_sentry_db(self.organization.id, [])
        assert result == {}

    def test_unconfigured_project_returns_default_preference(self) -> None:
        result = bulk_read_preferences_from_sentry_db(self.organization.id, [self.project1.id])
        pref = result[self.project1.id]
        assert pref is not None
        assert pref.repositories == []
        assert pref.automated_run_stopping_point == "code_changes"
        assert pref.automation_handoff is None
        assert pref.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF

    def test_returns_correct_preferences(self) -> None:
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo, branch_name="main"
        )
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo2, branch_name="develop"
        )
        self.project2.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project2.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project2.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project2.update_option("sentry:seer_automation_handoff_integration_id", 99)

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id,
            [self.project1.id, self.project2.id],
        )

        pref1 = result[self.project1.id]
        assert pref1 is not None
        assert len(pref1.repositories) == 2
        assert {r.branch_name for r in pref1.repositories} == {"main", "develop"}
        assert pref1.automated_run_stopping_point == "code_changes"
        assert pref1.automation_handoff is None

        pref2 = result[self.project2.id]
        assert pref2 is not None
        assert pref2.repositories == []
        assert pref2.automated_run_stopping_point == "open_pr"
        assert pref2.automation_handoff is not None
        assert pref2.automation_handoff.handoff_point == "root_cause"
        assert pref2.automation_handoff.target == "cursor_background_agent"
        assert pref2.automation_handoff.integration_id == 99
        assert pref2.automation_handoff.auto_create_pr is False

    def test_autofix_automation_tuning_populated(self) -> None:
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo, branch_name="main"
        )
        self.project1.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.HIGH
        )

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id, [self.project1.id, self.project2.id]
        )

        pref1 = result[self.project1.id]
        assert pref1 is not None
        assert pref1.autofix_automation_tuning == AutofixAutomationTuningSettings.HIGH

        pref2 = result[self.project2.id]
        assert pref2 is not None
        assert pref2.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF

    def test_autofix_automation_tuning_defaults_to_off(self) -> None:
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo, branch_name="main"
        )

        result = bulk_read_preferences_from_sentry_db(self.organization.id, [self.project1.id])

        pref = result[self.project1.id]
        assert pref is not None
        assert pref.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF

    def test_code_mappings_are_per_project(self) -> None:
        for project, source_root in ((self.project1, "services/api/"), (self.project2, "web/")):
            self.create_seer_project_repository(project=project, repository=self.repo)
            self.create_code_mapping(
                project=project, repo=self.repo, stack_root="", source_root=source_root
            )

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id, [self.project1.id, self.project2.id]
        )
        assert result[self.project1.id].repositories[0].code_mappings == [
            SeerCodeMapping(stack_root="", source_root="services/api/")
        ]
        assert result[self.project2.id].repositories[0].code_mappings == [
            SeerCodeMapping(stack_root="", source_root="web/")
        ]

    def test_wrong_organization_excluded(self) -> None:
        other_org = self.create_organization()
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo, branch_name="main"
        )

        result = bulk_read_preferences_from_sentry_db(other_org.id, [self.project1.id])
        assert result == {}

    def test_excludes_inactive_repos(self) -> None:
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo, branch_name="main"
        )
        self.repo2.status = ObjectStatus.DISABLED
        self.repo2.save()
        self.create_seer_project_repository(
            project=self.project1, repository=self.repo2, branch_name="develop"
        )

        project2_repo = self.create_repo(
            project=self.project2,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="ext_p2",
            name="test-org/p2-repo",
        )
        project2_repo.status = ObjectStatus.DISABLED
        project2_repo.save()
        self.create_seer_project_repository(
            project=self.project2, repository=project2_repo, branch_name="main"
        )

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id, [self.project1.id, self.project2.id]
        )
        assert len(result[self.project1.id].repositories) == 1
        assert result[self.project1.id].repositories[0].name == "test-repo"
        assert len(result[self.project2.id].repositories) == 0


class TestBulkReadPreferencesFromSentryDbSeatBasedBilling(BulkReadPreferencesFromSentryDbBaseTest):
    __test__ = True

    def test_excludes_repos_without_seer_config(self) -> None:
        self.create_project_repository(project=self.project1, repository=self.repo)

        result = bulk_read_preferences_from_sentry_db(self.organization.id, [self.project1.id])
        assert result[self.project1.id].repositories == []


@with_feature("organizations:token-billed-seer-enabled")
class TestBulkReadPreferencesFromSentryDbTokenBasedBilling(BulkReadPreferencesFromSentryDbBaseTest):
    __test__ = True

    """Runs the tests above under token-based billing, plus token-based billing only cases."""

    def test_includes_repos_without_seer_config(self) -> None:
        self.create_project_repository(project=self.project1, repository=self.repo)

        result = bulk_read_preferences_from_sentry_db(self.organization.id, [self.project1.id])
        assert [(r.name, r.branch_name) for r in result[self.project1.id].repositories] == [
            ("test-repo", None)
        ]

    def test_limit_repos_applies_per_project(self) -> None:
        for project in (self.project1, self.project2):
            for i in range(MAX_SEER_REPOS_PER_PROJECT + 2):
                repo = self.create_repo(
                    project=project,
                    provider="integrations:github",
                    integration_id=self.integration.id,
                    external_id=f"{project.id}-{i}",
                    name=f"test-org/repo-{project.id}-{i}",
                )
                self.create_project_repository(
                    project=project, repository=repo, source=ProjectRepositorySource.AUTO_EVENT
                )

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id, [self.project1.id, self.project2.id], limit_repos=True
        )
        assert len(result[self.project1.id].repositories) == MAX_SEER_REPOS_PER_PROJECT
        assert len(result[self.project2.id].repositories) == MAX_SEER_REPOS_PER_PROJECT

        result = bulk_read_preferences_from_sentry_db(self.organization.id, [self.project1.id])
        assert len(result[self.project1.id].repositories) == MAX_SEER_REPOS_PER_PROJECT + 2


class TestGetEventMatchedProjectRepoIds(TestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )

    def _link_repo(
        self, name: str, stack_root: str | None = None, automatically_generated: bool = False
    ) -> ProjectRepository:
        repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id=name,
            name=f"test-org/{name}",
        )
        project_repo = self.create_project_repository(
            project=self.project, repository=repo, source=ProjectRepositorySource.AUTO_EVENT
        )
        if stack_root is not None:
            self.create_code_mapping(
                project=self.project,
                repo=repo,
                project_repository=project_repo,
                stack_root=stack_root,
                source_root=f"src/{stack_root}",
                automatically_generated=automatically_generated,
            )
        return project_repo

    def _link_filler_repos(self, count: int = MAX_SEER_REPOS_PER_PROJECT) -> None:
        for i in range(count):
            self._link_repo(f"filler-{i}")

    def _store_group(self, in_app: bool = True) -> Group:
        event = self.store_event(
            data={
                "platform": "python",
                "timestamp": before_now(minutes=1).isoformat(),
                "exception": {
                    "values": [
                        {
                            "type": "ValueError",
                            "value": "boom",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "billing/charge.py",
                                        "function": "charge",
                                        "lineno": 10,
                                        "in_app": in_app,
                                    }
                                ]
                            },
                        }
                    ]
                },
            },
            project_id=self.project.id,
        )
        assert event.group is not None
        return event.group

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_link_matching_an_in_app_frame(self) -> None:
        self._link_filler_repos()
        matched = self._link_repo("billing", stack_root="billing/")
        self._link_repo("search", stack_root="search/")

        assert get_event_matched_project_repo_ids(self._store_group()) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_repeat_call_for_the_group_uses_the_cached_match(self) -> None:
        self._link_filler_repos()
        matched = self._link_repo("billing", stack_root="billing/")
        group = self._store_group()
        assert get_event_matched_project_repo_ids(group) == {matched.id}

        matched.repositoryprojectpathconfig_set.all().delete()

        assert get_event_matched_project_repo_ids(group) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_matches_a_repeated_frame_once(self) -> None:
        self._link_filler_repos()
        matched = self._link_repo("billing", stack_root="billing/")
        frame = {"filename": "billing/charge.py", "function": "charge", "in_app": True}
        event = self.store_event(
            data={
                "platform": "python",
                "timestamp": before_now(minutes=1).isoformat(),
                "exception": {
                    "values": [{"type": "RecursionError", "stacktrace": {"frames": [frame] * 50}}]
                },
            },
            project_id=self.project.id,
        )
        assert event.group is not None

        assert get_event_matched_project_repo_ids(event.group) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_empty_when_limit_cannot_cut(self) -> None:
        self._link_filler_repos(MAX_SEER_REPOS_PER_PROJECT - 1)
        self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self._store_group()) == set()

    @with_feature("organizations:token-billed-seer-enabled")
    def test_empty_without_event(self) -> None:
        self._link_filler_repos()
        self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self.create_group(project=self.project)) == set()

    def test_empty_when_not_token_billed(self) -> None:
        self._link_filler_repos()
        self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self._store_group()) == set()

    @with_feature("organizations:token-billed-seer-enabled")
    def test_empty_when_no_frame_matches(self) -> None:
        self._link_filler_repos()
        self._link_repo("search", stack_root="search/")

        assert get_event_matched_project_repo_ids(self._store_group()) == set()

    @with_feature("organizations:token-billed-seer-enabled")
    def test_ignores_mapping_of_a_repo_seer_cannot_use(self) -> None:
        self._link_filler_repos(MAX_SEER_REPOS_PER_PROJECT + 1)
        unusable = self._link_repo("billing", stack_root="billing/")
        unusable.repository.update(status=ObjectStatus.DISABLED)

        assert get_event_matched_project_repo_ids(self._store_group()) == set()

    @with_feature("organizations:token-billed-seer-enabled")
    def test_most_specific_mapping_wins(self) -> None:
        self._link_filler_repos()
        self._link_repo("catch-all", stack_root="")
        matched = self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self._store_group()) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_specific_automatic_mapping_beats_user_made_catch_all(self) -> None:
        self._link_filler_repos()
        self._link_repo("catch-all", stack_root="")
        matched = self._link_repo("billing", stack_root="billing/", automatically_generated=True)

        assert get_event_matched_project_repo_ids(self._store_group()) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_user_made_mapping_beats_more_specific_automatic_mapping(self) -> None:
        self._link_filler_repos()
        self._link_repo("automatic", stack_root="billing/charge", automatically_generated=True)
        matched = self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self._store_group()) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_single_catch_all_mapping_matches(self) -> None:
        self._link_filler_repos()
        matched = self._link_repo("catch-all", stack_root="")
        self._link_repo("search", stack_root="search/")

        assert get_event_matched_project_repo_ids(self._store_group()) == {matched.id}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_ignores_frames_not_in_app(self) -> None:
        self._link_filler_repos()
        self._link_repo("billing", stack_root="billing/")

        assert get_event_matched_project_repo_ids(self._store_group(in_app=False)) == set()

    @with_feature("organizations:token-billed-seer-enabled")
    def test_matched_link_is_first_and_survives_limit(self) -> None:
        self._link_filler_repos(MAX_SEER_REPOS_PER_PROJECT + 2)
        self._link_repo("billing", stack_root="billing/")
        group = self._store_group()

        result = read_preference_from_sentry_db(
            self.project,
            limit_repos=True,
            priority_project_repo_ids=get_event_matched_project_repo_ids(group),
        )

        assert [r.name for r in result.repositories] == [
            "billing",
            *[f"filler-{i}" for i in range(MAX_SEER_REPOS_PER_PROJECT - 1)],
        ]

    @with_feature("organizations:token-billed-seer-enabled")
    def test_bulk_read_puts_matched_link_first(self) -> None:
        self._link_filler_repos(MAX_SEER_REPOS_PER_PROJECT + 2)
        matched = self._link_repo("billing", stack_root="billing/")

        result = bulk_read_preferences_from_sentry_db(
            self.organization.id,
            [self.project.id],
            limit_repos=True,
            priority_project_repo_ids={matched.id},
        )

        repositories = result[self.project.id].repositories
        assert len(repositories) == MAX_SEER_REPOS_PER_PROJECT
        assert repositories[0].name == "billing"


class TestGetOrgDefaultSeerAutomationHandoff(TestCase):
    def test_defaults(self) -> None:
        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "code_changes"
        assert handoff is None

    def test_respects_org_stopping_point_option(self) -> None:
        self.organization.update_option("sentry:default_automated_run_stopping_point", "open_pr")
        self.organization.update_option("sentry:auto_open_prs", True)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "open_pr"
        assert handoff is None

    def test_seer_agent_auto_open_prs_forces_open_pr(self) -> None:
        self.organization.update_option(
            "sentry:default_automated_run_stopping_point", "code_changes"
        )
        self.organization.update_option("sentry:auto_open_prs", True)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "open_pr"
        assert handoff is None

    def test_seer_agent_no_auto_open_prs_caps_open_pr_to_code_changes(self) -> None:
        self.organization.update_option("sentry:default_automated_run_stopping_point", "open_pr")

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "code_changes"
        assert handoff is None

    def test_external_agent_returns_handoff_config(self) -> None:
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "code_changes"
        assert handoff is not None
        assert handoff.handoff_point == "root_cause"
        assert handoff.target == "cursor_background_agent"
        assert handoff.integration_id == 42
        assert handoff.auto_create_pr is False

    def test_external_agent_auto_open_prs_sets_auto_create_pr(self) -> None:
        self.organization.update_option("sentry:seer_default_coding_agent", "claude_code_agent")
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 99)
        self.organization.update_option("sentry:auto_open_prs", True)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert handoff is not None
        assert handoff.auto_create_pr is True

    def test_external_agent_auto_open_prs_does_not_override_stopping_point(self) -> None:
        self.organization.update_option(
            "sentry:default_automated_run_stopping_point", "code_changes"
        )
        self.organization.update_option("sentry:auto_open_prs", True)
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "code_changes"
        assert handoff is not None

    def test_external_agent_without_integration_id_falls_back_to_seer(self) -> None:
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:auto_open_prs", True)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "open_pr"
        assert handoff is None

    def test_seer_coding_agent_treated_as_no_external_agent(self) -> None:
        self.organization.update_option("sentry:seer_default_coding_agent", "seer")
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)
        self.organization.update_option("sentry:auto_open_prs", True)

        stopping_point, handoff = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == "open_pr"
        assert handoff is None

    def test_invalid_stopping_point_falls_back_to_default(self) -> None:
        self.organization.update_option(
            "sentry:default_automated_run_stopping_point", "invalid_point"
        )
        stopping_point, _ = get_org_default_seer_automation_handoff(self.organization)
        assert stopping_point == SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT


class TestExtractApiErrorMessage:
    def _response(self, body: Any) -> Mock:
        response = Mock()
        response.json.return_value = body
        return response

    def test_anthropic_shape(self) -> None:
        response = self._response(
            {"error": {"type": "invalid_request_error", "message": "Credit balance too low"}}
        )
        assert extract_api_error_message(response) == "Credit balance too low"

    def test_top_level_message(self) -> None:
        response = self._response({"message": "Rate limit exceeded"})
        assert extract_api_error_message(response) == "Rate limit exceeded"

    def test_error_message_wins_over_top_level_message(self) -> None:
        response = self._response({"error": {"message": "Nested msg"}, "message": "Top msg"})
        assert extract_api_error_message(response) == "Nested msg"

    def test_returns_none_when_response_is_none(self) -> None:
        assert extract_api_error_message(None) is None

    def test_returns_none_when_json_raises_value_error(self) -> None:
        response = Mock()
        response.json.side_effect = ValueError("not json")
        assert extract_api_error_message(response) is None

    def test_returns_none_when_body_is_not_a_dict(self) -> None:
        response = self._response(["just", "a", "list"])
        assert extract_api_error_message(response) is None

    def test_returns_none_when_error_field_is_a_string(self) -> None:
        # Some APIs use "error" as a string; skip it rather than crashing.
        response = self._response({"error": "something broke"})
        assert extract_api_error_message(response) is None

    def test_returns_none_when_no_recognized_keys(self) -> None:
        response = self._response({"detail": "DRF-style error"})
        assert extract_api_error_message(response) is None

    def test_returns_none_when_message_is_empty_string(self) -> None:
        response = self._response({"error": {"message": ""}})
        assert extract_api_error_message(response) is None

    def test_returns_none_when_message_is_not_a_string(self) -> None:
        response = self._response({"error": {"message": 42}})
        assert extract_api_error_message(response) is None


class TestUpdateSeerProjectSettings(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project1 = self.create_project(organization=self.organization)
        self.project2 = self.create_project(organization=self.organization)

    def test_updates_settings(self) -> None:
        """All fields should be written to the correct project options."""
        update_seer_project_settings(
            [self.project1.id],
            {
                "agent": AutomationCodingAgent.SEER,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES,
                "automation_tuning": AutofixAutomationTuningSettings.MEDIUM,
                "scanner_automation": False,
            },
        )

        assert (
            self.project1.get_option("sentry:seer_automated_run_stopping_point")
            == AutofixStoppingPoint.CODE_CHANGES
        )
        assert (
            self.project1.get_option("sentry:autofix_automation_tuning")
            == AutofixAutomationTuningSettings.MEDIUM
        )
        assert self.project1.get_option("sentry:seer_scanner_automation") is False
        assert self.project1.get_option("sentry:seer_automation_handoff_target") is None

    def test_mixed_sets_and_clears_settings(self) -> None:
        """New and existing fields are upserted. Fields set to their defaults are cleared."""
        self.project1.update_option(
            "sentry:seer_automation_handoff_target",
            CodingAgentProviderType.CURSOR_BACKGROUND_AGENT,
        )
        self.project1.update_option(
            "sentry:seer_automation_handoff_point", AutofixHandoffPoint.ROOT_CAUSE
        )
        self.project1.update_option("sentry:seer_automation_handoff_integration_id", 42)

        update_seer_project_settings(
            [self.project1.id],
            {"agent": AutomationCodingAgent.SEER, "scanner_automation": False},
        )

        assert self.project1.get_option("sentry:seer_automation_handoff_target") is None
        assert self.project1.get_option("sentry:seer_automation_handoff_point") is None
        assert self.project1.get_option("sentry:seer_automation_handoff_integration_id") is None
        assert self.project1.get_option("sentry:seer_scanner_automation") is False

        assert not ProjectOption.objects.filter(
            project=self.project1, key="sentry:seer_automation_handoff_target"
        ).exists()

    def test_pr_iteration_is_stored_even_at_the_default(self) -> None:
        """Clearing it would hand the project the org's default, which may differ."""
        update_seer_project_settings([self.project1.id], {"pr_iteration": True})

        stored = ProjectOption.objects.get(project=self.project1, key="sentry:seer_pr_iteration")
        assert stored.value is True

    def test_agent_seer_clears_handoff_options(self) -> None:
        """Setting agent=seer should delete all handoff-related project options."""
        self.project1.update_option(
            "sentry:seer_automation_handoff_target",
            CodingAgentProviderType.CURSOR_BACKGROUND_AGENT,
        )
        self.project1.update_option(
            "sentry:seer_automation_handoff_point", AutofixHandoffPoint.ROOT_CAUSE
        )
        self.project1.update_option("sentry:seer_automation_handoff_integration_id", 42)

        update_seer_project_settings([self.project1.id], {"agent": AutomationCodingAgent.SEER})

        assert self.project1.get_option("sentry:seer_automation_handoff_target") is None
        assert self.project1.get_option("sentry:seer_automation_handoff_point") is None
        assert self.project1.get_option("sentry:seer_automation_handoff_integration_id") is None

    def test_agent_external_sets_handoff_options(self) -> None:
        """Setting agent=cursor with integration_id should set handoff target, point, and integration ID."""
        update_seer_project_settings(
            [self.project1.id],
            {"agent": AutomationCodingAgent.CURSOR, "integration_id": 99},
        )

        assert (
            self.project1.get_option("sentry:seer_automation_handoff_target")
            == CodingAgentProviderType.CURSOR_BACKGROUND_AGENT
        )
        assert (
            self.project1.get_option("sentry:seer_automation_handoff_point")
            == AutofixHandoffPoint.ROOT_CAUSE
        )
        assert self.project1.get_option("sentry:seer_automation_handoff_integration_id") == 99

    def test_agent_external_requires_integration_id(self) -> None:
        """Setting an external agent without integration_id should raise ValueError."""
        with pytest.raises(ValueError):
            update_seer_project_settings(
                [self.project1.id], {"agent": AutomationCodingAgent.CURSOR}
            )

    def test_stopping_point_omitted_preserves_existing(self) -> None:
        """Omitting stopping_point should leave stopping point and auto_create_pr unchanged."""
        self.project1.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project1.update_option("sentry:seer_automation_handoff_auto_create_pr", True)

        update_seer_project_settings([self.project1.id], {"scanner_automation": False})

        assert self.project1.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        assert self.project1.get_option("sentry:seer_automation_handoff_auto_create_pr") is True

    def test_automation_tuning_omitted_preserves_existing(self) -> None:
        """Omitting automation_tuning should leave the existing value unchanged."""
        self.project1.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.MEDIUM
        )

        update_seer_project_settings([self.project1.id], {"scanner_automation": False})

        assert (
            self.project1.get_option("sentry:autofix_automation_tuning")
            == AutofixAutomationTuningSettings.MEDIUM
        )

    def test_bulk_updates_settings(self) -> None:
        """The provided settings fields should be applied to every project."""
        update_seer_project_settings(
            [self.project1.id, self.project2.id],
            {
                "agent": AutomationCodingAgent.CURSOR,
                "integration_id": 99,
                "stopping_point": AutofixStoppingPoint.OPEN_PR,
                "scanner_automation": False,
            },
        )

        for project in [self.project1, self.project2]:
            assert (
                project.get_option("sentry:seer_automation_handoff_target")
                == AutomationCodingAgent.CURSOR
            )
            assert (
                project.get_option("sentry:seer_automation_handoff_point")
                == AutofixHandoffPoint.ROOT_CAUSE
            )
            assert project.get_option("sentry:seer_automation_handoff_integration_id") == 99
            assert (
                project.get_option("sentry:seer_automated_run_stopping_point")
                == AutofixStoppingPoint.OPEN_PR
            )
            assert project.get_option("sentry:seer_scanner_automation") is False

    def test_empty_projects(self) -> None:
        """Empty project list should be a no-op without errors."""
        update_seer_project_settings([], {"scanner_automation": False})

    def test_does_not_modify_excluded_projects(self) -> None:
        """Projects not included in the update list should be completely unaffected."""
        self.project1.update_option(
            "sentry:seer_automated_run_stopping_point", AutofixStoppingPoint.OPEN_PR
        )
        self.project2.update_option(
            "sentry:seer_automated_run_stopping_point", AutofixStoppingPoint.OPEN_PR
        )

        update_seer_project_settings(
            [self.project1.id],
            {
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES,
                "agent": AutomationCodingAgent.SEER,
            },
        )

        assert (
            self.project1.get_option("sentry:seer_automated_run_stopping_point")
            == AutofixStoppingPoint.CODE_CHANGES
        )
        assert (
            self.project2.get_option("sentry:seer_automated_run_stopping_point")
            == AutofixStoppingPoint.OPEN_PR
        )

    def test_bulk_omitted_fields_preserve_existing_options(self) -> None:
        """Updating one field should not clobber unrelated existing options across multiple projects."""
        for project in [self.project1, self.project2]:
            project.update_option(
                "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.MEDIUM
            )
            project.update_option(
                "sentry:seer_automated_run_stopping_point", AutofixStoppingPoint.OPEN_PR
            )
            project.update_option("sentry:seer_automation_handoff_auto_create_pr", True)

        update_seer_project_settings(
            [self.project1.id, self.project2.id],
            {"scanner_automation": False},
        )

        for project in [self.project1, self.project2]:
            assert (
                project.get_option("sentry:autofix_automation_tuning")
                == AutofixAutomationTuningSettings.MEDIUM
            )
            assert (
                project.get_option("sentry:seer_automated_run_stopping_point")
                == AutofixStoppingPoint.OPEN_PR
            )
            assert project.get_option("sentry:seer_automation_handoff_auto_create_pr") is True
            assert project.get_option("sentry:seer_scanner_automation") is False


class TestAddSeerProjectRepos(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project(organization=self.organization)
        self.repo1 = self.create_repo(
            project=self.project,
            name="getsentry/sentry",
            provider="integrations:github",
            external_id="111",
        )
        self.repo2 = self.create_repo(
            project=self.project,
            name="getsentry/relay",
            provider="integrations:github",
            external_id="222",
        )

    def test_creates_project_repos(self) -> None:
        add_seer_project_repos(
            self.project,
            [
                {"repository_id": self.repo1.id, "branch_name": "main", "instructions": "hello"},
                {"repository_id": self.repo2.id},
            ],
        )
        pr1 = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo1
        )
        assert pr1.branch_name == "main"
        assert pr1.instructions == "hello"
        pr2 = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo2
        )
        assert pr2.branch_name is None

    def test_creates_branch_overrides(self) -> None:
        add_seer_project_repos(
            self.project,
            [
                {
                    "repository_id": self.repo1.id,
                    "branch_overrides": [
                        {"tag_name": "environment", "tag_value": "prod", "branch_name": "release"},
                    ],
                },
            ],
        )
        project_repo = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo1
        )
        overrides = list(project_repo.branch_overrides.all())
        assert len(overrides) == 1
        assert overrides[0].tag_name == "environment"
        assert overrides[0].tag_value == "prod"
        assert overrides[0].branch_name == "release"

    def test_upserts_existing_repo(self) -> None:
        existing = self.create_seer_project_repository(
            self.project, repository=self.repo1, branch_name="old"
        )
        SeerProjectRepositoryBranchOverride.objects.create(
            seer_project_repository=existing,
            tag_name="env",
            tag_value="staging",
            branch_name="old-staging",
        )

        add_seer_project_repos(
            self.project,
            [
                {
                    "repository_id": self.repo1.id,
                    "branch_name": "new",
                    "branch_overrides": [
                        {"tag_name": "env", "tag_value": "prod", "branch_name": "release"},
                    ],
                }
            ],
        )

        assert (
            SeerProjectRepository.objects.filter(project_repository__project=self.project).count()
            == 1
        )
        pr = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo1
        )
        assert pr.branch_name == "new"
        overrides = list(pr.branch_overrides.all())
        assert len(overrides) == 1
        assert overrides[0].tag_name == "env"
        assert overrides[0].tag_value == "prod"
        assert overrides[0].branch_name == "release"

    def test_returns_created_ids(self) -> None:
        created_ids = add_seer_project_repos(self.project, [{"repository_id": self.repo1.id}])
        assert created_ids == list(
            SeerProjectRepository.objects.filter(
                project_repository__project=self.project
            ).values_list("id", flat=True)
        )


class TestReplaceAllSeerProjectRepos(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project(organization=self.organization)
        self.repo1 = self.create_repo(
            project=self.project,
            name="getsentry/sentry",
            provider="integrations:github",
            external_id="111",
        )
        self.repo2 = self.create_repo(
            project=self.project,
            name="getsentry/relay",
            provider="integrations:github",
            external_id="222",
        )

    def test_replaces_existing_repos(self) -> None:
        self.create_seer_project_repository(self.project, repository=self.repo1)

        replace_all_seer_project_repos(
            self.project,
            [{"repository_id": self.repo2.id, "branch_name": "develop"}],
        )

        assert (
            not SeerProjectRepository.objects.filter(project_repository__project=self.project)
            .exclude(project_repository__repository=self.repo2)
            .exists()
        )
        pr2 = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo2
        )
        assert pr2.branch_name == "develop"

    def test_clears_all_when_empty(self) -> None:
        project_repo = self.create_seer_project_repository(self.project, repository=self.repo1)
        SeerProjectRepositoryBranchOverride.objects.create(
            seer_project_repository=project_repo,
            tag_name="env",
            tag_value="prod",
            branch_name="release",
        )

        replace_all_seer_project_repos(self.project, [])

        assert not SeerProjectRepository.objects.filter(
            project_repository__project=self.project
        ).exists()
        assert not SeerProjectRepositoryBranchOverride.objects.filter(
            seer_project_repository=project_repo
        ).exists()

    def test_creates_branch_overrides(self) -> None:
        replace_all_seer_project_repos(
            self.project,
            [
                {
                    "repository_id": self.repo1.id,
                    "branch_overrides": [
                        {"tag_name": "env", "tag_value": "staging", "branch_name": "staging"},
                    ],
                },
            ],
        )
        project_repo = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo1
        )
        assert project_repo.branch_overrides.count() == 1

    def test_clears_old_branch_overrides(self) -> None:
        project_repo = self.create_seer_project_repository(self.project, repository=self.repo1)
        SeerProjectRepositoryBranchOverride.objects.create(
            seer_project_repository=project_repo,
            tag_name="env",
            tag_value="prod",
            branch_name="old",
        )

        replace_all_seer_project_repos(self.project, [{"repository_id": self.repo1.id}])

        project_repo = SeerProjectRepository.objects.get(
            project_repository__project=self.project, project_repository__repository=self.repo1
        )
        assert project_repo.branch_overrides.count() == 0

    def test_preserves_inactive_repos(self) -> None:
        inactive_repo = self.create_repo(
            project=self.project,
            name="getsentry/inactive",
            provider="integrations:github",
            external_id="999",
        )
        inactive_repo.status = ObjectStatus.PENDING_DELETION
        inactive_repo.save()
        inactive_seer_repo = self.create_seer_project_repository(
            self.project, repository=inactive_repo
        )
        self.create_seer_project_repository(self.project, repository=self.repo1)

        replace_all_seer_project_repos(self.project, [{"repository_id": self.repo2.id}])

        assert SeerProjectRepository.objects.filter(id=inactive_seer_repo.id).exists()
        assert not SeerProjectRepository.objects.filter(
            project_repository__project=self.project, project_repository__repository=self.repo1
        ).exists()
