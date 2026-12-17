from __future__ import annotations

import uuid
from datetime import timedelta
from hashlib import sha1
from typing import cast
from unittest.mock import MagicMock, Mock, _patch, patch

import responses
from django.core.files.base import ContentFile
from django.test import override_settings
from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.commitcomparison import CommitComparison
from sentry.models.files.fileblob import FileBlob
from sentry.models.repository import Repository
from sentry.preprod.models import PreprodArtifact, PreprodArtifactSizeMetrics
from sentry.preprod.quotas import SIZE_ENABLED_KEY, SIZE_ENABLED_QUERY_KEY
from sentry.preprod.size_analysis.models import AppComponent, SizeAnalysisResults
from sentry.preprod.tasks import assemble_preprod_artifact_size_analysis
from sentry.preprod.vcs.status_checks.size.tasks import (
    create_preprod_status_check_task,
)
from sentry.preprod.vcs.status_checks.utils import StatusCheckErrorType
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.auth import generate_service_request_signature
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import cell_silo_test
from sentry.utils import json


@cell_silo_test
class CreatePreprodStatusCheckTaskTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(
            teams=[self.team], organization=self.organization, name="test_project"
        )

    def _create_preprod_artifact(
        self,
        state: int = PreprodArtifact.ArtifactState.PROCESSED,
        with_commit_comparison: bool = True,
        error_message: str | None = None,
        app_id: str = "com.example.app",
        unique_shas: bool = True,
    ) -> PreprodArtifact:
        """Helper to create PreprodArtifact with optional CommitComparison."""
        preprod_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=state,
            error_message=error_message,
            app_id=app_id,
        )

        if with_commit_comparison:
            # Generate unique SHAs if requested to avoid constraint violations
            if unique_shas:
                unique_suffix = str(uuid.uuid4()).replace("-", "")[:8]
                head_sha = unique_suffix.ljust(40, "a")  # Pad with 'a' to make 40 chars
                base_sha = unique_suffix.ljust(40, "b")  # Pad with 'b' to make 40 chars
            else:
                head_sha = "a" * 40
                base_sha = "b" * 40

            commit_comparison = CommitComparison.objects.create(
                organization_id=self.organization.id,
                head_sha=head_sha,
                base_sha=base_sha,
                provider="github",
                head_repo_name="owner/repo",
                base_repo_name="owner/repo",
                head_ref="feature/test",
                base_ref="main",
            )
            preprod_artifact.commit_comparison = commit_comparison
            preprod_artifact.save()

        return preprod_artifact

    def _create_working_status_check_setup(
        self, preprod_artifact: PreprodArtifact
    ) -> tuple[Mock, Mock, _patch[MagicMock], _patch[MagicMock]]:
        """Helper to mock a working status check setup with GitHub integration."""
        # Create repository that matches the commit comparison
        repository = Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=123,
        )

        # Mock the status check client and provider chain
        mock_client = Mock()
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_12345"

        patcher_client = patch(
            "sentry.preprod.vcs.status_checks.size.tasks.get_status_check_client",
            return_value=(mock_client, repository),
        )
        patcher_provider = patch(
            "sentry.preprod.vcs.status_checks.size.tasks.get_status_check_provider",
            return_value=mock_provider,
        )

        return mock_client, mock_provider, patcher_client, patcher_provider

    def _create_no_api_calls_setup(self) -> tuple[Mock, Mock, _patch[MagicMock], _patch[MagicMock]]:
        """Helper to mock setup for tests that expect no API calls to be made."""
        mock_client = Mock()
        mock_provider = Mock()

        patcher_client = patch(
            "sentry.preprod.vcs.status_checks.size.tasks.get_status_check_client",
            return_value=(mock_client, None),
        )
        patcher_provider = patch(
            "sentry.preprod.vcs.status_checks.size.tasks.get_status_check_provider",
            return_value=mock_provider,
        )

        return mock_client, mock_provider, patcher_client, patcher_provider

    def test_create_preprod_status_check_task_nonexistent_artifact(self) -> None:
        """Test task handles nonexistent PreprodArtifact gracefully and makes no API calls."""
        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(99999)  # Nonexistent ID

            # Verify no API calls were made since artifact doesn't exist
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_no_commit_comparison(self) -> None:
        """Test task returns early when PreprodArtifact has no CommitComparison and makes no API calls."""
        preprod_artifact = self._create_preprod_artifact(with_commit_comparison=False)
        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made since there's no commit comparison
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_missing_git_info(self) -> None:
        """Test task handles missing git info in CommitComparison and makes no API calls."""
        preprod_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.app",
        )

        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="",  # Empty string instead of None to avoid constraint violation
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )
        preprod_artifact.commit_comparison = commit_comparison
        preprod_artifact.save()

        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made due to missing git info
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_missing_head_repo_name(self) -> None:
        """Test task handles missing head_repo_name in CommitComparison and makes no API calls."""
        preprod_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.app",
        )

        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="",  # Empty string instead of None to avoid constraint violation
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )
        preprod_artifact.commit_comparison = commit_comparison
        preprod_artifact.save()

        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made due to missing head_repo_name
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_no_repository_integration(self) -> None:
        """Test task handles missing repository integration gracefully and makes no API calls."""
        preprod_artifact = self._create_preprod_artifact()

        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made due to missing repository integration
            mock_provider.create_status_check.assert_not_called()

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_status_changed_webhook_sent_without_github_integration(
        self, mock_broadcast: MagicMock
    ) -> None:
        preprod_artifact = self._create_preprod_artifact()

        create_preprod_status_check_task(preprod_artifact.id)

        mock_broadcast.delay.assert_called_once()
        call_kwargs = mock_broadcast.delay.call_args.kwargs
        assert call_kwargs["resource_name"] == "preprod_artifact"
        assert call_kwargs["event_name"] == "status_changed"
        assert call_kwargs["organization_id"] == self.organization.id
        assert call_kwargs["payload"]["buildId"] == str(preprod_artifact.id)

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_status_changed_webhook_not_sent_when_status_checks_disabled(
        self, mock_broadcast: MagicMock
    ) -> None:
        self.project.update_option("sentry:preprod_size_status_checks_enabled", False)
        preprod_artifact = self._create_preprod_artifact()

        create_preprod_status_check_task(preprod_artifact.id)

        mock_broadcast.delay.assert_not_called()

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_status_changed_webhook_not_sent_without_commit_comparison(
        self, mock_broadcast: MagicMock
    ) -> None:
        preprod_artifact = self._create_preprod_artifact(with_commit_comparison=False)

        create_preprod_status_check_task(preprod_artifact.id)

        mock_broadcast.delay.assert_not_called()

    def test_create_preprod_status_check_task_repository_no_integration_id(self) -> None:
        """Test task handles repository with no integration_id and makes no API calls."""
        preprod_artifact = self._create_preprod_artifact()

        # Create repository without integration
        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=cast("int", None),
        )

        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made due to missing integration_id
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_unsupported_provider(self) -> None:
        """Test task handles unsupported VCS provider gracefully and makes no API calls."""
        preprod_artifact = self._create_preprod_artifact()
        # Change provider to unsupported one (GitLab is not supported)
        commit_comparison = cast("CommitComparison", preprod_artifact.commit_comparison)
        commit_comparison.provider = "gitlab"
        commit_comparison.save()

        _, mock_provider, client_patch, provider_patch = self._create_no_api_calls_setup()

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

            # Verify no API calls were made due to unsupported provider
            mock_provider.create_status_check.assert_not_called()

    def test_create_preprod_status_check_task_all_artifact_states(self) -> None:
        """Test task handles all valid artifact states and creates correct status checks."""
        test_cases = [
            (PreprodArtifact.ArtifactState.UPLOADING, StatusCheckStatus.IN_PROGRESS, None),
            (PreprodArtifact.ArtifactState.UPLOADED, StatusCheckStatus.IN_PROGRESS, None),
            (PreprodArtifact.ArtifactState.PROCESSED, StatusCheckStatus.SUCCESS, None),
            (PreprodArtifact.ArtifactState.FAILED, StatusCheckStatus.FAILURE, "Test error message"),
        ]

        for artifact_state, expected_status, error_message in test_cases:
            with self.subTest(state=artifact_state.name):
                preprod_artifact = self._create_preprod_artifact(
                    state=artifact_state,
                    error_message=error_message,
                    app_id=f"com.test.{artifact_state.name.lower()}",
                )

                if artifact_state == PreprodArtifact.ArtifactState.PROCESSED:
                    PreprodArtifactSizeMetrics.objects.create(
                        preprod_artifact=preprod_artifact,
                        metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                        state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
                        min_download_size=1024 * 1024,
                        max_download_size=1024 * 1024,
                        min_install_size=2 * 1024 * 1024,
                        max_install_size=2 * 1024 * 1024,
                    )
                else:
                    # In production, size metrics are created at artifact creation time
                    PreprodArtifactSizeMetrics.objects.create(
                        preprod_artifact=preprod_artifact,
                        metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                        state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
                    )

                _, mock_provider, client_patch, provider_patch = (
                    self._create_working_status_check_setup(preprod_artifact)
                )

                with client_patch, provider_patch:
                    with self.tasks():
                        create_preprod_status_check_task(preprod_artifact.id)

                mock_provider.create_status_check.assert_called_once()
                call_kwargs = mock_provider.create_status_check.call_args.kwargs

                assert call_kwargs["repo"] == "owner/repo"
                assert (
                    call_kwargs["sha"]
                    == cast("CommitComparison", preprod_artifact.commit_comparison).head_sha
                )
                assert call_kwargs["title"] == "Size Analysis"

                # When no rules are configured, all statuses are converted to NEUTRAL.
                # When rules exist, actual status is preserved.
                assert call_kwargs["status"] == StatusCheckStatus.NEUTRAL

                if expected_status == StatusCheckStatus.SUCCESS:
                    # SUCCESS only when processed AND has completed size metrics
                    assert "1 component" in call_kwargs["subtitle"]
                elif expected_status == StatusCheckStatus.IN_PROGRESS:
                    assert "1 component processing" in call_kwargs["subtitle"]
                elif expected_status == StatusCheckStatus.FAILURE:
                    assert "1 component errored" in call_kwargs["subtitle"]

                assert call_kwargs["summary"]  # Just check it exists
                assert call_kwargs["external_id"] == str(preprod_artifact.id)

    def test_create_preprod_status_check_task_api_failure_handling(self) -> None:
        """Test task handles status check API failures gracefully."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            preprod_artifact
        )

        # TODO(telkins): come up with a better error case
        mock_provider.create_status_check.return_value = None  # Simulate API failure

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

        # Verify API was called but task completed without exception
        mock_provider.create_status_check.assert_called_once()

    def test_create_preprod_status_check_task_multiple_artifacts_same_commit(self) -> None:
        """Test task handles multiple artifacts for the same commit (monorepo scenario)."""
        # Create base commit comparison (represents the previous commit)
        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="main",
            base_ref="main~1",
        )

        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        # Create multiple artifacts for the same commit (monorepo scenario)
        # Also create corresponding base artifacts to exercise _fetch_base_size_metrics batching
        artifacts = []
        for i in range(3):
            # Create base artifact for comparison
            base_artifact = Factories.create_preprod_artifact(
                project=self.project,
                state=PreprodArtifact.ArtifactState.PROCESSED,
                app_id=f"com.example.app{i}",
                build_version="0.9.0",
                build_number=i,
                commit_comparison=base_commit_comparison,
            )
            PreprodArtifactSizeMetrics.objects.create(
                preprod_artifact=base_artifact,
                metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
                min_download_size=900 * 1024,
                max_download_size=900 * 1024,
                min_install_size=1800 * 1024,
                max_install_size=1800 * 1024,
            )

            # Create head artifact
            artifact = Factories.create_preprod_artifact(
                project=self.project,
                state=PreprodArtifact.ArtifactState.PROCESSED,
                app_id=f"com.example.app{i}",
                build_version="1.0.0",
                build_number=i + 1,
                commit_comparison=commit_comparison,
            )
            PreprodArtifactSizeMetrics.objects.create(
                preprod_artifact=artifact,
                metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
                min_download_size=1024 * 1024,
                max_download_size=1024 * 1024,
                min_install_size=2 * 1024 * 1024,
                max_install_size=2 * 1024 * 1024,
            )
            artifacts.append(artifact)

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            artifacts[0]
        )

        with client_patch, provider_patch:
            with self.tasks():
                # Call with just one artifact ID - it should find all sibling artifacts
                create_preprod_status_check_task(artifacts[0].id)

        mock_provider.create_status_check.assert_called_once()
        call_kwargs = mock_provider.create_status_check.call_args.kwargs

        assert call_kwargs["title"] == "Size Analysis"
        assert (
            call_kwargs["subtitle"] == "3 components analyzed"
        )  # All processed with completed metrics

        summary = call_kwargs["summary"]
        assert "com.example.app0" in summary
        assert "com.example.app1" in summary
        assert "com.example.app2" in summary

    def test_create_preprod_status_check_task_mixed_states_monorepo(self) -> None:
        """Test task handles mixed artifact states in monorepo scenario."""
        from sentry.preprod.models import PreprodArtifactSizeMetrics

        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        processed_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.processed",
            commit_comparison=commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=processed_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        uploading_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.UPLOADING,
            app_id="com.example.uploading",
            commit_comparison=commit_comparison,
        )
        # In production, size metrics are created at artifact creation time
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=uploading_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
        )

        failed_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.FAILED,
            app_id="com.example.failed",
            error_message="Upload timeout",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=failed_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            processed_artifact
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(processed_artifact.id)

        mock_provider.create_status_check.assert_called_once()
        call_kwargs = mock_provider.create_status_check.call_args.kwargs

        assert call_kwargs["title"] == "Size Analysis"
        assert (
            call_kwargs["subtitle"]
            == "1 component analyzed, 1 component processing, 1 component errored"
        )
        # With no rules configured, status is always NEUTRAL.
        assert call_kwargs["status"] == StatusCheckStatus.NEUTRAL

        summary = call_kwargs["summary"]
        assert "com.example.processed" in summary
        assert "com.example.uploading" in summary
        assert "com.example.failed" in summary
        assert "Upload timeout" in summary

    @responses.activate
    def test_create_preprod_status_check_task_github_permission_error(self) -> None:
        """Test task handles GitHub permission errors without retrying."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="123",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=403,
            json={
                "message": "Resource not accessible by integration",
                "documentation_url": "https://docs.github.com/rest/checks/runs#create-a-check-run",
            },
        )

        with self.tasks():
            try:
                create_preprod_status_check_task(preprod_artifact.id)
                assert False, "Expected IntegrationConfigurationError to be raised"
            except IntegrationConfigurationError as e:
                assert "GitHub App lacks permissions" in str(e)
                assert "required permissions" in str(e)

        # Verify no retries due to ignore policy
        assert len(responses.calls) == 1
        assert (
            responses.calls[0].request.url == "https://api.github.com/repos/owner/repo/check-runs"
        )

    @responses.activate
    def test_create_preprod_status_check_task_github_non_permission_403(self) -> None:
        """Test task re-raises non-permission 403 errors (allows retry for transient issues)."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="456",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        # 403 error that's NOT permission-related (should re-raise to allow retry)
        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=403,
            json={
                "message": "Repository is temporarily unavailable",
            },
        )

        with self.tasks():
            # Should re-raise ApiForbiddenError (not convert to IntegrationConfigurationError)
            # This allows the task system to retry in case it's a transient issue
            try:
                create_preprod_status_check_task(preprod_artifact.id)
                assert False, "Expected ApiForbiddenError to be raised"
            except Exception as e:
                assert e.__class__.__name__ == "ApiForbiddenError"
                assert "temporarily unavailable" in str(e)

        assert len(responses.calls) == 1
        assert (
            responses.calls[0].request.url == "https://api.github.com/repos/owner/repo/check-runs"
        )

    @responses.activate
    def test_create_preprod_status_check_task_github_400_error(self) -> None:
        """Test task converts 400 errors to IntegrationConfigurationError (no retry)."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="789",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=400,
            json={
                "message": "Invalid request",
                "errors": [{"field": "head_sha", "code": "invalid"}],
            },
        )

        with self.tasks():
            try:
                create_preprod_status_check_task(preprod_artifact.id)
                assert False, "Expected IntegrationConfigurationError to be raised"
            except IntegrationConfigurationError as e:
                assert "400 client error" in str(e)

        # Verify no retries
        assert len(responses.calls) == 1

    @responses.activate
    def test_create_preprod_status_check_task_github_429_error(self) -> None:
        """Test task allows 429 rate limit errors to retry"""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="999",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=429,
            json={
                "message": "API rate limit exceeded",
                "documentation_url": "https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting",
            },
        )

        with self.tasks():
            # 429 should be re-raised as ApiRateLimitedError (not converted to IntegrationConfigurationError)
            # This allows the task system to retry with backoff
            try:
                create_preprod_status_check_task(preprod_artifact.id)
                assert False, "Expected ApiRateLimitedError to be raised"
            except Exception as e:
                assert e.__class__.__name__ == "ApiRateLimitedError"
                assert "rate limit" in str(e).lower()

        assert len(responses.calls) == 1

    @responses.activate
    def test_create_preprod_status_check_task_github_403_rate_limit_error(self) -> None:
        """Test task converts 403 rate limit errors to ApiRateLimitedError (allows retry).

        GitHub sometimes returns 403 instead of 429 for rate limiting. This test ensures
        that 403 errors with "rate limit exceeded" message are treated as rate limit errors.
        """
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="403-rate-limit",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=403,
            json={
                "message": "API rate limit exceeded for installation ID 12345",
                "documentation_url": "https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting",
            },
        )

        with self.tasks():
            try:
                create_preprod_status_check_task(preprod_artifact.id)
                assert False, "Expected ApiRateLimitedError to be raised"
            except Exception as e:
                assert e.__class__.__name__ == "ApiRateLimitedError"
                assert "rate limit" in str(e).lower()

        assert len(responses.calls) == 1

    @responses.activate
    def test_create_preprod_status_check_task_truncates_long_summary(self) -> None:
        """Test task truncates summary when it exceeds GitHub's byte limit."""
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        artifacts = []
        for i in range(150):
            long_app_id = f"com.example.very.long.app.identifier.number.{i}" + "x" * 200
            artifact = PreprodArtifact.objects.create(
                date_expires=before_now(days=-90),
                project=self.project,
                state=PreprodArtifact.ArtifactState.FAILED,
                app_id=long_app_id,
                error_message=f"This is a very long error message that will contribute to the summary size. Error #{i}: "
                + "y" * 500,
                commit_comparison=commit_comparison,
            )
            artifacts.append(artifact)

        # In production, size metrics are created at artifact creation time
        PreprodArtifactSizeMetrics.objects.bulk_create(
            [
                PreprodArtifactSizeMetrics(
                    preprod_artifact=a,
                    metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                    state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
                )
                for a in artifacts
            ]
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="test-truncation",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=201,
            json={"id": 12345, "status": "completed"},
        )

        with self.tasks():
            create_preprod_status_check_task(artifacts[0].id)

        assert len(responses.calls) == 1
        request_body = responses.calls[0].request.body

        payload = json.loads(request_body)
        summary = payload["output"]["summary"]

        assert summary is not None
        summary_bytes = len(summary.encode("utf-8"))

        assert summary_bytes <= 65535, f"Summary has {summary_bytes} bytes, exceeds GitHub limit"
        assert summary.endswith("..."), "Truncated summary should end with '...'"

    @responses.activate
    def test_create_preprod_status_check_task_github_enterprise(self) -> None:
        """Test that status checks work with GitHub Enterprise integration."""
        commit_comparison = self.create_commit_comparison(
            organization=self.organization,
            provider="github_enterprise",
            head_repo_name="Test-Organization/foo",
        )

        preprod_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.ghe",
            commit_comparison=commit_comparison,
        )

        self.create_preprod_artifact_size_metrics(preprod_artifact=preprod_artifact)

        integration = self.create_integration(
            organization=self.organization,
            external_id="ghe-1",
            provider="github_enterprise",
            metadata={
                "access_token": "test_token",
                "expires_at": "2099-01-01T00:00:00Z",
                "domain_name": "github.example.org/Test-Organization",
                "account_type": "Organization",
                "installation_id": "install_id_1",
                "installation": {
                    "client_id": "client_id",
                    "client_secret": "client_secret",
                    "id": "2",
                    "name": "test-app",
                    "private_key": "private_key",
                    "url": "github.example.org",
                    "webhook_secret": "webhook_secret",
                    "verify_ssl": True,
                },
            },
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="Test-Organization/foo",
            provider="integrations:github_enterprise",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://github.example.org/api/v3/repos/Test-Organization/foo/check-runs",
            status=201,
            json={"id": 12345, "status": "completed"},
        )

        with (
            patch(
                "sentry.integrations.github_enterprise.client.get_jwt",
                return_value="jwt_token_1",
            ),
            patch(
                "sentry.integrations.github_enterprise.integration.get_jwt",
                return_value="jwt_token_1",
            ),
        ):
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

        assert len(responses.calls) == 1
        assert (
            responses.calls[0].request.url
            == "https://github.example.org/api/v3/repos/Test-Organization/foo/check-runs"
        )

        request_body = json.loads(responses.calls[0].request.body)
        assert request_body["head_sha"] == commit_comparison.head_sha

    def test_sibling_deduplication_after_reprocessing(self) -> None:
        """Test that get_sibling_artifacts_for_commit() deduplicates by (app_id, artifact_type, build_configuration_id).

        When artifacts are reprocessed (e.g., CI retry), new artifacts are created
        with the same (app_id, artifact_type, build_configuration_id). This test verifies that the sibling lookup
        returns only one artifact per combination to prevent duplicate rows in status checks.
        """
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/reprocess-test",
            base_ref="main",
        )

        ios_old = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.ios",
            app_name="iOS App Old",
            build_version="1.0.0",
            build_number=1,
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=ios_old,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        android_old = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            app_id="com.example.android",
            app_name="Android App Old",
            build_version="1.0.0",
            build_number=1,
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=android_old,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        later_time = timezone.now() + timedelta(hours=1)

        ios_new = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.ios",
            app_name="iOS App New",
            build_version="1.0.0",
            build_number=2,
            commit_comparison=commit_comparison,
        )
        ios_new.date_added = later_time
        ios_new.save(update_fields=["date_added"])
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=ios_new,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        android_new = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            app_id="com.example.android",
            app_name="Android App New",
            build_version="1.0.0",
            build_number=2,
            commit_comparison=commit_comparison,
        )
        android_new.date_added = later_time
        android_new.save(update_fields=["date_added"])
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=android_new,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        siblings_from_ios_new = list(ios_new.get_sibling_artifacts_for_commit())
        assert len(siblings_from_ios_new) == 2, (
            f"Expected 2 siblings (one per app_id/artifact_type/build_config combo), got {len(siblings_from_ios_new)}. "
            f"Deduplication should prevent showing all 4 artifacts."
        )

        sibling_ids_from_ios_new = {s.id for s in siblings_from_ios_new}
        assert ios_new.id in sibling_ids_from_ios_new, (
            "Triggering artifact (ios_new) should be included in its own app_id group"
        )
        assert android_old.id in sibling_ids_from_ios_new, (
            "For other app_ids, should use earliest artifact (android_old, not android_new)"
        )

        siblings_from_android_new = list(android_new.get_sibling_artifacts_for_commit())
        assert len(siblings_from_android_new) == 2

        sibling_ids_from_android_new = {s.id for s in siblings_from_android_new}
        assert android_new.id in sibling_ids_from_android_new, (
            "Triggering artifact (android_new) should be included in its own app_id group"
        )
        assert ios_old.id in sibling_ids_from_android_new, (
            "For other app_ids, should use earliest artifact (ios_old, not ios_new)"
        )

        siblings_from_ios_old = list(ios_old.get_sibling_artifacts_for_commit())
        assert len(siblings_from_ios_old) == 2
        sibling_ids_from_ios_old = {s.id for s in siblings_from_ios_old}
        assert ios_old.id in sibling_ids_from_ios_old
        assert android_old.id in sibling_ids_from_ios_old

    def test_sibling_deduplication_with_same_app_id_different_platforms(self) -> None:
        """Test that iOS and Android builds with the same app_id are not deduplicated.

        Users can upload both Android and iOS builds with the same app_id (e.g., "com.example.app").
        This test verifies that the sibling lookup returns both platform artifacts even if they
        share the same app_id, because deduplication is by (app_id, artifact_type).
        """
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="c" * 40,
            base_sha="d" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/cross-platform",
            base_ref="main",
        )

        same_app_id = "com.example.multiplatform"

        ios_artifact = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id=same_app_id,
            app_name="Multiplatform App (iOS)",
            build_version="1.0.0",
            build_number=1,
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=ios_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        android_artifact = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            app_id=same_app_id,
            app_name="Multiplatform App (Android)",
            build_version="1.0.0",
            build_number=1,
            commit_comparison=commit_comparison,
        )
        android_artifact.date_added = timezone.now() + timedelta(seconds=1)
        android_artifact.save(update_fields=["date_added"])
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=android_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        siblings_from_ios = list(ios_artifact.get_sibling_artifacts_for_commit())
        assert len(siblings_from_ios) == 2, (
            f"Expected 2 siblings (iOS + Android with same app_id), got {len(siblings_from_ios)}. "
            f"Both platforms should be included even with the same app_id."
        )

        sibling_ids_from_ios = {s.id for s in siblings_from_ios}
        assert ios_artifact.id in sibling_ids_from_ios, (
            "iOS artifact should be included in siblings"
        )
        assert android_artifact.id in sibling_ids_from_ios, (
            "Android artifact should be included even with same app_id (different platform)"
        )

        siblings_from_android = list(android_artifact.get_sibling_artifacts_for_commit())
        assert len(siblings_from_android) == 2

        sibling_ids_from_android = {s.id for s in siblings_from_android}
        assert android_artifact.id in sibling_ids_from_android
        assert ios_artifact.id in sibling_ids_from_android

        later_time = timezone.now() + timedelta(hours=1)
        ios_artifact_new = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id=same_app_id,
            app_name="Multiplatform App (iOS v2)",
            build_version="1.0.0",
            build_number=2,
            commit_comparison=commit_comparison,
        )
        ios_artifact_new.date_added = later_time
        ios_artifact_new.save(update_fields=["date_added"])
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=ios_artifact_new,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        siblings_from_ios_new = list(ios_artifact_new.get_sibling_artifacts_for_commit())
        assert len(siblings_from_ios_new) == 2, (
            f"Expected 2 siblings after iOS reprocessing, got {len(siblings_from_ios_new)}. "
            f"Should show 1 iOS (newest) + 1 Android (only one)."
        )

        sibling_ids_from_ios_new = {s.id for s in siblings_from_ios_new}
        assert ios_artifact_new.id in sibling_ids_from_ios_new, (
            "New iOS artifact should be included (triggering artifact)"
        )
        assert android_artifact.id in sibling_ids_from_ios_new, (
            "Original Android should still be included"
        )
        assert ios_artifact.id not in sibling_ids_from_ios_new, (
            "Old iOS artifact should be deduplicated (not the triggering artifact)"
        )

    def test_posted_status_check_success(self) -> None:
        """Test that successful status check posts are recorded in artifact extras."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            preprod_artifact
        )
        mock_provider.create_status_check.return_value = "check_12345"

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

        preprod_artifact.refresh_from_db()
        assert preprod_artifact.extras is not None
        assert "posted_status_checks" in preprod_artifact.extras
        assert "size" in preprod_artifact.extras["posted_status_checks"]
        assert preprod_artifact.extras["posted_status_checks"]["size"]["success"] is True
        assert preprod_artifact.extras["posted_status_checks"]["size"]["check_id"] == "check_12345"

    def test_posted_status_check_failure_null_check_id(self) -> None:
        """Test that failed status check posts (null check_id) are recorded in artifact extras."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            preprod_artifact
        )
        mock_provider.create_status_check.return_value = None  # Simulate API returning no check_id

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

        preprod_artifact.refresh_from_db()
        assert preprod_artifact.extras is not None
        assert "posted_status_checks" in preprod_artifact.extras
        assert "size" in preprod_artifact.extras["posted_status_checks"]
        assert preprod_artifact.extras["posted_status_checks"]["size"]["success"] is False
        assert (
            preprod_artifact.extras["posted_status_checks"]["size"]["error_type"]
            == StatusCheckErrorType.UNKNOWN.value
        )

    @responses.activate
    def test_posted_status_check_failure_integration_error(self) -> None:
        """Test that integration errors during status check creation are recorded in artifact extras."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        integration = self.create_integration(
            organization=self.organization,
            external_id="test-integration-error",
            provider="github",
            metadata={"access_token": "test_token", "expires_at": "2099-01-01T00:00:00Z"},
        )

        Repository.objects.create(
            organization_id=self.organization.id,
            name="owner/repo",
            provider="integrations:github",
            integration_id=integration.id,
        )

        responses.add(
            responses.POST,
            "https://api.github.com/repos/owner/repo/check-runs",
            status=403,
            json={
                "message": "Resource not accessible by integration",
                "documentation_url": "https://docs.github.com/rest/checks/runs#create-a-check-run",
            },
        )

        with self.tasks():
            try:
                create_preprod_status_check_task(preprod_artifact.id)
            except IntegrationConfigurationError:
                pass  # Expected

        preprod_artifact.refresh_from_db()
        assert preprod_artifact.extras is not None
        assert "posted_status_checks" in preprod_artifact.extras
        assert "size" in preprod_artifact.extras["posted_status_checks"]
        assert preprod_artifact.extras["posted_status_checks"]["size"]["success"] is False
        assert (
            preprod_artifact.extras["posted_status_checks"]["size"]["error_type"]
            == StatusCheckErrorType.INTEGRATION_ERROR.value
        )

    def test_posted_status_check_preserves_existing_extras(self) -> None:
        """Test that recording status check result preserves other fields in extras."""
        preprod_artifact = self._create_preprod_artifact(
            state=PreprodArtifact.ArtifactState.PROCESSED
        )
        preprod_artifact.extras = {"existing_field": "existing_value", "another_field": 123}
        preprod_artifact.save()

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=2 * 1024 * 1024,
            max_install_size=2 * 1024 * 1024,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            preprod_artifact
        )
        mock_provider.create_status_check.return_value = "check_67890"

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(preprod_artifact.id)

        preprod_artifact.refresh_from_db()
        assert preprod_artifact.extras is not None
        # Verify existing fields are preserved
        assert preprod_artifact.extras["existing_field"] == "existing_value"
        assert preprod_artifact.extras["another_field"] == 123
        # Verify new field is added
        assert "posted_status_checks" in preprod_artifact.extras
        assert "size" in preprod_artifact.extras["posted_status_checks"]
        assert preprod_artifact.extras["posted_status_checks"]["size"]["success"] is True
        assert preprod_artifact.extras["posted_status_checks"]["size"]["check_id"] == "check_67890"

    def test_with_rules_configured_preserves_actual_status(self) -> None:
        """Test that actual status is preserved when rules are configured.

        When users configure rules, they want to see the real status (IN_PROGRESS, FAILURE, SUCCESS)
        instead of having it converted to NEUTRAL.
        """
        # Configure a rule for this project (high threshold so it won't trigger)
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            '[{"id": "rule1", "metric": "install_size", "measurement": "absolute", "value": 100000000000}]',
        )

        test_cases = [
            (PreprodArtifact.ArtifactState.UPLOADING, StatusCheckStatus.IN_PROGRESS),
            (PreprodArtifact.ArtifactState.FAILED, StatusCheckStatus.FAILURE),
            (PreprodArtifact.ArtifactState.PROCESSED, StatusCheckStatus.SUCCESS),
        ]

        for artifact_state, expected_status in test_cases:
            with self.subTest(state=artifact_state.name, expected=expected_status.name):
                preprod_artifact = self._create_preprod_artifact(
                    state=artifact_state,
                    error_message=(
                        "Error" if artifact_state == PreprodArtifact.ArtifactState.FAILED else None
                    ),
                    app_id=f"com.test.rules.{artifact_state.name.lower()}",
                )

                if artifact_state == PreprodArtifact.ArtifactState.PROCESSED:
                    PreprodArtifactSizeMetrics.objects.create(
                        preprod_artifact=preprod_artifact,
                        metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                        state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
                        min_download_size=1024 * 1024,
                        max_download_size=1024 * 1024,
                        min_install_size=2 * 1024 * 1024,
                        max_install_size=2 * 1024 * 1024,
                    )
                else:
                    # In production, size metrics are created at artifact creation time
                    PreprodArtifactSizeMetrics.objects.create(
                        preprod_artifact=preprod_artifact,
                        metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                        state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
                    )

                _, mock_provider, client_patch, provider_patch = (
                    self._create_working_status_check_setup(preprod_artifact)
                )

                with client_patch, provider_patch:
                    with self.tasks():
                        create_preprod_status_check_task(preprod_artifact.id)

                mock_provider.create_status_check.assert_called_once()
                call_kwargs = mock_provider.create_status_check.call_args.kwargs
                assert call_kwargs["status"] == expected_status

    def test_skipped_artifacts_not_included_in_status_check(self) -> None:
        """SKIPPED artifacts are filtered out from the status check."""
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        valid = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.valid",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=valid,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_download_size=1024,
            max_install_size=2048,
        )

        skipped = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.skipped",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=skipped,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.SKIPPED,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            valid
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(valid.id)

            mock_provider.create_status_check.assert_called_once()
            kwargs = mock_provider.create_status_check.call_args.kwargs
            assert "com.valid" in kwargs["summary"]
            assert "com.skipped" not in kwargs["summary"]

    def test_all_skipped_artifacts_shows_neutral_status(self) -> None:
        """NEUTRAL status check posted when all artifacts are SKIPPED."""
        artifact = self._create_preprod_artifact(state=PreprodArtifact.ArtifactState.PROCESSED)
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.SKIPPED,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            artifact
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(artifact.id)

            mock_provider.create_status_check.assert_called_once()
            kwargs = mock_provider.create_status_check.call_args.kwargs
            assert kwargs["status"] == StatusCheckStatus.NEUTRAL
            assert "skipped" in kwargs["subtitle"].lower()
            assert "Configure" in kwargs["summary"]
            assert kwargs["completed_at"] is not None

    def test_no_quota_shows_neutral_status(self) -> None:
        """NO_QUOTA artifacts trigger neutral status with quota exceeded message."""
        artifact = self._create_preprod_artifact(state=PreprodArtifact.ArtifactState.PROCESSED)
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            artifact
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(artifact.id)

            mock_provider.create_status_check.assert_called_once()
            kwargs = mock_provider.create_status_check.call_args.kwargs
            assert kwargs["status"] == StatusCheckStatus.NEUTRAL
            assert "Quota exceeded" in kwargs["subtitle"]
            assert "No quota available" in kwargs["summary"]

    def test_skipped_triggering_artifact_uses_sibling_url(self) -> None:
        """When triggering artifact is SKIPPED, target_url points to a non-SKIPPED sibling."""
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        skipped = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.skipped",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=skipped,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.SKIPPED,
        )

        valid = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.valid",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=valid,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_download_size=1024,
            max_install_size=2048,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            skipped
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(skipped.id)

            kwargs = mock_provider.create_status_check.call_args.kwargs
            assert f"/size/{valid.id}" in kwargs["target_url"]
            assert f"/size/{skipped.id}" not in kwargs["target_url"]

    def test_snapshot_only_artifact_not_counted_as_processing(self) -> None:
        """Snapshot-only artifacts (no artifact_type, no size metrics) should be excluded."""
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        size_artifact = Factories.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.app",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=size_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_download_size=1024,
            max_install_size=2048,
        )

        # Snapshot artifact: UPLOADED state, no artifact_type, no size metrics
        PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.UPLOADED,
            app_id="com.example.snapshot",
            commit_comparison=commit_comparison,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            size_artifact
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(size_artifact.id)

            mock_provider.create_status_check.assert_called_once()
            kwargs = mock_provider.create_status_check.call_args.kwargs
            assert "1 component analyzed" in kwargs["subtitle"]
            assert "processing" not in kwargs["subtitle"]

    def test_uploading_artifact_with_size_metrics_not_excluded(self) -> None:
        """An UPLOADING artifact with size metrics should still be counted (not filtered out)."""
        commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
        )

        # Normal artifact still in UPLOADING state but with size metrics already created
        uploading_artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.UPLOADING,
            app_id="com.example.uploading",
            commit_comparison=commit_comparison,
        )
        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=uploading_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
        )

        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            uploading_artifact
        )

        with client_patch, provider_patch:
            with self.tasks():
                create_preprod_status_check_task(uploading_artifact.id)

            mock_provider.create_status_check.assert_called_once()
            kwargs = mock_provider.create_status_check.call_args.kwargs
            # The artifact is still UPLOADING, so should show as processing
            assert "processing" in kwargs["subtitle"]

    def _create_build_with_absolute_rule(self) -> tuple[PreprodArtifact, Mock]:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            '[{"id": "rule1", "metric": "install_size", "measurement": "absolute", "value": 1000}]',
        )
        artifact = self._create_preprod_artifact(state=PreprodArtifact.ArtifactState.UPLOADED)
        self.create_preprod_artifact_size_metrics(
            artifact, state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING
        )
        _, mock_provider, client_patch, provider_patch = self._create_working_status_check_setup(
            artifact
        )
        self.enterContext(client_patch)
        self.enterContext(provider_patch)
        return artifact, mock_provider

    def _send_update(self, artifact: PreprodArtifact) -> list[str]:
        url = (
            f"/api/0/internal/{self.organization.slug}/{self.project.slug}"
            f"/files/preprodartifacts/{artifact.id}/update/"
        )
        body = json.dumps({"artifact_type": 1, "app_id": "com.example.app"}).encode()
        signature = generate_service_request_signature(url, body, ["test-secret-key"], "Launchpad")
        with override_settings(LAUNCHPAD_RPC_SHARED_SECRET=["test-secret-key"]), self.tasks():
            response = self.client.put(
                url,
                data=body,
                content_type="application/json",
                HTTP_AUTHORIZATION=f"rpcsignature {signature}",
            )
        assert response.status_code == 200
        return response.json()["requestedFeatures"]

    def _assert_ineligible_update_posts_neutral(
        self,
        artifact: PreprodArtifact,
        mock_provider: Mock,
        error_code: PreprodArtifactSizeMetrics.ErrorCode,
    ) -> None:
        assert "size_analysis" not in self._send_update(artifact)

        size_metrics = PreprodArtifactSizeMetrics.objects.get(preprod_artifact=artifact)
        assert size_metrics.state == PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN
        assert size_metrics.error_code == error_code
        mock_provider.create_status_check.assert_called_once()
        assert (
            mock_provider.create_status_check.call_args.kwargs["status"]
            == StatusCheckStatus.NEUTRAL
        )

    def _assert_eligible_analysis_posts_action_required(
        self,
        artifact: PreprodArtifact,
        mock_provider: Mock,
        error_code: PreprodArtifactSizeMetrics.ErrorCode | None,
    ) -> None:
        assert "size_analysis" in self._send_update(artifact)
        mock_provider.create_status_check.reset_mock()

        content = (
            SizeAnalysisResults(
                analysis_duration=1.5,
                download_size=1000,
                install_size=2000,
                app_components=[
                    AppComponent(
                        component_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                        name="Main App",
                        app_id="com.example.app",
                        path="/",
                        download_size=1000,
                        install_size=2000,
                    )
                ],
            )
            .json()
            .encode()
        )
        blob = FileBlob.from_file_with_organization(ContentFile(content), self.organization)
        with self.tasks():
            assemble_preprod_artifact_size_analysis(
                org_id=self.organization.id,
                project_id=self.project.id,
                checksum=sha1(content).hexdigest(),
                chunks=[blob.checksum],
                artifact_id=artifact.id,
            )

        size_metrics = PreprodArtifactSizeMetrics.objects.get(preprod_artifact=artifact)
        assert size_metrics.state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED
        assert size_metrics.error_code == error_code
        mock_provider.create_status_check.assert_called()
        assert (
            mock_provider.create_status_check.call_args.kwargs["status"]
            == StatusCheckStatus.ACTION_REQUIRED
        )

    def test_over_limit_build_requires_action(self) -> None:
        artifact, mock_provider = self._create_build_with_absolute_rule()

        self._assert_eligible_analysis_posts_action_required(artifact, mock_provider, None)

    def test_over_limit_build_requires_action_after_no_quota(self) -> None:
        artifact, mock_provider = self._create_build_with_absolute_rule()

        with patch("sentry.preprod.quotas.has_size_quota", return_value=False):
            self._assert_ineligible_update_posts_neutral(
                artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA
            )

        self._assert_eligible_analysis_posts_action_required(
            artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA
        )

    def test_over_limit_build_requires_action_after_size_disabled(self) -> None:
        artifact, mock_provider = self._create_build_with_absolute_rule()

        self.project.update_option(SIZE_ENABLED_KEY, False)
        self._assert_ineligible_update_posts_neutral(
            artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.SKIPPED
        )
        self.project.update_option(SIZE_ENABLED_KEY, True)

        self._assert_eligible_analysis_posts_action_required(
            artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.SKIPPED
        )

    def test_over_limit_build_requires_action_after_size_filtered(self) -> None:
        artifact, mock_provider = self._create_build_with_absolute_rule()

        self.project.update_option(SIZE_ENABLED_QUERY_KEY, "app_id:com.example.none")
        self._assert_ineligible_update_posts_neutral(
            artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.SKIPPED
        )
        self.project.update_option(SIZE_ENABLED_QUERY_KEY, "")

        self._assert_eligible_analysis_posts_action_required(
            artifact, mock_provider, PreprodArtifactSizeMetrics.ErrorCode.SKIPPED
        )
