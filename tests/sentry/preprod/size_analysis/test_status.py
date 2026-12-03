from __future__ import annotations

import pytest

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.project import Project
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodComparisonApproval,
)
from sentry.preprod.size_analysis.status import get_size_status
from sentry.preprod.vcs.status_checks.size.rules import ENABLED_OPTION_KEY, RULES_OPTION_KEY
from sentry.testutils.factories import Factories
from sentry.testutils.pytest.fixtures import django_db_all

ArtifactState = PreprodArtifact.ArtifactState
SizeState = PreprodArtifactSizeMetrics.SizeAnalysisState
ErrorCode = PreprodArtifactSizeMetrics.ErrorCode

HIGH_LIMIT_RULES = (
    '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 100000000000}]'
)
LOW_LIMIT_RULES = '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 1}]'


def _create_build(
    project: Project,
    artifact_state: int = ArtifactState.PROCESSED,
    metrics_state: int = SizeState.COMPLETED,
    error_code: int | None = None,
) -> PreprodArtifact:
    artifact = Factories.create_preprod_artifact(project=project, state=artifact_state)
    Factories.create_preprod_artifact_size_metrics(
        artifact, state=metrics_state, error_code=error_code
    )
    return artifact


@django_db_all
@pytest.mark.parametrize(
    ("enabled", "rules", "artifact_state", "metrics_state", "error_code", "expected"),
    [
        pytest.param(False, LOW_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.COMPLETED, None, None, id="checks_off"),
        pytest.param(True, LOW_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.NOT_RAN, ErrorCode.SKIPPED, None, id="all_skipped"),
        pytest.param(True, LOW_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.NOT_RAN, ErrorCode.NO_QUOTA, None, id="no_quota"),
        pytest.param(True, None, ArtifactState.FAILED, SizeState.PENDING, None, StatusCheckStatus.FAILURE, id="no_rules_failure"),
        pytest.param(True, None, ArtifactState.PROCESSED, SizeState.COMPLETED, None, StatusCheckStatus.SUCCESS, id="no_rules_success"),
        pytest.param(True, HIGH_LIMIT_RULES, ArtifactState.UPLOADING, SizeState.PENDING, None, StatusCheckStatus.IN_PROGRESS, id="in_progress"),
        pytest.param(True, HIGH_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.COMPLETED, None, StatusCheckStatus.SUCCESS, id="success"),
        pytest.param(True, LOW_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.COMPLETED, None, StatusCheckStatus.ACTION_REQUIRED, id="action_required"),
        pytest.param(True, HIGH_LIMIT_RULES, ArtifactState.PROCESSED, SizeState.FAILED, None, StatusCheckStatus.FAILURE, id="failure"),
    ],
)  # fmt: skip
def test_get_size_status(
    default_project: Project,
    enabled: bool,
    rules: str | None,
    artifact_state: int,
    metrics_state: int,
    error_code: int | None,
    expected: StatusCheckStatus | None,
) -> None:
    default_project.update_option(ENABLED_OPTION_KEY, enabled)
    if rules is not None:
        default_project.update_option(RULES_OPTION_KEY, rules)
    artifact = _create_build(default_project, artifact_state, metrics_state, error_code)

    assert get_size_status(artifact) == expected


@django_db_all
def test_failed_build_on_same_commit_does_not_change_status(default_project: Project) -> None:
    default_project.update_option(RULES_OPTION_KEY, HIGH_LIMIT_RULES)
    commit_comparison = Factories.create_commit_comparison(
        organization=default_project.organization
    )
    artifact = Factories.create_preprod_artifact(
        project=default_project, commit_comparison=commit_comparison
    )
    Factories.create_preprod_artifact_size_metrics(artifact)
    sibling = Factories.create_preprod_artifact(
        project=default_project,
        state=ArtifactState.FAILED,
        app_id="com.example.other",
        commit_comparison=commit_comparison,
    )
    Factories.create_preprod_artifact_size_metrics(sibling, state=SizeState.FAILED)

    assert get_size_status(artifact) == StatusCheckStatus.SUCCESS


@django_db_all
def test_size_approval_turns_action_required_into_success(default_project: Project) -> None:
    default_project.update_option(RULES_OPTION_KEY, LOW_LIMIT_RULES)
    artifact = _create_build(default_project)

    assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED

    Factories.create_preprod_comparison_approval(
        artifact,
        preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
        approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
    )

    assert get_size_status(artifact) == StatusCheckStatus.SUCCESS


@django_db_all
@pytest.mark.parametrize("error_code", [ErrorCode.SKIPPED, ErrorCode.NO_QUOTA])
def test_size_approval_unblocks_skipped_or_no_quota_build(
    default_project: Project, error_code: int
) -> None:
    default_project.update_option(RULES_OPTION_KEY, LOW_LIMIT_RULES)
    artifact = _create_build(
        default_project, metrics_state=SizeState.NOT_RAN, error_code=error_code
    )

    assert get_size_status(artifact) is None

    Factories.create_preprod_comparison_approval(
        artifact,
        preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
        approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
    )

    assert get_size_status(artifact) == StatusCheckStatus.SUCCESS


@django_db_all
def test_size_approval_does_not_override_disabled_checks(default_project: Project) -> None:
    default_project.update_option(ENABLED_OPTION_KEY, False)
    artifact = _create_build(
        default_project, metrics_state=SizeState.NOT_RAN, error_code=ErrorCode.SKIPPED
    )
    Factories.create_preprod_comparison_approval(
        artifact,
        preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
        approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
    )

    assert get_size_status(artifact) is None


@django_db_all
@pytest.mark.parametrize("measurement", ["absolute_diff", "relative_diff"])
@pytest.mark.parametrize(
    ("with_base", "expected"),
    [
        pytest.param(False, None, id="no_base"),
        pytest.param(True, StatusCheckStatus.SUCCESS, id="completed_base"),
    ],
)
def test_diff_rule_requires_completed_base(
    default_project: Project,
    measurement: str,
    with_base: bool,
    expected: StatusCheckStatus | None,
) -> None:
    default_project.update_option(
        RULES_OPTION_KEY,
        f'[{{"id": "r1", "metric": "install_size", "measurement": "{measurement}", "value": 100000000000}}]',
    )
    organization = default_project.organization
    if with_base:
        base = Factories.create_preprod_artifact(
            project=default_project,
            commit_comparison=Factories.create_commit_comparison(
                organization=organization, head_sha="b" * 40
            ),
        )
        Factories.create_preprod_artifact_size_metrics(base)
    artifact = Factories.create_preprod_artifact(
        project=default_project,
        commit_comparison=Factories.create_commit_comparison(
            organization=organization, base_sha="b" * 40
        ),
    )
    Factories.create_preprod_artifact_size_metrics(artifact)

    assert get_size_status(artifact) == expected


@django_db_all
def test_size_approval_unblocks_missing_diff_base(default_project: Project) -> None:
    default_project.update_option(
        RULES_OPTION_KEY,
        '[{"id": "r1", "metric": "install_size", "measurement": "absolute_diff", "value": 1}]',
    )
    artifact = Factories.create_preprod_artifact(
        project=default_project,
        commit_comparison=Factories.create_commit_comparison(
            organization=default_project.organization, base_sha="b" * 40
        ),
    )
    Factories.create_preprod_artifact_size_metrics(artifact)

    assert get_size_status(artifact) is None

    Factories.create_preprod_comparison_approval(
        artifact,
        preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
        approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
    )

    assert get_size_status(artifact) == StatusCheckStatus.SUCCESS


@django_db_all
def test_missing_diff_base_keeps_action_required(default_project: Project) -> None:
    default_project.update_option(
        RULES_OPTION_KEY,
        '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 1},'
        ' {"id": "r2", "metric": "install_size", "measurement": "absolute_diff", "value": 1}]',
    )
    artifact = Factories.create_preprod_artifact(
        project=default_project,
        commit_comparison=Factories.create_commit_comparison(
            organization=default_project.organization
        ),
    )
    Factories.create_preprod_artifact_size_metrics(artifact)

    assert get_size_status(artifact) == StatusCheckStatus.ACTION_REQUIRED
