from __future__ import annotations

import uuid
from unittest.mock import Mock, patch

import pytest

from sentry.models.commitcomparison import CommitComparison
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.snapshots.models import PreprodSnapshotComparison, PreprodSnapshotMetrics
from sentry.preprod.vcs.pr_comments.snapshot_tasks import (
    create_preprod_snapshot_pr_comment_task,
    get_snapshot_pr_comment_reporting_criteria,
    post_snapshot_pr_comment_task,
)
from sentry.shared_integrations.exceptions import ApiError
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test

_sentinel = object()


class SnapshotPrCommentTaskTestBase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(
            teams=[self.team], organization=self.organization, name="test_project"
        )
        self.project.update_option("sentry:preprod_snapshot_pr_comments_enabled", True)

    def _create_artifact_with_metrics(
        self,
        pr_number: int | None = 42,
        provider: str = "github",
        app_id: str = "com.example.app",
        image_count: int = 10,
        commit_comparison: CommitComparison | None | object = _sentinel,
        with_commit_comparison: bool = True,
    ) -> tuple[PreprodArtifact, PreprodSnapshotMetrics]:
        if commit_comparison is _sentinel:
            if with_commit_comparison:
                unique = str(uuid.uuid4()).replace("-", "")[:8]
                commit_comparison = CommitComparison.objects.create(
                    organization_id=self.organization.id,
                    head_sha=unique.ljust(40, "a"),
                    base_sha=unique.ljust(40, "b"),
                    provider=provider,
                    head_repo_name="owner/repo",
                    base_repo_name="owner/repo",
                    head_ref="feature/test",
                    base_ref="main",
                    pr_number=pr_number,
                )
            else:
                commit_comparison = None

        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id=app_id,
            commit_comparison=commit_comparison,
            app_name="TestApp",
            build_version="1.0.0",
            build_number=1,
        )
        metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=artifact,
            image_count=image_count,
        )

        artifact = PreprodArtifact.objects.select_related(
            "mobile_app_info",
            "commit_comparison",
            "project",
            "project__organization",
        ).get(id=artifact.id)

        return artifact, metrics


@cell_silo_test
class CreatePreprodSnapshotPrCommentTaskTest(SnapshotPrCommentTaskTestBase):
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.evaluate_snapshot_changes_by_artifact_id")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    def test_dispatches_subtask(
        self,
        mock_get_base: Mock,
        mock_format: Mock,
        mock_get_client: Mock,
        mock_evaluate_changes: Mock,
        mock_delay: Mock,
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format.return_value = "## Sentry Snapshot Testing\n..."

        artifact, metrics = self._create_artifact_with_metrics()
        mock_get_base.return_value = {artifact.id: Mock()}
        mock_evaluate_changes.return_value = {artifact.id: True}

        create_preprod_snapshot_pr_comment_task(artifact.id)

        assert artifact.commit_comparison is not None
        mock_delay.assert_called_once_with(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=artifact.commit_comparison.id,
            artifact_id=artifact.id,
            comment_body="## Sentry Snapshot Testing\n...",
        )

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_no_commit_comparison(self, mock_get_client: Mock) -> None:
        artifact, metrics = self._create_artifact_with_metrics(with_commit_comparison=False)

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_get_client.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_no_pr_number(self, mock_get_client: Mock) -> None:
        artifact, metrics = self._create_artifact_with_metrics(pr_number=None)

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_get_client.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_no_client(self, mock_get_client: Mock) -> None:
        mock_get_client.return_value = None
        artifact, metrics = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_get_client.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_no_snapshot_metrics(self, mock_get_client: Mock) -> None:
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        unique = str(uuid.uuid4()).replace("-", "")[:8]
        cc = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha=unique.ljust(40, "a"),
            base_sha=unique.ljust(40, "b"),
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
        )
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id="com.example.app",
            commit_comparison=cc,
        )

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_client.create_comment.assert_not_called()
        mock_client.update_comment.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_project_option_disabled(self, mock_get_client: Mock) -> None:
        self.project.update_option("sentry:preprod_snapshot_pr_comments_enabled", False)
        artifact, metrics = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_get_client.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_when_no_changes(self, mock_get_client: Mock, mock_format: Mock) -> None:
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        artifact, metrics = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_client.create_comment.assert_not_called()
        mock_client.update_comment.assert_not_called()
        mock_format.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_posts_when_comparison_failed(
        self, mock_get_client: Mock, mock_format: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format.return_value = "body"

        artifact, metrics = self._create_artifact_with_metrics()
        base_artifact, base_metrics = self._create_artifact_with_metrics(
            with_commit_comparison=False, app_id="com.example.base"
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.FAILED,
        )

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_delay.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_posts_when_all_images_errored(
        self, mock_get_client: Mock, mock_get_base: Mock, mock_format: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format.return_value = "body"

        artifact, metrics = self._create_artifact_with_metrics()
        base_artifact, base_metrics = self._create_artifact_with_metrics(
            with_commit_comparison=False, app_id="com.example.base"
        )
        mock_get_base.return_value = {artifact.id: base_artifact}
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_errored=3,
        )

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_delay.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_skips_nonexistent_artifact(self, mock_get_client: Mock) -> None:
        with patch("sentry.preprod.vcs.pr_comments.tasks.logger") as mock_logger:
            create_preprod_snapshot_pr_comment_task(99999)

        mock_get_client.assert_not_called()
        mock_logger.exception.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    def test_timeout_check_artifact_deleted_logs_warning(self, mock_get_client: Mock) -> None:
        with patch("sentry.preprod.vcs.pr_comments.tasks.logger") as mock_logger:
            create_preprod_snapshot_pr_comment_task(
                99999, caller="missing_base_timeout", is_timeout_check=True
            )

        mock_get_client.assert_not_called()
        mock_logger.exception.assert_not_called()
        mock_logger.warning.assert_called_once()

    def test_snapshot_pr_comment_reporting_criteria_uses_options(self) -> None:
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_added", True)
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_removed", False)
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_changed", False)
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_renamed", True)

        criteria = get_snapshot_pr_comment_reporting_criteria(self.project)

        assert criteria.added is True
        assert criteria.removed is False
        assert criteria.changed is False
        assert criteria.renamed is True

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    def test_reportable_changes_without_approval_requirement(
        self, mock_get_base: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_added", True)
        self.project.update_option("sentry:preprod_snapshot_status_checks_fail_on_added", False)

        artifact, metrics = self._create_artifact_with_metrics()
        base_artifact, base_metrics = self._create_artifact_with_metrics(
            with_commit_comparison=False, app_id="com.example.base"
        )
        mock_get_base.return_value = {artifact.id: base_artifact}
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_added=4,
        )

        create_preprod_snapshot_pr_comment_task(artifact.id)

        comment_body = mock_delay.call_args.kwargs["comment_body"]
        assert "Needs approval" not in comment_body
        assert "Changes detected" in comment_body

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    def test_disabled_status_checks_do_not_require_approval_in_comment(
        self, mock_get_base: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        self.project.update_option("sentry:preprod_snapshot_status_checks_enabled", False)
        self.project.update_option("sentry:preprod_snapshot_pr_comments_post_on_removed", True)

        artifact, metrics = self._create_artifact_with_metrics()
        base_artifact, base_metrics = self._create_artifact_with_metrics(
            with_commit_comparison=False, app_id="com.example.base"
        )
        mock_get_base.return_value = {artifact.id: base_artifact}
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_removed=1,
        )

        create_preprod_snapshot_pr_comment_task(artifact.id)

        comment_body = mock_delay.call_args.kwargs["comment_body"]
        assert "Needs approval" not in comment_body
        assert "Changes detected" in comment_body


@cell_silo_test
class CreateSnapshotPrCommentSoloTest(SnapshotPrCommentTaskTestBase):
    def _create_previous_snapshot(self, app_id: str = "com.example.app") -> None:
        prev_cc = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="prev" + "0" * 36,
            base_sha="prev" + "1" * 36,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="main",
            base_ref="main",
            pr_number=None,
        )
        prev_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            app_id=app_id,
            commit_comparison=prev_cc,
        )
        PreprodSnapshotMetrics.objects.create(preprod_artifact=prev_artifact, image_count=5)

    def _approve(self, artifact: PreprodArtifact) -> None:
        self.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_missing_base_snapshot_pr_comment")
    def test_timeout_partially_approved_posts_missing_base_comment(
        self, mock_format_missing: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_missing.return_value = "missing body"

        self._create_previous_snapshot()
        artifact, _ = self._create_artifact_with_metrics()
        self._create_artifact_with_metrics(
            app_id="com.example.other", commit_comparison=artifact.commit_comparison
        )
        self._approve(artifact)

        create_preprod_snapshot_pr_comment_task(artifact.id, is_timeout_check=True)

        mock_format_missing.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "missing body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch(
        "sentry.preprod.vcs.pr_comments.snapshot_tasks.format_approved_without_base_snapshot_pr_comment"
    )
    def test_approved_without_base_posts_approved_comment(
        self, mock_format_approved: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_approved.return_value = "approved body"

        self._create_previous_snapshot()
        artifact, _ = self._create_artifact_with_metrics()
        self._approve(artifact)

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_format_approved.assert_called_once()
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "approved body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch(
        "sentry.preprod.vcs.pr_comments.snapshot_tasks.format_approved_without_base_snapshot_pr_comment"
    )
    def test_timeout_approved_without_base_posts_approved_comment(
        self, mock_format_approved: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_approved.return_value = "approved body"

        self._create_previous_snapshot()
        artifact, _ = self._create_artifact_with_metrics()
        self._approve(artifact)

        create_preprod_snapshot_pr_comment_task(artifact.id, is_timeout_check=True)

        mock_format_approved.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "approved body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_solo_snapshot_pr_comment")
    def test_no_base_sha_posts_solo_comment(
        self, mock_format_solo: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_solo.return_value = "solo body"

        unique = str(uuid.uuid4()).replace("-", "")[:8]
        cc = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha=unique.ljust(40, "a"),
            base_sha=None,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
        )

        artifact, _ = self._create_artifact_with_metrics(commit_comparison=cc)

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_format_solo.assert_called_once()
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "solo body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_solo_snapshot_pr_comment")
    def test_first_upload_with_base_sha_posts_solo_comment(
        self, mock_format_solo: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_solo.return_value = "first upload body"

        artifact, _ = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_format_solo.assert_called_once()
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "first upload body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch(
        "sentry.preprod.vcs.pr_comments.snapshot_tasks.format_waiting_for_base_snapshot_pr_comment"
    )
    def test_base_sha_no_match_posts_waiting_comment(
        self, mock_format_waiting: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_waiting.return_value = "waiting body"

        self._create_previous_snapshot()
        artifact, _ = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id)

        mock_format_waiting.assert_called_once()
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "waiting body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_missing_base_snapshot_pr_comment")
    def test_timeout_posts_missing_base_comment(
        self, mock_format_missing: Mock, mock_get_client: Mock, mock_delay: Mock
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_missing.return_value = "missing body"

        self._create_previous_snapshot()
        artifact, _ = self._create_artifact_with_metrics()

        create_preprod_snapshot_pr_comment_task(artifact.id, is_timeout_check=True)

        mock_format_missing.assert_called_once()
        mock_delay.assert_called_once()
        assert mock_delay.call_args.kwargs["comment_body"] == "missing body"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.evaluate_snapshot_changes_by_artifact_id")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    def test_timeout_with_base_arrived_skips_update(
        self,
        mock_get_base: Mock,
        mock_format_normal: Mock,
        mock_get_client: Mock,
        mock_evaluate_changes: Mock,
        mock_delay: Mock,
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format_normal.return_value = "normal body"

        head_artifact, head_metrics = self._create_artifact_with_metrics()
        mock_get_base.return_value = {head_artifact.id: Mock()}
        mock_evaluate_changes.return_value = {head_artifact.id: True}

        create_preprod_snapshot_pr_comment_task(head_artifact.id, is_timeout_check=True)

        mock_evaluate_changes.assert_not_called()
        mock_format_normal.assert_not_called()
        mock_delay.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.post_snapshot_pr_comment_task.delay")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.evaluate_snapshot_changes_by_artifact_id")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_commit_context_client")
    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.format_snapshot_pr_comment")
    @patch("sentry.preprod.models.PreprodArtifact.get_base_artifacts_for_commit")
    def test_updates_existing_comment_when_no_changes(
        self,
        mock_get_base: Mock,
        mock_format: Mock,
        mock_get_client: Mock,
        mock_evaluate_changes: Mock,
        mock_delay: Mock,
    ) -> None:
        mock_get_client.return_value = Mock()
        mock_format.return_value = "unchanged body"

        cc = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
            extras={"pr_comments": {"snapshots": {"success": True, "comment_id": "waiting_123"}}},
        )

        head_artifact, _ = self._create_artifact_with_metrics(commit_comparison=cc)
        mock_get_base.return_value = {head_artifact.id: Mock()}
        mock_evaluate_changes.return_value = {head_artifact.id: False}

        create_preprod_snapshot_pr_comment_task(head_artifact.id)

        mock_format.assert_called_once()
        mock_delay.assert_called_once()


@cell_silo_test
class PostSnapshotPrCommentTaskTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.organization)
        self.commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
        )

    def _create_mock_github_client(self, head_sha: str | None = None) -> Mock:
        mock_client = Mock()
        mock_client.get_pull_request.return_value = {
            "head": {"sha": self.commit_comparison.head_sha if head_sha is None else head_sha}
        }
        return mock_client

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_creates_comment(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.create_comment.return_value = {"id": 99999}
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="## Sentry Snapshot Testing\n...",
        )

        mock_client.create_comment.assert_called_once_with(
            repo="owner/repo",
            issue_id="42",
            data={"body": "## Sentry Snapshot Testing\n..."},
        )

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is True
        assert snapshots["comment_id"] == "99999"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_updates_existing_comment(self, mock_get_client: Mock) -> None:
        self.commit_comparison.extras = {
            "pr_comments": {"snapshots": {"success": True, "comment_id": "existing_123"}}
        }
        self.commit_comparison.save(update_fields=["extras"])

        mock_client = self._create_mock_github_client()
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="updated body",
        )

        mock_client.update_comment.assert_called_once_with(
            repo="owner/repo",
            issue_id="42",
            comment_id="existing_123",
            data={"body": "updated body"},
        )
        mock_client.create_comment.assert_not_called()

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is True
        assert snapshots["comment_id"] == "existing_123"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_skips_comment_when_provider_head_differs(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client(head_sha="c" * 40)
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="stale body",
        )

        mock_client.create_comment.assert_not_called()
        mock_client.update_comment.assert_not_called()
        self.commit_comparison.refresh_from_db()
        assert "pr_comments" not in self.commit_comparison.extras

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_posts_comment_when_provider_head_check_fails(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.get_pull_request.side_effect = ApiError("server error", code=500)
        mock_client.create_comment.return_value = {"id": 99999}
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

        mock_client.create_comment.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_posts_comment_when_provider_response_has_null_head(
        self, mock_get_client: Mock
    ) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.get_pull_request.return_value = {"head": None}
        mock_client.create_comment.return_value = {"id": 99999}
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

        mock_client.create_comment.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_posts_comment_when_provider_response_has_empty_head_sha(
        self, mock_get_client: Mock
    ) -> None:
        mock_client = self._create_mock_github_client(head_sha="")
        mock_client.create_comment.return_value = {"id": 99999}
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

        mock_client.create_comment.assert_called_once()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_handles_api_error(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.create_comment.side_effect = ApiError("rate limited", code=429)
        mock_get_client.return_value = mock_client

        with pytest.raises(ApiError):
            post_snapshot_pr_comment_task(
                organization_id=self.organization.id,
                repo_name="owner/repo",
                provider="github",
                pr_number=42,
                commit_comparison_id=self.commit_comparison.id,
                comment_body="body",
            )

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is False
        assert snapshots["error_type"] == "api_error"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_preserves_comment_id_on_update_failure(self, mock_get_client: Mock) -> None:
        self.commit_comparison.extras = {
            "pr_comments": {"snapshots": {"success": True, "comment_id": "orig_789"}}
        }
        self.commit_comparison.save(update_fields=["extras"])

        mock_client = self._create_mock_github_client()
        mock_client.update_comment.side_effect = ApiError("server error", code=500)
        mock_get_client.return_value = mock_client

        with pytest.raises(ApiError):
            post_snapshot_pr_comment_task(
                organization_id=self.organization.id,
                repo_name="owner/repo",
                provider="github",
                pr_number=42,
                commit_comparison_id=self.commit_comparison.id,
                comment_body="body",
            )

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is False
        assert snapshots["comment_id"] == "orig_789"

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_no_comment_id_on_create_failure(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.create_comment.side_effect = ApiError("server error", code=500)
        mock_get_client.return_value = mock_client

        with pytest.raises(ApiError):
            post_snapshot_pr_comment_task(
                organization_id=self.organization.id,
                repo_name="owner/repo",
                provider="github",
                pr_number=42,
                commit_comparison_id=self.commit_comparison.id,
                comment_body="body",
            )

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is False
        assert "comment_id" not in snapshots

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_permanent_4xx_does_not_reraise(self, mock_get_client: Mock) -> None:
        mock_client = self._create_mock_github_client()
        mock_client.create_comment.side_effect = ApiError("forbidden", code=403)
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

        self.commit_comparison.refresh_from_db()
        snapshots = self.commit_comparison.extras["pr_comments"]["snapshots"]
        assert snapshots["success"] is False

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_skips_when_no_client(self, mock_get_client: Mock) -> None:
        mock_get_client.return_value = None

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

    def test_skips_when_org_not_found(self) -> None:
        post_snapshot_pr_comment_task(
            organization_id=99999,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="body",
        )

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_skips_when_commit_comparison_missing_from_locked_rows(
        self, mock_get_client: Mock
    ) -> None:
        mock_client = self._create_mock_github_client()
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=99999,
            comment_body="body",
        )

        mock_client.create_comment.assert_not_called()
        mock_client.update_comment.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_updates_current_head_when_newer_comparison_holds_comment_id(
        self, mock_get_client: Mock
    ) -> None:
        CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="c" * 40,
            base_sha="d" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
            extras={"pr_comments": {"snapshots": {"success": True, "comment_id": "sibling_55"}}},
        )

        mock_client = self._create_mock_github_client()
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="updated body",
        )

        mock_client.update_comment.assert_called_once_with(
            repo="owner/repo",
            issue_id="42",
            comment_id="sibling_55",
            data={"body": "updated body"},
        )
        mock_client.create_comment.assert_not_called()

    @patch("sentry.preprod.vcs.pr_comments.snapshot_tasks.get_github_client")
    def test_concurrent_posts_do_not_duplicate_comment(self, mock_get_client: Mock) -> None:
        cc_b = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="c" * 40,
            base_sha="d" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/test",
            base_ref="main",
            pr_number=42,
        )

        mock_client = self._create_mock_github_client()
        mock_client.get_pull_request.side_effect = [
            {"head": {"sha": self.commit_comparison.head_sha}},
            {"head": {"sha": cc_b.head_sha}},
        ]
        mock_client.create_comment.return_value = {"id": 99999}
        mock_get_client.return_value = mock_client

        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=self.commit_comparison.id,
            comment_body="first body",
        )
        post_snapshot_pr_comment_task(
            organization_id=self.organization.id,
            repo_name="owner/repo",
            provider="github",
            pr_number=42,
            commit_comparison_id=cc_b.id,
            comment_body="second body",
        )

        mock_client.create_comment.assert_called_once()
        mock_client.update_comment.assert_called_once_with(
            repo="owner/repo",
            issue_id="42",
            comment_id="99999",
            data={"body": "second body"},
        )
