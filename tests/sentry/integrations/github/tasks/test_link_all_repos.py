from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
import responses
from django.db import IntegrityError

from sentry.constants import ObjectStatus
from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.github.tasks.link_all_repos import link_all_repos
from sentry.integrations.source_code_management.metrics import LinkAllReposHaltReason
from sentry.integrations.source_code_management.repo_sync_status import (
    FEATURE,
    RepoSyncOk,
    RepoSyncTrigger,
    get_status,
)
from sentry.integrations.types import EventLifecycleOutcome
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_failure_metric, assert_halt_metric, assert_slo_metric
from sentry.testutils.cases import IntegrationTestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test


@control_silo_test
@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
class LinkAllReposTestCase(IntegrationTestCase):
    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def _add_responses(self) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=200,
            json={
                "total_count": 2,
                "repositories": [
                    {
                        "id": 1,
                        "full_name": "getsentry/sentry",
                        "pushed_at": "2026-12-01T10:00:00Z",
                    },
                    {
                        "id": 2,
                        "full_name": "getsentry/snuba",
                    },
                ],
            },
        )

    @responses.activate
    def test_saves_last_push_on_connect(self, _: MagicMock) -> None:
        self._add_responses()

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            last_pushes = dict(Repository.objects.values_list("name", "last_pushed_at"))
        assert last_pushes == {
            "getsentry/sentry": datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
            "getsentry/snuba": None,
        }

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos_inactive_integration(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.integration.update(status=ObjectStatus.DISABLED)

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        assert_slo_metric(mock_record, EventLifecycleOutcome.FAILURE)
        assert_failure_metric(mock_record, LinkAllReposHaltReason.MISSING_INTEGRATION.value)

    @with_feature(FEATURE)
    @responses.activate
    def test_install_reports_repo_sync_status(self, _: MagicMock) -> None:
        self._add_responses()

        with patch.object(link_all_repos, "apply_async") as mock_link_all_repos:
            GitHubIntegrationProvider().post_install(
                integration=self.integration,
                organization=serialize_rpc_organization(
                    self.organization, include_projects=False, include_teams=False
                ),
                extra={},
            )

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="syncing", trigger=RepoSyncTrigger.INSTALL
        )

        link_all_repos(**mock_link_all_repos.call_args.kwargs["kwargs"])

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="done", trigger=RepoSyncTrigger.INSTALL
        )

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos(self, mock_record: MagicMock, _: MagicMock) -> None:
        self._add_responses()

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.all().order_by("name")
        assert len(repos) == 2

        for repo in repos:
            assert repo.organization_id == self.organization.id
            assert repo.provider == "integrations:github"

        assert repos[0].name == "getsentry/sentry"
        assert repos[1].name == "getsentry/snuba"

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.SUCCESS

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos_api_response_keyerror(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=200,
            json={
                "total_count": 2,
                "repositories": [
                    {
                        "full_name": "getsentry/sentry",
                    },
                    {
                        "id": 2,
                        "full_name": "getsentry/snuba",
                    },
                ],
            },
        )

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.all()
        assert len(repos) == 1

        assert repos[0].organization_id == self.organization.id
        assert repos[0].provider == "integrations:github"

        assert repos[0].name == "getsentry/snuba"

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.HALTED
        assert_halt_metric(
            mock_record, LinkAllReposHaltReason.REPOSITORY_NOT_CREATED.value
        )  # should be halt because it didn't complete successfully

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos_api_response_keyerror_single_repo(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=200,
            json={
                "total_count": 2,
                "repositories": [
                    {
                        "full_name": "getsentry/sentry",
                    },
                ],
            },
        )

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.all()
        assert len(repos) == 0

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.HALTED
        assert_halt_metric(mock_record, LinkAllReposHaltReason.REPOSITORY_NOT_CREATED.value)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos_missing_integration(self, mock_record: MagicMock, _: MagicMock) -> None:
        link_all_repos(
            integration_key=self.key,
            integration_id=0,
            organization_id=self.organization.id,
        )

        assert_slo_metric(mock_record, EventLifecycleOutcome.FAILURE)
        assert_failure_metric(mock_record, LinkAllReposHaltReason.MISSING_INTEGRATION.value)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_all_repos_missing_organization(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=0,
        )

        assert_slo_metric(mock_record, EventLifecycleOutcome.FAILURE)
        assert_failure_metric(mock_record, LinkAllReposHaltReason.MISSING_ORGANIZATION.value)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_link_all_repos_api_error(self, mock_record: MagicMock, _: MagicMock) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=400,
        )

        with pytest.raises(ApiError):
            link_all_repos(
                integration_key=self.key,
                integration_id=self.integration.id,
                organization_id=self.organization.id,
            )

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.FAILURE

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_link_all_repos_api_error_rate_limited(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=400,
            json={
                "message": "API rate limit exceeded",
                "documentation_url": "https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting",
            },
        )

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.HALTED
        assert_halt_metric(mock_record, LinkAllReposHaltReason.RATE_LIMITED.value)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.models.Repository.objects.create")
    @responses.activate
    def test_link_all_repos_repo_creation_error(
        self, mock_repo: MagicMock, mock_record: MagicMock, _: MagicMock
    ) -> None:
        mock_repo.side_effect = IntegrityError

        self._add_responses()

        link_all_repos(
            integration_key=self.key,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        assert len(mock_record.mock_calls) == 2
        start, end = mock_record.mock_calls
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert end.args[0] == EventLifecycleOutcome.HALTED
        assert_halt_metric(mock_record, LinkAllReposHaltReason.REPOSITORY_NOT_CREATED.value)
