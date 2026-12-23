from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import Mock, patch

import pytest

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.commitcomparison import CommitComparison
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.snapshots.models import PreprodSnapshotComparison, PreprodSnapshotMetrics
from sentry.preprod.snapshots.utils import (
    SnapshotChangeCriteria,
    evaluate_snapshot_changes_by_artifact_id,
)
from sentry.preprod.vcs.status_checks.snapshots.config import get_snapshot_approval_policy
from sentry.preprod.vcs.status_checks.snapshots.tasks import (
    _compute_snapshot_status,
    create_preprod_snapshot_status_check_task,
    post_snapshot_status_check_task,
)
from sentry.preprod.vcs.status_checks.snapshots.templates import (
    format_snapshot_status_check_messages,
)
from sentry.shared_integrations.exceptions import ApiError
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test


class SnapshotTasksTestBase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.organization)
        self.commit_comparison = self.create_commit_comparison()

    def _make_artifact_with_comparison(
        self,
        images_changed: int = 0,
        images_added: int = 0,
        images_removed: int = 0,
        images_renamed: int = 0,
        state: int = PreprodSnapshotComparison.State.SUCCESS,
    ) -> tuple[PreprodArtifact, PreprodSnapshotMetrics, PreprodSnapshotComparison]:
        artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
        )
        head_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=artifact, image_count=10
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
        )
        base_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=base_artifact, image_count=10
        )
        comparison = PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=head_metrics,
            base_snapshot_metrics=base_metrics,
            state=state,
            images_changed=images_changed,
            images_added=images_added,
            images_removed=images_removed,
            images_renamed=images_renamed,
            images_unchanged=10,
        )
        return artifact, head_metrics, comparison


def _criteria(
    *, added: bool = False, removed: bool = True, changed: bool = True, renamed: bool = False
) -> SnapshotChangeCriteria:
    return SnapshotChangeCriteria(
        added=added,
        removed=removed,
        changed=changed,
        renamed=renamed,
    )


@cell_silo_test
class SnapshotApprovalPolicyTest(SnapshotTasksTestBase):
    def test_disabled_status_checks_have_no_approval_criteria(self) -> None:
        self.project.update_option("sentry:preprod_snapshot_status_checks_enabled", False)

        policy = get_snapshot_approval_policy(self.project)

        assert policy.enabled is False
        assert policy.criteria == SnapshotChangeCriteria(
            added=False,
            removed=False,
            changed=False,
            renamed=False,
        )

    def test_enabled_status_checks_use_configured_approval_criteria(self) -> None:
        self.project.update_option("sentry:preprod_snapshot_status_checks_enabled", True)
        self.project.update_option("sentry:preprod_snapshot_status_checks_fail_on_added", True)
        self.project.update_option("sentry:preprod_snapshot_status_checks_fail_on_removed", False)
        self.project.update_option("sentry:preprod_snapshot_status_checks_fail_on_changed", False)
        self.project.update_option("sentry:preprod_snapshot_status_checks_fail_on_renamed", True)

        policy = get_snapshot_approval_policy(self.project)

        assert policy.enabled is True
        assert policy.criteria == SnapshotChangeCriteria(
            added=True,
            removed=False,
            changed=False,
            renamed=True,
        )


@cell_silo_test
class ComputeSnapshotStatusTest(SnapshotTasksTestBase):
    def _status_with_changes_map(
        self,
        artifact: PreprodArtifact,
        metrics: PreprodSnapshotMetrics,
        approvals: dict[int, PreprodComparisonApproval] | None = None,
        criteria: SnapshotChangeCriteria | None = None,
    ) -> StatusCheckStatus:
        artifacts = [artifact]
        metrics_map = {artifact.id: metrics}
        comparisons_map = {metrics.id: _get_comparison(metrics)}
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            artifacts, metrics_map, comparisons_map, criteria or _criteria()
        )
        return _compute_snapshot_status(
            artifacts, metrics_map, comparisons_map, approvals or {}, changes_map
        )

    def test_images_added_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_added=5)
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.SUCCESS

    def test_images_added_requires_action_when_flag_on(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_added=5)
        assert (
            self._status_with_changes_map(artifact, metrics, criteria=_criteria(added=True))
            == StatusCheckStatus.ACTION_REQUIRED
        )

    def test_images_removed_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_removed=3)
        assert (
            self._status_with_changes_map(artifact, metrics, criteria=_criteria(removed=False))
            == StatusCheckStatus.SUCCESS
        )

    def test_images_removed_requires_action_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_removed=3)
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.ACTION_REQUIRED

    def test_images_changed_requires_action_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_changed=2)
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.ACTION_REQUIRED

    def test_images_changed_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_changed=2)
        assert (
            self._status_with_changes_map(artifact, metrics, criteria=_criteria(changed=False))
            == StatusCheckStatus.SUCCESS
        )

    def test_images_renamed_ignored_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_renamed=1)
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.SUCCESS

    def test_images_renamed_requires_action_when_flag_on(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_renamed=1)
        assert (
            self._status_with_changes_map(artifact, metrics, criteria=_criteria(renamed=True))
            == StatusCheckStatus.ACTION_REQUIRED
        )

    def test_failed_comparison_fails_without_approval(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(
            state=PreprodSnapshotComparison.State.FAILED
        )
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.FAILURE

    def test_failed_comparison_succeeds_when_approved(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(
            state=PreprodSnapshotComparison.State.FAILED
        )
        approval = self.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )
        assert (
            self._status_with_changes_map(artifact, metrics, approvals={artifact.id: approval})
            == StatusCheckStatus.SUCCESS
        )

    def test_no_changes_succeeds(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison()
        assert self._status_with_changes_map(artifact, metrics) == StatusCheckStatus.SUCCESS

    def test_failed_comparison_takes_precedence_over_needs_approval(self) -> None:
        changed, changed_metrics, changed_comparison = self._make_artifact_with_comparison(
            images_changed=2
        )
        failed, failed_metrics, failed_comparison = self._make_artifact_with_comparison(
            state=PreprodSnapshotComparison.State.FAILED
        )
        status = _compute_snapshot_status(
            [changed, failed],
            {changed.id: changed_metrics, failed.id: failed_metrics},
            {changed_metrics.id: changed_comparison, failed_metrics.id: failed_comparison},
            {},
            {changed.id: True, failed.id: False},
        )
        assert status == StatusCheckStatus.FAILURE


@cell_silo_test
class EvaluateSnapshotChangesByArtifactIdTest(SnapshotTasksTestBase):
    def test_added_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_added=5)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(),
        )
        assert not any(changes_map.values())

    def test_added_detected_when_flag_on(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_added=5)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(added=True),
        )
        assert changes_map[artifact.id] is True

    def test_removed_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_removed=3)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(removed=False),
        )
        assert not any(changes_map.values())

    def test_removed_detected_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_removed=3)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(),
        )
        assert changes_map[artifact.id] is True

    def test_changed_detected_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_changed=2)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(),
        )
        assert changes_map[artifact.id] is True

    def test_changed_ignored_when_flag_off(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_changed=2)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(changed=False),
        )
        assert not any(changes_map.values())

    def test_renamed_ignored_by_default(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_renamed=1)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(),
        )
        assert not any(changes_map.values())

    def test_renamed_detected_when_flag_on(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison(images_renamed=1)
        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: _get_comparison(metrics)},
            _criteria(renamed=True),
        )
        assert changes_map[artifact.id] is True


@cell_silo_test
class SnapshotStatusCheckWithSkippedTest(SnapshotTasksTestBase):
    def _make_comparison_and_format(
        self,
        images_changed: int = 0,
        images_skipped: int = 0,
        images_unchanged: int = 0,
    ) -> tuple[str, str]:
        artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        head_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=artifact, image_count=10
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        PreprodSnapshotMetrics.objects.create(preprod_artifact=base_artifact, image_count=10)
        comparison = PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=head_metrics,
            base_snapshot_metrics=PreprodSnapshotMetrics.objects.get(
                preprod_artifact=base_artifact
            ),
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=images_changed,
            images_skipped=images_skipped,
            images_unchanged=images_unchanged,
        )
        has_changes = images_changed > 0
        status = StatusCheckStatus.FAILURE if has_changes else StatusCheckStatus.SUCCESS
        _, subtitle, summary = format_snapshot_status_check_messages(
            artifacts=[artifact],
            snapshot_metrics_map={artifact.id: head_metrics},
            comparisons_map={head_metrics.id: comparison},
            overall_status=status,
            base_artifact_map={artifact.id: base_artifact},
            changes_map={artifact.id: has_changes},
            project=self.project,
        )
        return subtitle, summary

    def test_changes_with_skipped_in_subtitle_and_summary(self) -> None:
        subtitle, summary = self._make_comparison_and_format(
            images_changed=2, images_skipped=50, images_unchanged=3
        )

        assert "2 changed" in subtitle
        assert "50 skipped" in subtitle
        assert "3 unchanged" in subtitle
        assert "Skipped" in summary
        assert "50" in summary

    def test_no_changes_with_skipped(self) -> None:
        subtitle, _ = self._make_comparison_and_format(images_skipped=300, images_unchanged=5)

        assert subtitle == "No changes detected, 300 skipped"

    def test_skipped_does_not_require_approval(self) -> None:
        artifact, metrics, _ = self._make_artifact_with_comparison()
        comparison = _get_comparison(metrics)
        comparison.images_skipped = 100
        comparison.save(update_fields=["images_skipped"])

        changes_map = evaluate_snapshot_changes_by_artifact_id(
            [artifact],
            {artifact.id: metrics},
            {metrics.id: comparison},
            _criteria(),
        )
        assert changes_map[artifact.id] is False

        status = _compute_snapshot_status(
            [artifact], {artifact.id: metrics}, {metrics.id: comparison}, {}, changes_map
        )
        assert status == StatusCheckStatus.SUCCESS


def _get_comparison(metrics: PreprodSnapshotMetrics) -> PreprodSnapshotComparison:
    return PreprodSnapshotComparison.objects.get(head_snapshot_metrics=metrics)


TASK_MODULE = "sentry.preprod.vcs.status_checks.snapshots.tasks"


@cell_silo_test
class PostSnapshotStatusCheckTaskTest(TestCase):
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
        )
        self.artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
            state=PreprodArtifact.ArtifactState.PROCESSED,
        )

    def _call_task(self, **overrides: Any) -> None:
        defaults: dict[str, Any] = {
            "preprod_artifact_id": self.artifact.id,
            "status": StatusCheckStatus.SUCCESS.value,
            "title": "Snapshots",
            "subtitle": "No changes",
            "summary": "All good",
            "external_id": str(self.artifact.id),
            "started_at_iso": self.artifact.date_added.isoformat(),
            "completed_at_iso": self.artifact.date_updated.isoformat(),
            "target_url": "https://sentry.io/test",
            "approve_action_identifier": None,
        }
        defaults.update(overrides)
        post_snapshot_status_check_task(**defaults)

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_success(self, mock_get_client: Mock, mock_get_provider: Mock) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_123"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        self._call_task()

        mock_provider.create_status_check.assert_called_once()
        self.artifact.refresh_from_db()
        assert self.artifact.extras is not None
        checks = self.artifact.extras["posted_status_checks"]["snapshots"]
        assert checks["success"] is True
        assert checks["check_id"] == "check_123"

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_api_error_records_failure_and_reraises(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.side_effect = ApiError("rate limited", code=429)
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        with pytest.raises(ApiError):
            self._call_task()

        self.artifact.refresh_from_db()
        assert self.artifact.extras is not None
        checks = self.artifact.extras["posted_status_checks"]["snapshots"]
        assert checks["success"] is False
        assert checks["error_type"] == "api_error"

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_null_check_id_records_failure(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = None
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        self._call_task()

        self.artifact.refresh_from_db()
        assert self.artifact.extras is not None
        checks = self.artifact.extras["posted_status_checks"]["snapshots"]
        assert checks["success"] is False

    def test_nonexistent_artifact_returns_early(self) -> None:
        self._call_task(preprod_artifact_id=99999)

    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_no_client_returns_early(self, mock_get_client: Mock) -> None:
        mock_get_client.return_value = (None, None)
        self._call_task()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_permanent_4xx_does_not_reraise(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.side_effect = ApiError("not found", code=404)
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        self._call_task()

        self.artifact.refresh_from_db()
        assert self.artifact.extras is not None
        checks = self.artifact.extras["posted_status_checks"]["snapshots"]
        assert checks["success"] is False

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_no_provider_returns_early(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = None
        self._call_task()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_skips_stale_in_progress_when_comparison_succeeded(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        head_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=self.artifact, image_count=10
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        base_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=head_metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=0,
            images_unchanged=10,
        )

        self._call_task(status=StatusCheckStatus.IN_PROGRESS.value)

        mock_provider.create_status_check.assert_not_called()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_allows_in_progress_when_comparison_still_pending(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_456"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        head_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=self.artifact, image_count=10
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        base_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=head_metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.PROCESSING,
            images_changed=0,
            images_unchanged=10,
        )

        self._call_task(status=StatusCheckStatus.IN_PROGRESS.value)

        mock_provider.create_status_check.assert_called_once()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_failure_and_action_required_suppressed_when_newer_sibling_succeeded(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_should_not_post"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        newer_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
            app_id=self.artifact.app_id,
            build_configuration=self.artifact.build_configuration,
        )
        newer_head = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_artifact, image_count=10
        )
        newer_base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        newer_base = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=newer_head,
            base_snapshot_metrics=newer_base,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=0,
            images_unchanged=10,
        )

        self._call_task(status=StatusCheckStatus.FAILURE.value)
        self._call_task(status=StatusCheckStatus.ACTION_REQUIRED.value)

        mock_provider.create_status_check.assert_not_called()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_action_required_suppressed_when_newer_sibling_comparison_failed(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_should_not_post"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        newer_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
            app_id=self.artifact.app_id,
            build_configuration=self.artifact.build_configuration,
        )
        newer_head = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_artifact, image_count=10
        )
        newer_base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        newer_base = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=newer_head,
            base_snapshot_metrics=newer_base,
            state=PreprodSnapshotComparison.State.FAILED,
        )

        self._call_task(status=StatusCheckStatus.ACTION_REQUIRED.value)

        mock_provider.create_status_check.assert_not_called()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_failure_posted_when_no_newer_successful_sibling(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_789"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        self._call_task(status=StatusCheckStatus.FAILURE.value)

        mock_provider.create_status_check.assert_called_once()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_failure_posted_when_successful_sibling_is_older(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_older_sibling"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        older_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
            app_id=self.artifact.app_id,
            build_configuration=self.artifact.build_configuration,
        )
        older_head = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=older_artifact, image_count=10
        )
        older_base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        older_base = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=older_base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=older_head,
            base_snapshot_metrics=older_base,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=0,
            images_unchanged=10,
        )
        PreprodArtifact.objects.filter(id=older_artifact.id).update(
            date_added=self.artifact.date_added - timedelta(hours=1)
        )

        self._call_task(status=StatusCheckStatus.FAILURE.value)

        mock_provider.create_status_check.assert_called_once()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_failure_posted_when_newer_sibling_still_in_progress(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_in_progress_sibling"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        newer_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
            app_id=self.artifact.app_id,
            build_configuration=self.artifact.build_configuration,
        )
        newer_head = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_artifact, image_count=10
        )
        newer_base_artifact = self.create_preprod_artifact(
            project=self.project, commit_comparison=self.commit_comparison
        )
        newer_base = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=newer_head,
            base_snapshot_metrics=newer_base,
            state=PreprodSnapshotComparison.State.PROCESSING,
        )

        self._call_task(status=StatusCheckStatus.FAILURE.value)

        # A still-in-flight newer sibling must NOT suppress the failure; it posts its own
        # result when it finishes. Suppressing on PROCESSING/PENDING risks a hung newer
        # attempt swallowing this failure forever.
        mock_provider.create_status_check.assert_called_once()

    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_failure_posted_when_newer_success_is_in_different_project(
        self, mock_get_client: Mock, mock_get_provider: Mock
    ) -> None:
        mock_provider = Mock()
        mock_provider.create_status_check.return_value = "check_cross_project"
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = mock_provider

        # CommitComparison is org-scoped (no project column), so a different project in the
        # same org building the same repo/SHA shares this commit_comparison. A success there
        # must NOT suppress THIS project's legitimate failure check.
        other_project = self.create_project(organization=self.organization)
        newer_artifact = self.create_preprod_artifact(
            project=other_project,
            commit_comparison=self.commit_comparison,
            app_id=self.artifact.app_id,
            build_configuration=self.artifact.build_configuration,
        )
        newer_head = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_artifact, image_count=10
        )
        newer_base_artifact = self.create_preprod_artifact(
            project=other_project, commit_comparison=self.commit_comparison
        )
        newer_base = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=newer_base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=newer_head,
            base_snapshot_metrics=newer_base,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=0,
            images_unchanged=10,
        )

        self._call_task(status=StatusCheckStatus.FAILURE.value)

        # Cross-project success is not a supersede: this project's failure must still post.
        mock_provider.create_status_check.assert_called_once()


@cell_silo_test
class CreateSnapshotStatusCheckGracePeriodTest(SnapshotTasksTestBase):
    def _create_solo_head_artifact(self) -> PreprodArtifact:
        commit_comparison = self.create_commit_comparison(
            head_sha="head123" + "0" * 33,
            base_sha="base456" + "0" * 33,
            head_repo_name="getsentry/sentry",
            provider="github",
        )
        artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=commit_comparison,
            app_id="com.example.app",
        )
        PreprodSnapshotMetrics.objects.create(preprod_artifact=artifact, image_count=10)

        prev_comparison = self.create_commit_comparison(
            head_sha="prev123" + "0" * 33,
            base_sha="prev456" + "0" * 33,
            head_repo_name="getsentry/sentry",
            provider="github",
        )
        prev_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=prev_comparison,
            app_id="com.example.app",
        )
        PreprodSnapshotMetrics.objects.create(preprod_artifact=prev_artifact, image_count=10)

        return artifact

    def _approve(self, artifact: PreprodArtifact) -> None:
        self.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_missing_base_partially_approved_posts_failure(
        self, mock_get_client: Mock, mock_get_provider: Mock, mock_post_task: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()
        artifact = self._create_solo_head_artifact()
        sibling = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=artifact.commit_comparison,
            app_id="com.example.other",
        )
        PreprodSnapshotMetrics.objects.create(preprod_artifact=sibling, image_count=10)
        self._approve(artifact)

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
        )

        mock_post_task.delay.assert_called_once()
        call_kwargs = mock_post_task.delay.call_args[1]
        assert call_kwargs["status"] == StatusCheckStatus.FAILURE.value

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    @patch(f"{TASK_MODULE}.update_preprod_snapshot_vcs")
    def test_missing_base_approved_posts_success_without_timeout(
        self,
        mock_update_vcs: Mock,
        mock_get_client: Mock,
        mock_get_provider: Mock,
        mock_post_task: Mock,
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()
        artifact = self._create_solo_head_artifact()
        self._approve(artifact)

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="approval_endpoint",
        )

        mock_post_task.delay.assert_called_once()
        call_kwargs = mock_post_task.delay.call_args[1]
        assert call_kwargs["status"] == StatusCheckStatus.SUCCESS.value
        assert call_kwargs["subtitle"] == "Approved without base snapshots"
        assert call_kwargs["approve_action_identifier"] is None
        mock_update_vcs.assert_not_called()

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_missing_base_timeout_approved_posts_success(
        self, mock_get_client: Mock, mock_get_provider: Mock, mock_post_task: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()
        artifact = self._create_solo_head_artifact()
        self._approve(artifact)

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
        )

        mock_post_task.delay.assert_called_once()
        call_kwargs = mock_post_task.delay.call_args[1]
        assert call_kwargs["status"] == StatusCheckStatus.SUCCESS.value
        assert call_kwargs["subtitle"] == "Approved without base snapshots"

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    @patch(f"{TASK_MODULE}.update_preprod_snapshot_vcs")
    def test_missing_base_first_attempt_posts_in_progress(
        self,
        mock_update_vcs: Mock,
        mock_get_client: Mock,
        mock_get_provider: Mock,
        mock_post_task: Mock,
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()

        artifact = self._create_solo_head_artifact()

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="test",
        )

        mock_post_task.delay.assert_called_once()
        call_kwargs = mock_post_task.delay.call_args[1]
        assert call_kwargs["status"] == StatusCheckStatus.IN_PROGRESS.value

        mock_update_vcs.assert_called_once_with(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
            countdown=600,
        )

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_missing_base_timeout_posts_failure(
        self, mock_get_client: Mock, mock_get_provider: Mock, mock_post_task: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()

        artifact = self._create_solo_head_artifact()

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
        )

        mock_post_task.delay.assert_called_once()
        call_kwargs = mock_post_task.delay.call_args[1]
        assert call_kwargs["status"] == StatusCheckStatus.FAILURE.value

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_timeout_with_base_arrived_skips_update(
        self, mock_get_client: Mock, mock_get_provider: Mock, mock_post_task: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()

        artifact = self._create_solo_head_artifact()
        metrics = PreprodSnapshotMetrics.objects.get(preprod_artifact=artifact)

        base_cc = self.create_commit_comparison(
            head_sha="base456" + "0" * 33,
            head_repo_name="getsentry/sentry",
            provider="github",
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=base_cc,
            app_id="com.example.app",
        )
        base_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=base_artifact,
            image_count=10,
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_changed=0,
            images_added=0,
            images_removed=0,
            images_renamed=0,
            images_unchanged=10,
            images_skipped=0,
        )

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
        )

        mock_get_client.assert_not_called()
        mock_get_provider.assert_not_called()
        mock_post_task.delay.assert_not_called()

    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.update_preprod_snapshot_vcs")
    def test_missing_base_schedules_timeout_without_github_integration(
        self, mock_update_vcs: Mock, mock_post_task: Mock
    ) -> None:
        artifact = self._create_solo_head_artifact()

        create_preprod_snapshot_status_check_task(
            preprod_artifact_id=artifact.id,
            caller="test",
        )

        mock_update_vcs.assert_called_once_with(
            preprod_artifact_id=artifact.id,
            caller="missing_base_timeout",
            is_timeout_check=True,
            countdown=600,
        )
        mock_post_task.delay.assert_not_called()


@cell_silo_test
class CreateSnapshotStatusCheckStatusChangedWebhookTest(SnapshotTasksTestBase):
    def _create_artifact(self, with_snapshot_metrics: bool = True) -> PreprodArtifact:
        artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=self.commit_comparison,
        )
        if with_snapshot_metrics:
            self.create_preprod_snapshot_metrics(preprod_artifact=artifact, image_count=10)
        return artifact

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_sent_without_github_integration(self, mock_broadcast: Mock) -> None:
        artifact = self._create_artifact()

        create_preprod_snapshot_status_check_task(preprod_artifact_id=artifact.id)

        mock_broadcast.delay.assert_called_once()
        call_kwargs = mock_broadcast.delay.call_args.kwargs
        assert call_kwargs["event_name"] == "status_changed"
        assert call_kwargs["organization_id"] == self.organization.id
        assert call_kwargs["payload"]["buildId"] == str(artifact.id)
        assert call_kwargs["payload"]["featureType"] == "snapshots"

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_not_sent_when_status_checks_disabled(self, mock_broadcast: Mock) -> None:
        self.project.update_option("sentry:preprod_snapshot_status_checks_enabled", False)
        artifact = self._create_artifact()

        create_preprod_snapshot_status_check_task(preprod_artifact_id=artifact.id)

        mock_broadcast.delay.assert_not_called()

    @patch("sentry.preprod.size_analysis.webhooks.broadcast_webhooks_for_organization")
    def test_not_sent_without_snapshot_metrics(self, mock_broadcast: Mock) -> None:
        artifact = self._create_artifact(with_snapshot_metrics=False)

        create_preprod_snapshot_status_check_task(preprod_artifact_id=artifact.id)

        mock_broadcast.delay.assert_not_called()


@cell_silo_test
class CreateSnapshotStatusCheckTargetUrlTest(SnapshotTasksTestBase):
    @patch(f"{TASK_MODULE}.post_snapshot_status_check_task")
    @patch(f"{TASK_MODULE}.get_status_check_provider")
    @patch(f"{TASK_MODULE}.get_status_check_client")
    def test_target_url_includes_selected_types(
        self, mock_get_client: Mock, mock_get_provider: Mock, mock_post_task: Mock
    ) -> None:
        mock_get_client.return_value = (Mock(), Mock())
        mock_get_provider.return_value = Mock()

        head_cc = self.create_commit_comparison(
            head_sha="head123" + "0" * 33,
            base_sha="base456" + "0" * 33,
            head_repo_name="getsentry/sentry",
            provider="github",
        )
        artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=head_cc,
            app_id="com.example.app",
        )
        metrics = PreprodSnapshotMetrics.objects.create(preprod_artifact=artifact, image_count=10)
        base_cc = self.create_commit_comparison(
            head_sha="base456" + "0" * 33,
            head_repo_name="getsentry/sentry",
            provider="github",
        )
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            commit_comparison=base_cc,
            app_id="com.example.app",
        )
        base_metrics = PreprodSnapshotMetrics.objects.create(
            preprod_artifact=base_artifact, image_count=10
        )
        PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            state=PreprodSnapshotComparison.State.SUCCESS,
            images_added=1,
            images_changed=2,
            images_unchanged=10,
        )

        create_preprod_snapshot_status_check_task(preprod_artifact_id=artifact.id)

        mock_post_task.delay.assert_called_once()
        assert mock_post_task.delay.call_args[1]["target_url"].endswith(
            f"/preprod/snapshots/{artifact.id}?selectedTypes=added,changed"
        )
