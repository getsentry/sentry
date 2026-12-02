from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.commitcomparison import CommitComparison
from sentry.models.project import Project
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.snapshots.models import PreprodSnapshotComparison, PreprodSnapshotMetrics
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.vcs.status_checks.snapshots.config import ENABLED_OPTION_KEY
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test

APP_ID = "com.example.app"


@dataclass(frozen=True)
class Case:
    name: str
    expected: StatusCheckStatus | None
    enabled: bool = True
    has_previous: bool = True
    approved: bool = False
    age_minutes: int = 0
    base_images_changed: int | None = None


def _sha() -> str:
    return uuid.uuid4().hex + "0" * 8


@cell_silo_test
class GetSnapshotStatusTest(TestCase):
    def _commit_comparison(self, head_sha: str | None = None) -> CommitComparison:
        return self.create_commit_comparison(
            organization=self.organization,
            head_sha=head_sha or _sha(),
            base_sha=_sha(),
            head_repo_name="getsentry/sentry",
            provider="github",
        )

    def _artifact_with_metrics(
        self, project: Project, commit_comparison: CommitComparison
    ) -> tuple[PreprodArtifact, PreprodSnapshotMetrics]:
        artifact = self.create_preprod_artifact(
            project=project, commit_comparison=commit_comparison, app_id=APP_ID
        )
        metrics = PreprodSnapshotMetrics.objects.create(preprod_artifact=artifact, image_count=10)
        return artifact, metrics

    def test_get_snapshot_status(self) -> None:
        cases = [
            Case("policy_disabled", None, enabled=False),
            Case("first_upload", StatusCheckStatus.SUCCESS, has_previous=False),
            Case("missing_base_under_grace_period", StatusCheckStatus.IN_PROGRESS, age_minutes=5),
            Case("missing_base_over_grace_period", StatusCheckStatus.FAILURE, age_minutes=11),
            Case("approved_without_base", StatusCheckStatus.SUCCESS, approved=True, age_minutes=11),
            Case(
                "base_with_unapproved_changes",
                StatusCheckStatus.ACTION_REQUIRED,
                base_images_changed=1,
            ),
            Case("base_with_no_changes", StatusCheckStatus.SUCCESS, base_images_changed=0),
        ]

        for case in cases:
            with self.subTest(case.name):
                project = self.create_project(organization=self.organization)
                if not case.enabled:
                    project.update_option(ENABLED_OPTION_KEY, False)

                commit_comparison = self._commit_comparison()
                artifact, metrics = self._artifact_with_metrics(project, commit_comparison)

                if case.has_previous:
                    self._artifact_with_metrics(project, self._commit_comparison())

                if case.base_images_changed is not None:
                    _, base_metrics = self._artifact_with_metrics(
                        project, self._commit_comparison(head_sha=commit_comparison.base_sha)
                    )
                    PreprodSnapshotComparison.objects.create(
                        head_snapshot_metrics=metrics,
                        base_snapshot_metrics=base_metrics,
                        state=PreprodSnapshotComparison.State.SUCCESS,
                        images_changed=case.base_images_changed,
                        images_unchanged=10,
                    )

                if case.approved:
                    self.create_preprod_comparison_approval(
                        preprod_artifact=artifact,
                        preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
                        approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
                    )

                PreprodArtifact.objects.filter(id=artifact.id).update(
                    date_added=timezone.now() - timedelta(minutes=case.age_minutes)
                )
                artifact.refresh_from_db()

                assert get_snapshot_status(artifact) == case.expected
