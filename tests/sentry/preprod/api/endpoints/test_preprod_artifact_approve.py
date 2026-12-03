from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.preprod.analytics import PreprodStatusCheckApprovalCreatedEvent
from sentry.preprod.api.models.project_preprod_build_details_models import (
    SizeInfoCompleted,
    transform_preprod_artifact_to_build_details,
)
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodComparisonApproval,
)
from sentry.preprod.size_analysis.status import get_size_status
from sentry.preprod.snapshots.models import PreprodSnapshotComparison, PreprodSnapshotMetrics
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.vcs.pr_comments.size_tasks import (
    RULES_OPTION_KEY as PR_COMMENT_RULES_OPTION_KEY,
)
from sentry.preprod.vcs.status_checks.size.rules import (
    ENABLED_OPTION_KEY,
    RULES_OPTION_KEY,
    get_status_check_rules,
)
from sentry.preprod.vcs.status_checks.size.tasks import evaluate_size_and_format_messages
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.analytics import (
    assert_any_analytics_event,
    assert_not_analytics_event,
)
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

APPROVE_MODULE = "sentry.preprod.api.endpoints.preprod_artifact_approve"
HIGH_LIMIT_RULES = (
    '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 100000000000}]'
)
LOW_LIMIT_RULES = '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 1}]'
DIFF_RULES = '[{"id": "r1", "metric": "install_size", "measurement": "absolute_diff", "value": 100000000000}]'
GROWTH_RULES = (
    '[{"id": "r1", "metric": "install_size", "measurement": "absolute_diff", "value": 1}]'
)


class OrganizationPreprodArtifactApproveTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = self.create_user()
        self.org = self.create_organization(owner=self.owner)
        self.org.flags.allow_joinleave = False
        self.org.save()

        self.team_a = self.create_team(organization=self.org, slug="team-a")
        self.team_b = self.create_team(organization=self.org, slug="team-b")

        self.project_b = self.create_project(organization=self.org, teams=[self.team_b])
        self.artifact = self.create_preprod_artifact(project=self.project_b)

        self.outsider = self.create_user(is_superuser=False)
        self.create_member(
            user=self.outsider, organization=self.org, role="member", teams=[self.team_a]
        )

    def _approve_url(self, artifact_id: int) -> str:
        return reverse(
            "sentry-api-0-organization-preprod-artifact-approve",
            args=[self.org.slug, artifact_id],
        )

    def test_approve_returns_404_for_member_without_project_access(
        self,
    ) -> None:
        self.login_as(user=self.outsider)

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "size"},
            format="json",
        )

        assert response.status_code == 404

    @patch(f"{APPROVE_MODULE}.can_approve", new=MagicMock(return_value=True))
    @patch("sentry.preprod.api.endpoints.preprod_artifact_approve.create_preprod_status_check_task")
    @patch("sentry.analytics.record")
    def test_approve_size_records_analytics(
        self, mock_analytics: MagicMock, mock_task: MagicMock
    ) -> None:
        self.login_as(user=self.owner)

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "size"},
            format="json",
        )

        assert response.status_code == 201
        assert_any_analytics_event(
            mock_analytics,
            PreprodStatusCheckApprovalCreatedEvent(
                organization_id=self.org.id,
                project_id=self.project_b.id,
                artifact_id=self.artifact.id,
                product="size",
                source="web",
            ),
        )

    @patch(f"{APPROVE_MODULE}.can_approve", new=MagicMock(return_value=True))
    @patch("sentry.preprod.api.endpoints.preprod_artifact_approve.create_preprod_status_check_task")
    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_approves_with_no_approver(self, mock_task: MagicMock) -> None:
        service_account = self.create_service_account(
            organization=self.org, scope_list=["project:releases"], project_ids=[self.project_b.id]
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.org.id,
            ),
            key="service-account-secret",
        )

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "size"},
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 201, response.content
        approval = PreprodComparisonApproval.objects.get(preprod_artifact=self.artifact)
        assert approval.approval_status == PreprodComparisonApproval.ApprovalStatus.APPROVED
        assert approval.approved_by_id is None

    @patch(f"{APPROVE_MODULE}.can_approve", new=MagicMock(return_value=True))
    @patch("sentry.preprod.api.endpoints.preprod_artifact_approve.update_preprod_snapshot_vcs")
    @patch("sentry.analytics.record")
    def test_approve_snapshots_records_analytics(
        self, mock_analytics: MagicMock, mock_task: MagicMock
    ) -> None:
        self.login_as(user=self.owner)

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "snapshots"},
            format="json",
        )

        assert response.status_code == 201
        assert_any_analytics_event(
            mock_analytics,
            PreprodStatusCheckApprovalCreatedEvent(
                organization_id=self.org.id,
                project_id=self.project_b.id,
                artifact_id=self.artifact.id,
                product="snapshots",
                source="web",
            ),
        )

    @patch("sentry.preprod.api.endpoints.preprod_artifact_approve.create_preprod_status_check_task")
    @patch("sentry.analytics.record")
    def test_already_approved_does_not_record_analytics(
        self, mock_analytics: MagicMock, mock_task: MagicMock
    ) -> None:
        self.login_as(user=self.owner)
        self.create_preprod_comparison_approval(
            preprod_artifact=self.artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
            approved_by_id=self.owner.id,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "size"},
            format="json",
        )

        assert response.status_code == 200
        assert_not_analytics_event(mock_analytics, PreprodStatusCheckApprovalCreatedEvent)
        mock_task.assert_called_once_with(
            preprod_artifact_id=self.artifact.id, caller="approval_endpoint"
        )

    @patch("sentry.preprod.api.endpoints.preprod_artifact_approve.update_preprod_snapshot_vcs")
    @patch("sentry.analytics.record")
    def test_already_approved_snapshots_resyncs_vcs(
        self, mock_analytics: MagicMock, mock_update_vcs: MagicMock
    ) -> None:
        self.login_as(user=self.owner)
        self.create_preprod_comparison_approval(
            preprod_artifact=self.artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approved_by_id=self.owner.id,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "snapshots"},
            format="json",
        )

        assert response.status_code == 200
        mock_update_vcs.assert_called_once_with(
            preprod_artifact_id=self.artifact.id, caller="approval_endpoint"
        )
        assert_not_analytics_event(mock_analytics, PreprodStatusCheckApprovalCreatedEvent)
        assert (
            PreprodComparisonApproval.objects.filter(
                preprod_artifact=self.artifact,
                preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            ).count()
            == 1
        )

    @patch("sentry.analytics.record")
    def test_invalid_feature_type_does_not_record_analytics(
        self, mock_analytics: MagicMock
    ) -> None:
        self.login_as(user=self.owner)

        response = self.client.post(
            self._approve_url(self.artifact.id),
            data={"feature_type": "bogus"},
            format="json",
        )

        assert response.status_code == 400
        assert_not_analytics_event(mock_analytics, PreprodStatusCheckApprovalCreatedEvent)

    def _post(self, artifact: PreprodArtifact, feature_type: str) -> int:
        self.login_as(user=self.owner)
        with patch(f"{APPROVE_MODULE}._sync_vcs"):
            response = self.client.post(
                self._approve_url(artifact.id),
                data={"feature_type": feature_type},
                format="json",
            )
        return response.status_code

    def _snapshot_build(
        self, comparison_state: int | None = None, images_changed: int = 0
    ) -> PreprodArtifact:
        commit_comparison = self.create_commit_comparison(organization=self.org)
        artifact = self.create_preprod_artifact(
            project=self.project_b, commit_comparison=commit_comparison
        )
        head_metrics = self.create_preprod_snapshot_metrics(artifact, image_count=10)
        base = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(
                organization=self.org,
                head_sha=commit_comparison.base_sha if comparison_state is not None else None,
            ),
        )
        base_metrics = self.create_preprod_snapshot_metrics(base, image_count=10)
        if comparison_state is not None:
            self.create_preprod_snapshot_comparison(
                head_snapshot_metrics=head_metrics,
                base_snapshot_metrics=base_metrics,
                state=comparison_state,
                images_changed=images_changed,
                images_unchanged=10,
            )
        return artifact

    def _size_build(
        self,
        rules: str,
        state: int = PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
        error_code: int | None = None,
    ) -> PreprodArtifact:
        self.project_b.update_option(RULES_OPTION_KEY, rules)
        artifact = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(organization=self.org),
        )
        self.create_preprod_artifact_size_metrics(artifact, state=state, error_code=error_code)
        return artifact

    def test_snapshot_rejects_pending_comparison(self) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.PENDING)
        assert self._post(artifact, "snapshots") == 400
        assert not PreprodComparisonApproval.objects.filter(preprod_artifact=artifact).exists()

    @freeze_time()
    def test_snapshot_rejects_missing_base_within_grace_period(self) -> None:
        artifact = self._snapshot_build()
        assert self._post(artifact, "snapshots") == 400

    def test_snapshot_allows_changes(self) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.SUCCESS, images_changed=1)
        assert self._post(artifact, "snapshots") == 201

    def test_snapshot_allows_failed_comparison(self) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.FAILED)
        assert self._post(artifact, "snapshots") == 201

    def test_size_rejects_passing_build(self) -> None:
        artifact = self._size_build(HIGH_LIMIT_RULES)
        assert self._post(artifact, "size") == 400
        assert not PreprodComparisonApproval.objects.filter(preprod_artifact=artifact).exists()

    def test_size_allows_missing_base_right_away(self) -> None:
        artifact = self._size_build(DIFF_RULES)
        assert self._post(artifact, "size") == 201

    def test_size_rejects_failed_analysis(self) -> None:
        artifact = self._size_build(
            LOW_LIMIT_RULES,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.UNKNOWN,
        )
        assert self._post(artifact, "size") == 400

    def test_size_rejects_when_status_checks_disabled(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        self.project_b.update_option(ENABLED_OPTION_KEY, False)
        assert self._post(artifact, "size") == 400

    def test_size_allows_failed_rule(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert self._post(artifact, "size") == 201

    def test_size_allows_no_quota_with_rules(self) -> None:
        artifact = self._size_build(
            LOW_LIMIT_RULES,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA,
        )
        assert self._post(artifact, "size") == 201

    def test_size_allows_skipped(self) -> None:
        artifact = self._size_build(
            HIGH_LIMIT_RULES,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.SKIPPED,
        )
        assert self._post(artifact, "size") == 201

    def test_already_approved_by_another_user_returns_200(self) -> None:
        self.create_preprod_comparison_approval(
            preprod_artifact=self.artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
            approved_by_id=self.create_user().id,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )
        assert self._post(self.artifact, "size") == 200

    def test_snapshot_allows_build_without_git_info(self) -> None:
        artifact = self.create_preprod_artifact(project=self.project_b)
        assert self._post(artifact, "snapshots") == 201

    @freeze_time()
    def test_snapshot_approval_without_base_needs_new_approval_when_base_shows_changes(
        self,
    ) -> None:
        artifact = self._snapshot_build()
        assert artifact.commit_comparison is not None
        with freeze_time(timezone.now() + timedelta(minutes=11)):
            assert self._post(artifact, "snapshots") == 201
            assert get_snapshot_status(artifact) == StatusCheckStatus.SUCCESS

            base = self.create_preprod_artifact(
                project=self.project_b,
                commit_comparison=self.create_commit_comparison(
                    organization=self.org, head_sha=artifact.commit_comparison.base_sha
                ),
            )
            self.create_preprod_snapshot_comparison(
                head_snapshot_metrics=PreprodSnapshotMetrics.objects.get(preprod_artifact=artifact),
                base_snapshot_metrics=self.create_preprod_snapshot_metrics(base, image_count=10),
                state=PreprodSnapshotComparison.State.SUCCESS,
                images_changed=1,
                images_unchanged=10,
            )

            assert get_snapshot_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_snapshot_approval_of_failed_comparison_needs_new_approval_after_changes(
        self,
    ) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.FAILED)
        assert self._post(artifact, "snapshots") == 201
        assert get_snapshot_status(artifact) == StatusCheckStatus.SUCCESS

        PreprodSnapshotComparison.objects.filter(
            head_snapshot_metrics__preprod_artifact=artifact
        ).update(state=PreprodSnapshotComparison.State.SUCCESS, images_changed=1)

        assert get_snapshot_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_size_approval_needs_new_approval_when_base_completes_over_rule(self) -> None:
        artifact = self._size_build(GROWTH_RULES)
        assert artifact.commit_comparison is not None
        base = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(
                organization=self.org, head_sha=artifact.commit_comparison.base_sha
            ),
        )
        base_metrics = self.create_preprod_artifact_size_metrics(
            base, state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING
        )
        assert self._post(artifact, "size") == 201
        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

        base_metrics.update(
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_install_size=1,
            max_install_size=1,
        )

        assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_size_approval_of_failed_base_needs_new_approval_after_base_rerun(self) -> None:
        artifact = self._size_build(GROWTH_RULES)
        assert artifact.commit_comparison is not None
        base = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(
                organization=self.org, head_sha=artifact.commit_comparison.base_sha
            ),
        )
        self.create_preprod_artifact_size_metrics(
            base,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.PROCESSING_ERROR,
            error_message="failed",
        )
        assert self._post(artifact, "size") == 201
        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

        PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=base).delete()
        self.create_preprod_artifact_size_metrics(base, min_install_size=1, max_install_size=1)

        assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_size_approval_of_no_quota_build_needs_new_approval_once_analyzed(self) -> None:
        artifact = self._size_build(
            LOW_LIMIT_RULES,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA,
        )
        assert self._post(artifact, "size") == 201
        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

        PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact).update(
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            error_code=None,
            min_install_size=10,
            max_install_size=10,
            min_download_size=10,
            max_download_size=10,
        )

        assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_size_approval_needs_new_approval_after_rerun(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert self._post(artifact, "size") == 201
        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

        PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact).delete()
        self.create_preprod_artifact_size_metrics(artifact)

        assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    def test_build_details_hides_size_approval_after_rerun(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert self._post(artifact, "size") == 201
        size_info = transform_preprod_artifact_to_build_details(artifact).size_info
        assert isinstance(size_info, SizeInfoCompleted)
        assert size_info.approval_status == "approved"

        PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact).delete()
        self.create_preprod_artifact_size_metrics(artifact)

        size_info = transform_preprod_artifact_to_build_details(
            PreprodArtifact.objects.get(id=artifact.id)
        ).size_info
        assert isinstance(size_info, SizeInfoCompleted)
        assert size_info.approval_status is None

    def test_absolute_rule_approval_survives_base_completing(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert artifact.commit_comparison is not None
        base = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(
                organization=self.org, head_sha=artifact.commit_comparison.base_sha
            ),
        )
        base_metrics = self.create_preprod_artifact_size_metrics(
            base, state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING
        )
        assert self._post(artifact, "size") == 201

        base_metrics.update(state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED)

        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

    def test_pr_comment_with_diff_rule_honors_absolute_rule_approval(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert artifact.commit_comparison is not None
        base = self.create_preprod_artifact(
            project=self.project_b,
            commit_comparison=self.create_commit_comparison(
                organization=self.org, head_sha=artifact.commit_comparison.base_sha
            ),
        )
        self.create_preprod_artifact_size_metrics(base)
        assert self._post(artifact, "size") == 201

        self.project_b.update_option(
            PR_COMMENT_RULES_OPTION_KEY,
            '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 1},'
            ' {"id": "r2", "metric": "install_size", "measurement": "relative_diff", "value": 1000}]',
        )
        evaluation = evaluate_size_and_format_messages(
            self.project_b,
            [artifact],
            get_status_check_rules(self.project_b, option_key=PR_COMMENT_RULES_OPTION_KEY),
        )

        assert evaluation.rule_status == StatusCheckStatus.SUCCESS

    def test_size_approval_kept_for_unchanged_result_and_not_needed_when_passing(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        assert self._post(artifact, "size") == 201
        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS

        self.project_b.update_option(RULES_OPTION_KEY, HIGH_LIMIT_RULES)
        PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact).delete()
        self.create_preprod_artifact_size_metrics(artifact)

        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS
        assert self._post(artifact, "size") == 400

    def test_new_result_can_be_approved_after_older_approval(self) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.FAILED)
        assert self._post(artifact, "snapshots") == 201
        PreprodSnapshotComparison.objects.filter(
            head_snapshot_metrics__preprod_artifact=artifact
        ).update(state=PreprodSnapshotComparison.State.SUCCESS, images_changed=1)

        assert self._post(artifact, "snapshots") == 201
        assert get_snapshot_status(artifact) == StatusCheckStatus.SUCCESS
        assert self._post(artifact, "snapshots") == 200

    def test_approval_without_saved_result_still_counts(self) -> None:
        artifact = self._snapshot_build(PreprodSnapshotComparison.State.SUCCESS, images_changed=1)
        self.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

        assert get_snapshot_status(artifact) == StatusCheckStatus.SUCCESS
        assert self._post(artifact, "snapshots") == 200

    def test_size_approval_without_saved_result_still_counts(self) -> None:
        artifact = self._size_build(LOW_LIMIT_RULES)
        self.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

        assert get_size_status(artifact) == StatusCheckStatus.SUCCESS
        size_info = transform_preprod_artifact_to_build_details(artifact).size_info
        assert isinstance(size_info, SizeInfoCompleted)
        assert size_info.approval_status == "approved"
