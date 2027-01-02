from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from urllib3.exceptions import HTTPError

from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.models.group import Group
from sentry.models.project import Project
from sentry.models.repository import Repository
from sentry.seer.fetch_issues import utils
from sentry.seer.fetch_issues.by_function_name import (
    NUM_DAYS_AGO,
    STACKFRAME_COUNT,
    _fetch_issues_from_repo_projects,
    _get_issues_for_file,
    _get_projects_and_filenames_from_source_file,
    _left_truncated_paths,
    fetch_issues,
)
from sentry.seer.fetch_issues.utils import RepoProjects, get_repo_and_projects
from sentry.testutils.cases import IntegrationTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from tests.sentry.seer.fetch_issues.test_by_text_query import CreateEventTestCase

FROZEN_TIME = before_now(days=1).replace(hour=12, minute=0, second=0, microsecond=0)


class TestLeftTruncatedPaths(CreateEventTestCase):
    def test_simple_filename(self) -> None:
        assert _left_truncated_paths("foo.py") == []

    def test_single_directory(self) -> None:
        assert _left_truncated_paths("path/foo.py") == ["foo.py"]

    def test_multiple_directories(self) -> None:
        assert _left_truncated_paths("path/to/foo.py") == ["to/foo.py", "foo.py"]

    def test_max_num_paths_limit(self) -> None:
        assert _left_truncated_paths("path/to/foo/bar.py", max_num_paths=2) == [
            "to/foo/bar.py",
            "foo/bar.py",
        ]

    def test_max_num_paths_larger_than_available(self) -> None:
        assert _left_truncated_paths("path/to/foo/bar.py", max_num_paths=5) == [
            "to/foo/bar.py",
            "foo/bar.py",
            "bar.py",
        ]


class TestGetProjectsAndFilenamesFromSourceFile(IntegrationTestCase, CreateEventTestCase):
    provider = GitHubIntegrationProvider

    def setUp(self) -> None:
        super().setUp()
        self.gh_repo: Repository = self.create_repo(
            name="getsentry/sentry",
            provider="integrations:github",
            integration_id=self.integration.id,
            project=self.project,
            url="https://github.com/getsentry/sentry",
            external_id="123456",
        )
        self.code_mapping = self.create_code_mapping(
            project=self.project,
            repo=self.gh_repo,
            source_root="src/",
            stack_root="sentry/",
        )

    def test_file_with_matching_code_mapping(self) -> None:
        projects, filenames = _get_projects_and_filenames_from_source_file(
            self.organization.id, self.gh_repo.id, "src/sentry/models/user.py"
        )
        assert projects == {self.project}
        assert "sentry/models/user.py" in filenames
        assert "src/sentry/models/user.py" in filenames
        assert "models/user.py" in filenames

    def test_file_without_matching_code_mapping(self) -> None:
        _, filenames = _get_projects_and_filenames_from_source_file(
            self.organization.id, self.gh_repo.id, "other/path/file.py"
        )
        # Should still add the filename and truncated paths
        assert "other/path/file.py" in filenames
        assert "path/file.py" in filenames
        assert "file.py" in filenames


class TestGetIssuesForFile(CreateEventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.event_timestamp_start = datetime.now(UTC) - timedelta(days=NUM_DAYS_AGO)
        self.event_timestamp_end = datetime.now(UTC)

    def test_empty_projects_list(self) -> None:
        result = _get_issues_for_file(
            projects=[],
            sentry_filenames=["foo.py"],
            function_names=["test_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )
        assert result == []

    @patch("sentry.utils.snuba._snuba_pool.urlopen", side_effect=HTTPError("Snuba error"))
    def test_snuba_query_exception(self, mock_snuba: MagicMock) -> None:
        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["foo.py"],
            function_names=["test_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )
        assert result == []

    def test_basic_matching(self) -> None:
        # Create events that should match our search criteria
        event = self._create_event(
            function_names=["target_func", "other_func"],
            filenames=["test.py", "other.py"],
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],
            function_names=["target_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should find the matching issue
        assert len(result) > 0
        group_ids = [issue["group_id"] for issue in result]
        assert group.id in group_ids

    def test_filename_mismatch(self) -> None:
        # Create event with different filename
        event = self._create_event(
            function_names=["target_func"],
            filenames=["other.py"],
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],  # Different filename
            function_names=["target_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should not find the issue due to filename mismatch
        group_ids = [issue["group_id"] for issue in result]
        assert group.id not in group_ids

    def test_function_name_mismatch(self) -> None:
        # Create event with different function name
        event = self._create_event(
            function_names=["other_func"],
            filenames=["test.py"],
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],
            function_names=["target_func"],  # Different function name
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should not find the issue due to function name mismatch
        group_ids = [issue["group_id"] for issue in result]
        assert group.id not in group_ids

    def test_event_too_old(self) -> None:
        # Create old event - use a smaller offset to avoid timestamp validation errors
        event = self._create_event(
            function_names=["target_func"],
            filenames=["test.py"],
            timestamp=before_now(days=NUM_DAYS_AGO + 1).isoformat(),
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],
            function_names=["target_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should not find the old event
        group_ids = [issue["group_id"] for issue in result]
        assert group.id not in group_ids

    def test_javascript_simple(self) -> None:
        # Test with JavaScript files to ensure language-agnostic functionality
        event = self._create_event(
            function_names=["component.blue", "world"],
            filenames=["foo.js", "baz.js"],
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["baz.js"],
            function_names=["world"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should find the matching JS issue
        assert len(result) > 0
        group_ids = [issue["group_id"] for issue in result]
        assert group.id in group_ids

    def test_stackframe_limit_edge_case(self) -> None:
        # Create event with function name within the searchable stackframe range
        # The query searches the last STACKFRAME_COUNT frames (negative indices)
        # So put our target function in the last frame (which will be index -1)
        function_names = ["other_func" for _ in range(STACKFRAME_COUNT - 1)] + ["world"]
        filenames = ["other.py" for _ in range(STACKFRAME_COUNT - 1)] + ["test.py"]

        event = self._create_event(
            function_names=function_names,
            filenames=filenames,
            user_id="1",
        )
        assert event.group is not None
        group = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],
            function_names=["world"],  # Should find this in last frame
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should find the issue if the function is within stackframe limit
        group_ids = [issue["group_id"] for issue in result]
        assert group.id in group_ids

    def test_multiple_matching_issues(self) -> None:
        # Create multiple events that should match
        event = self._create_event(
            function_names=["target_func"], filenames=["test.py"], user_id="1", culprit="issue1"
        )
        assert event.group is not None
        group1 = event.group

        event = self._create_event(
            function_names=["target_func"], filenames=["test.py"], user_id="2", culprit="issue2"
        )
        assert event.group is not None
        group2 = event.group

        result = _get_issues_for_file(
            projects=[self.project],
            sentry_filenames=["test.py"],
            function_names=["target_func"],
            event_timestamp_start=self.event_timestamp_start,
            event_timestamp_end=self.event_timestamp_end,
        )

        # Should find both matching issues
        group_ids = [issue["group_id"] for issue in result]
        assert group1.id in group_ids
        assert group2.id in group_ids


@freeze_time(FROZEN_TIME)
class TestFetchIssues(IntegrationTestCase, CreateEventTestCase):
    provider = GitHubIntegrationProvider

    def setUp(self) -> None:
        super().setUp()
        self.gh_repo: Repository = self.create_repo(
            name="getsentry/sentry",
            provider="integrations:github",
            integration_id=self.integration.id,
            project=self.project,
            url="https://github.com/getsentry/sentry",
            external_id="123456",
        )
        self.code_mapping = self.create_code_mapping(
            project=self.project,
            repo=self.gh_repo,
        )

    def test_custom_max_num_issues(self) -> None:
        for caller in ("first.py", "second.py"):
            self._create_event(
                filenames=["test.py", caller], function_names=["target_function", "caller"]
            )

        assert self.gh_repo.external_id is not None
        for limit in (1, 2):
            response = fetch_issues(
                organization_id=self.organization.id,
                provider="integrations:github",
                external_id=self.gh_repo.external_id,
                owner="getsentry",
                name="sentry",
                filename="test.py",
                function_name="target_function",
                max_num_issues_per_file=limit,
            )
            assert isinstance(response, utils.SeerResponse)
            assert len(response.issues) == limit

    def test_fetch_issues_end_to_end_with_metadata_and_message(self) -> None:
        """Test end-to-end fetch_issues call to verify metadata and message fields are present."""
        # Create an event with specific data that will show up in metadata
        event = self._create_event(
            filenames=["test.py", "other.py"],
            function_names=["target_function", "other_func"],
            user_id="1",
        )
        group = event.group
        assert group is not None

        # Call fetch_issues end-to-end without mocking bulk_serialize_for_seer
        assert self.gh_repo.external_id is not None
        seer_response = fetch_issues(
            organization_id=self.organization.id,
            provider="integrations:github",
            external_id=self.gh_repo.external_id,
            owner="getsentry",
            name="sentry",
            filename="test.py",
            function_name="target_function",
            run_id=12345,
        )

        # Basic structure checks
        assert isinstance(seer_response, utils.SeerResponse)
        assert seer_response.issues == [group.id]
        assert len(seer_response.issues_full) > 0

        # Check the first issue's metadata and message
        first_issue = seer_response.issues_full[0]
        assert "metadata" in first_issue
        assert "message" in first_issue
        # Message should be present (don't check exact content since it's auto-generated)

        # Verify the metadata is non-empty and has expected content
        metadata = first_issue["metadata"]
        assert isinstance(metadata, dict)
        assert len(metadata) > 0, "metadata should not be empty"

        message = first_issue["message"]
        assert isinstance(message, str)
        assert len(message) > 0, "message should not be empty"

        # Check that the group ID matches
        assert first_issue["id"] == str(group.id)


@freeze_time(FROZEN_TIME)
class TestFetchIssuesFromRepoProjects(IntegrationTestCase, CreateEventTestCase):
    provider = GitHubIntegrationProvider

    def setUp(self) -> None:
        super().setUp()
        self.gh_repo: Repository = self.create_repo(
            name="getsentry/sentry",
            provider="integrations:github",
            integration_id=self.integration.id,
            project=self.project,
            url="https://github.com/getsentry/sentry",
            external_id="123456",
        )
        self.code_mapping = self.create_code_mapping(
            project=self.project,
            repo=self.gh_repo,
        )

    def _fetch(self, projects: list[Project]) -> list[Group]:
        assert self.gh_repo.external_id is not None
        return _fetch_issues_from_repo_projects(
            repo_projects=RepoProjects(
                organization_id=self.organization.id,
                provider="integrations:github",
                external_id=self.gh_repo.external_id,
                repo=self.gh_repo,
                repo_configs=[],
                projects=projects,
            ),
            filename="test.py",
            function_name="target_function",
        )

    def test_no_projects_found_fallback(self) -> None:
        self.code_mapping.update(source_root="unrelated/")
        event = self._create_event(filenames=["test.py"], function_names=["target_function"])

        assert self._fetch([self.project]) == [event.group]

    def test_projects_found_no_fallback(self) -> None:
        other_project = self.create_project(organization=self.organization)
        event = self._create_event(filenames=["test.py"], function_names=["target_function"])
        self._create_event(
            filenames=["test.py"], function_names=["target_function"], project_id=other_project.id
        )

        assert self._fetch([self.project, other_project]) == [event.group]

    def test_drops_projects_outside_the_authorized_repo_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)
        self.create_code_mapping(project=other_project, repo=self.gh_repo)
        event = self._create_event(filenames=["test.py"], function_names=["target_function"])
        self._create_event(
            filenames=["test.py"], function_names=["target_function"], project_id=other_project.id
        )

        assert self._fetch([self.project]) == [event.group]

    def test_fetch_issues_from_repo_projects_returns_groups(self) -> None:
        """Test that _fetch_issues_from_repo_projects returns a list of Group objects."""
        # Create a group that should match
        event = self._create_event(
            filenames=["test.py", "other.py"],
            function_names=["target_function", "other_func"],
            user_id="1",
        )
        assert event.group is not None
        expected_group = event.group

        # Get repo projects
        assert self.gh_repo.external_id is not None
        repo_projects = get_repo_and_projects(
            organization_id=self.organization.id,
            provider="integrations:github",
            external_id=self.gh_repo.external_id,
            owner="getsentry",
            name="sentry",
        )

        # Test the internal function directly with real search behavior
        # Based on existing tests, we know _get_issues_for_file works in test environment
        results = _fetch_issues_from_repo_projects(
            repo_projects=repo_projects, filename="test.py", function_name="target_function"
        )

        # Verify it returns a list of Group objects
        assert isinstance(results, list)
        assert len(results) > 0, "Expected to find at least one matching group"
        for result in results:
            assert isinstance(result, Group)

        assert expected_group.id in [result.id for result in results]

    def test_fetch_issues_from_repo_projects_empty_result(self) -> None:
        """Test that _fetch_issues_from_repo_projects returns empty list when no matches."""
        # Get repo projects but don't create any matching events
        assert self.gh_repo.external_id is not None
        repo_projects = get_repo_and_projects(
            organization_id=self.organization.id,
            provider="integrations:github",
            external_id=self.gh_repo.external_id,
            owner="getsentry",
            name="sentry",
        )

        # Test the internal function with non-matching criteria
        results = _fetch_issues_from_repo_projects(
            repo_projects=repo_projects,
            filename="nonexistent.py",
            function_name="nonexistent_function",
        )

        # Verify it returns an empty list
        assert isinstance(results, list)
        assert len(results) == 0
