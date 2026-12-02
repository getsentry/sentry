from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.commitcomparison import CommitComparison
from sentry.models.project import Project
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.snapshots.models import PreprodSnapshotMetrics
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.vcs.status_checks.snapshots.config import ENABLED_OPTION_KEY
from sentry.testutils.factories import Factories
from sentry.testutils.pytest.fixtures import django_db_all

APP_ID = "com.example.app"


def _sha() -> str:
    return uuid.uuid4().hex + "0" * 8


def _commit_comparison(project: Project, head_sha: str | None = None) -> CommitComparison:
    return Factories.create_commit_comparison(
        organization=project.organization,
        head_sha=head_sha or _sha(),
        head_repo_name="getsentry/sentry",
        provider="github",
    )


def _build(
    project: Project, commit_comparison: CommitComparison
) -> tuple[PreprodArtifact, PreprodSnapshotMetrics]:
    artifact = Factories.create_preprod_artifact(
        project=project, commit_comparison=commit_comparison, app_id=APP_ID
    )
    metrics = Factories.create_preprod_snapshot_metrics(artifact, image_count=10)
    return artifact, metrics


@django_db_all
@pytest.mark.parametrize(
    ("enabled", "has_previous", "has_base_sha", "approved", "age_minutes", "base_images_changed", "expected"),
    [
        pytest.param(False, True, True, False, 0, None, None, id="policy_disabled"),
        pytest.param(True, False, True, False, 0, None, StatusCheckStatus.SUCCESS, id="first_upload"),
        pytest.param(True, True, False, False, 11, None, StatusCheckStatus.SUCCESS, id="no_base_sha"),
        pytest.param(True, True, True, False, 5, None, StatusCheckStatus.IN_PROGRESS, id="missing_base_under_grace_period"),
        pytest.param(True, True, True, False, 11, None, StatusCheckStatus.FAILURE, id="missing_base_over_grace_period"),
        pytest.param(True, True, True, True, 11, None, StatusCheckStatus.SUCCESS, id="approved_without_base"),
        pytest.param(True, True, True, False, 0, 1, StatusCheckStatus.ACTION_REQUIRED, id="base_with_unapproved_changes"),
        pytest.param(True, True, True, False, 0, 0, StatusCheckStatus.SUCCESS, id="base_with_no_changes"),
    ],
)  # fmt: skip
def test_get_snapshot_status(
    default_project: Project,
    enabled: bool,
    has_previous: bool,
    has_base_sha: bool,
    approved: bool,
    age_minutes: int,
    base_images_changed: int | None,
    expected: StatusCheckStatus | None,
) -> None:
    default_project.update_option(ENABLED_OPTION_KEY, enabled)
    commit_comparison = _commit_comparison(default_project)
    if not has_base_sha:
        commit_comparison.update(base_sha=None)
    artifact, metrics = _build(default_project, commit_comparison)

    if has_previous:
        _build(default_project, _commit_comparison(default_project))

    if base_images_changed is not None:
        _, base_metrics = _build(
            default_project,
            _commit_comparison(default_project, head_sha=commit_comparison.base_sha),
        )
        Factories.create_preprod_snapshot_comparison(
            head_snapshot_metrics=metrics,
            base_snapshot_metrics=base_metrics,
            images_changed=base_images_changed,
            images_unchanged=10,
        )

    if approved:
        Factories.create_preprod_comparison_approval(
            preprod_artifact=artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )

    PreprodArtifact.objects.filter(id=artifact.id).update(
        date_added=timezone.now() - timedelta(minutes=age_minutes)
    )
    artifact.refresh_from_db()

    assert get_snapshot_status(artifact) == expected
