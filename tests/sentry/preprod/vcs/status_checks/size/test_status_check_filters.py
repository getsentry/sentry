from __future__ import annotations

from unittest import mock

from sentry.integrations.source_code_management.status_check import StatusCheckStatus
from sentry.models.commitcomparison import CommitComparison
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodBuildConfiguration,
)
from sentry.preprod.vcs.status_checks.size.rules import get_status_check_rules
from sentry.preprod.vcs.status_checks.size.tasks import (
    _compute_overall_status,
    _evaluate_rule_threshold,
    _fetch_base_size_metrics,
    _get_artifact_filter_context,
    _rule_matches_artifact,
)
from sentry.preprod.vcs.status_checks.size.types import RuleArtifactType, StatusCheckRule
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class StatusCheckFiltersTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(
            teams=[self.team], organization=self.organization, name="test_project"
        )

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

        self.build_config_debug = PreprodBuildConfiguration.objects.create(
            project=self.project,
            name="Debug",
        )

        self.build_config_release = PreprodBuildConfiguration.objects.create(
            project=self.project,
            name="Release",
        )

    def test_filter_context_includes_build_configuration(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        context = _get_artifact_filter_context(artifact)

        assert context["platform_name"] == "apple"
        assert context["git_head_ref"] == "feature/test"
        assert context["app_id"] == "com.example.app"
        assert context["build_configuration_name"] == "Debug"

    def test_filter_context_without_build_configuration(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            app_id="com.example.android",
            commit_comparison=self.commit_comparison,
        )

        context = _get_artifact_filter_context(artifact)

        assert context["platform_name"] == "android"
        assert context["git_head_ref"] == "feature/test"
        assert context["app_id"] == "com.example.android"
        assert "build_configuration_name" not in context

    def test_rule_matches_build_configuration_single_value(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        context = _get_artifact_filter_context(artifact)

        rule_debug = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Debug",
        )

        rule_release = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Release",
        )

        assert _rule_matches_artifact(rule_debug, context) is True
        assert _rule_matches_artifact(rule_release, context) is False

    def test_rule_matches_build_configuration_multiple_values(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_release.id,
        )

        context = _get_artifact_filter_context(artifact)

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:[Debug,Release]",
        )

        assert _rule_matches_artifact(rule, context) is True

    def test_rule_matches_build_configuration_negated(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        context = _get_artifact_filter_context(artifact)

        rule_not_release = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:Release",
        )

        rule_not_debug = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:Debug",
        )

        assert _rule_matches_artifact(rule_not_release, context) is True
        assert _rule_matches_artifact(rule_not_debug, context) is False

    def test_rule_matches_combined_filters(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_release.id,
        )

        context = _get_artifact_filter_context(artifact)

        rule_apple_release = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="platform_name:apple build_configuration_name:Release",
        )

        rule_android_release = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="platform_name:android build_configuration_name:Release",
        )

        rule_ios_debug = StatusCheckRule(
            id="rule3",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="platform_name:apple build_configuration_name:Debug",
        )

        assert _rule_matches_artifact(rule_apple_release, context) is True
        assert _rule_matches_artifact(rule_android_release, context) is False
        assert _rule_matches_artifact(rule_ios_debug, context) is False

    def test_rule_matches_same_key_positive_and_negated_filters(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
        )

        context = _get_artifact_filter_context(artifact)

        satisfiable_rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="app_id:com.example.app !app_id:bad* platform_name:apple",
        )
        contradictory_rule = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="app_id:com.example.app !app_id:com.example.app platform_name:apple",
        )
        platform_mismatch_rule = StatusCheckRule(
            id="rule3",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="app_id:com.example.app !app_id:bad* platform_name:android",
        )

        assert _rule_matches_artifact(satisfiable_rule, context) is True
        assert _rule_matches_artifact(contradictory_rule, context) is False
        assert _rule_matches_artifact(platform_mismatch_rule, context) is False

    def test_status_check_fails_when_rule_matches_and_exceeds_threshold(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=150 * 1024 * 1024,
            max_install_size=150 * 1024 * 1024,
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Debug",
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert triggered_rules[0].rule == rule

    def test_status_check_succeeds_when_rule_matches_but_under_threshold(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=50 * 1024 * 1024,
            max_install_size=50 * 1024 * 1024,
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Debug",
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.SUCCESS
        assert triggered_rules == []

    def test_status_check_succeeds_when_rule_does_not_match(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_release.id,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            min_download_size=1024 * 1024,
            max_download_size=1024 * 1024,
            min_install_size=150 * 1024 * 1024,
            max_install_size=150 * 1024 * 1024,
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Debug",
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.SUCCESS
        assert triggered_rules == []

    def test_parse_rules_from_project_options(self) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_enabled",
            True,
        )
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            '[{"id": "rule1", "metric": "install_size", "measurement": "absolute", '
            '"value": 100, "filterQuery": "build_configuration_name:Debug", '
            '"artifactType": "watch_artifact"}]',
        )

        rules = get_status_check_rules(self.project)

        assert len(rules) == 1
        assert rules[0].id == "rule1"
        assert rules[0].metric == "install_size"
        assert rules[0].measurement == "absolute"
        assert rules[0].value == 100
        assert rules[0].filter_query == "build_configuration_name:Debug"
        assert rules[0].artifact_type == "watch_artifact"

    def test_parse_rules_defaults_missing_artifact_type_to_main(self) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            '[{"id": "rule1", "metric": "install_size", "measurement": "absolute", "value": 100}]',
        )

        rules = get_status_check_rules(self.project)

        assert len(rules) == 1
        assert rules[0].artifact_type == "main_artifact"

    def test_parse_rules_with_app_clip_artifact_type(self) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            '[{"id": "rule1", "metric": "install_size", "measurement": "absolute", '
            '"value": 100, "artifactType": "app_clip_artifact"}]',
        )

        rules = get_status_check_rules(self.project)

        assert len(rules) == 1
        assert rules[0].artifact_type == RuleArtifactType.APP_CLIP_ARTIFACT

    def test_parse_rules_from_bytes_project_option(self) -> None:
        with mock.patch.object(
            self.project,
            "get_option",
            return_value=(
                b'[{"id": "rule1", "metric": "download_size", "measurement": "relative_diff", '
                b'"value": 10.5}]'
            ),
        ):
            rules = get_status_check_rules(self.project)

        assert len(rules) == 1
        assert rules[0].id == "rule1"
        assert rules[0].metric == "download_size"
        assert rules[0].measurement == "relative_diff"
        assert rules[0].value == 10.5

    def test_parse_rules_from_list_project_option_skips_invalid_dict_entries(self) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            [
                {
                    "id": "bad-value",
                    "metric": "install_size",
                    "measurement": "absolute",
                    "value": "1",
                },
                {"id": "rule1", "metric": "install_size", "measurement": "absolute", "value": 100},
            ],
        )

        rules = get_status_check_rules(self.project)

        assert len(rules) == 1
        assert rules[0].id == "rule1"

    def test_parse_rules_preserves_unknown_metric_and_measurement_for_task_compatibility(
        self,
    ) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            [
                {
                    "id": "unknown-metric",
                    "metric": "unknown",
                    "measurement": "absolute",
                    "value": 1,
                },
                {
                    "id": "unknown-measurement",
                    "metric": "install_size",
                    "measurement": "unknown",
                    "value": 2,
                },
            ],
        )

        rules = get_status_check_rules(self.project)

        assert [rule.id for rule in rules] == ["unknown-metric", "unknown-measurement"]
        assert rules[0].metric == "unknown"
        assert rules[1].measurement == "unknown"

    def test_parse_rules_non_dict_entry_returns_empty_rules_for_task_compatibility(self) -> None:
        self.project.update_option(
            "sentry:preprod_size_status_checks_rules",
            [
                "not-a-rule",
                {"id": "rule1", "metric": "install_size", "measurement": "absolute", "value": 100},
            ],
        )

        rules = get_status_check_rules(self.project)

        assert rules == []

    def test_evaluate_absolute_diff_threshold_exceeds(self) -> None:
        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        head_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=head_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=60 * 1024 * 1024,
        )

        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
        )

        base_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute_diff",
            value=5 * 1024 * 1024,
            filter_query="",
        )

        assert _evaluate_rule_threshold(rule, head_metrics, base_metrics) is True

    def test_evaluate_absolute_diff_threshold_under(self) -> None:
        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        head_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=head_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=53 * 1024 * 1024,
        )

        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
        )

        base_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute_diff",
            value=5 * 1024 * 1024,
            filter_query="",
        )

        assert _evaluate_rule_threshold(rule, head_metrics, base_metrics) is False

    def test_evaluate_relative_diff_threshold_exceeds(self) -> None:
        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        head_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=head_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=60 * 1024 * 1024,
        )

        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
        )

        base_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="relative_diff",
            value=10,
            filter_query="",
        )

        assert _evaluate_rule_threshold(rule, head_metrics, base_metrics) is True

    def test_evaluate_relative_diff_threshold_under(self) -> None:
        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        head_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=head_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=54 * 1024 * 1024,
        )

        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
        )

        base_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="relative_diff",
            value=10,
            filter_query="",
        )

        assert _evaluate_rule_threshold(rule, head_metrics, base_metrics) is False

    def test_evaluate_rule_with_no_base_metrics_returns_false(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        size_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=60 * 1024 * 1024,
        )

        rule_absolute_diff = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute_diff",
            value=5 * 1024 * 1024,
            filter_query="",
        )

        rule_relative_diff = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="relative_diff",
            value=10,
            filter_query="",
        )

        assert _evaluate_rule_threshold(rule_absolute_diff, size_metrics, None) is False
        assert _evaluate_rule_threshold(rule_relative_diff, size_metrics, None) is False

    def test_fetch_base_size_metrics_with_matching_build_config(self) -> None:
        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        head_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="d" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_release,
        )

        base_metrics = PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=head_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_release,
        )

        base_artifact_map, base_metrics_by_artifact = _fetch_base_size_metrics([head_artifact])

        assert head_artifact.id in base_artifact_map
        fetched_base_artifact = base_artifact_map[head_artifact.id]
        assert fetched_base_artifact.id == base_artifact.id
        assert fetched_base_artifact.id in base_metrics_by_artifact
        metrics_list = base_metrics_by_artifact[fetched_base_artifact.id]
        assert len(metrics_list) == 1
        assert metrics_list[0].id == base_metrics.id

    def test_fetch_base_size_metrics_with_different_build_config(self) -> None:
        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        head_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="e" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_release,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=head_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_debug,
        )

        base_artifact_map, base_size_metrics_map = _fetch_base_size_metrics([head_artifact])

        assert base_size_metrics_map == {}

    def test_status_check_with_absolute_diff_rule(self) -> None:
        base_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="b" * 40,
            base_sha="c" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        head_commit_comparison = CommitComparison.objects.create(
            organization_id=self.organization.id,
            head_sha="f" * 40,
            base_sha="b" * 40,
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
        )

        base_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=base_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_release,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=base_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        head_artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=head_commit_comparison,
            app_id="com.example.app",
            build_configuration=self.build_config_release,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=head_artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=60 * 1024 * 1024,
        )

        size_metrics_map = {
            head_artifact.id: list(
                PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=head_artifact)
            )
        }

        base_artifact_map, base_metrics_by_artifact = _fetch_base_size_metrics([head_artifact])

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute_diff",
            value=5 * 1024 * 1024,
            filter_query="",
        )

        status, triggered_rules, _ = _compute_overall_status(
            [head_artifact],
            size_metrics_map,
            rules=[rule],
            base_artifact_map=base_artifact_map,
            base_metrics_by_artifact=base_metrics_by_artifact,
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert triggered_rules[0].rule == rule

    def test_rules_only_evaluate_main_artifact_not_watch_app(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=150 * 1024 * 1024,
            identifier="com.example.app.watchapp",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.SUCCESS
        assert triggered_rules == []

    def test_rules_evaluate_watch_artifact_when_explicitly_selected(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=150 * 1024 * 1024,
            identifier="com.example.app.watchapp",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.WATCH_ARTIFACT,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert (
            triggered_rules[0].metrics_artifact_type
            == PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT
        )

    def test_rules_evaluate_app_clip_artifact_when_explicitly_selected(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.APP_CLIP_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=150 * 1024 * 1024,
            identifier="com.example.app.clip",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.APP_CLIP_ARTIFACT,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert (
            triggered_rules[0].metrics_artifact_type
            == PreprodArtifactSizeMetrics.MetricsArtifactType.APP_CLIP_ARTIFACT
        )

    def test_rules_evaluate_all_app_clips_with_all_artifacts_rule(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.APP_CLIP_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=120 * 1024 * 1024,
            identifier="com.example.app.clip.a",
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.APP_CLIP_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=140 * 1024 * 1024,
            identifier="com.example.app.clip.b",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.ALL_ARTIFACTS,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 2
        assert all(
            tr.metrics_artifact_type
            == PreprodArtifactSizeMetrics.MetricsArtifactType.APP_CLIP_ARTIFACT
            for tr in triggered_rules
        )
        assert {tr.identifier for tr in triggered_rules} == {
            "com.example.app.clip.a",
            "com.example.app.clip.b",
        }

    def test_rules_with_missing_targeted_artifact_type_do_not_fail(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=150 * 1024 * 1024,
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.WATCH_ARTIFACT,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.SUCCESS
        assert triggered_rules == []

    def test_rules_evaluate_all_artifacts_when_all_selected(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=50 * 1024 * 1024,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=150 * 1024 * 1024,
            identifier="com.example.app.watchapp",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.ALL_ARTIFACTS,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )
        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert (
            triggered_rules[0].metrics_artifact_type
            == PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT
        )

    def test_rules_evaluate_dynamic_feature_by_identifier(self) -> None:
        artifact = self.create_preprod_artifact(
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            commit_comparison=self.commit_comparison,
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.ANDROID_DYNAMIC_FEATURE,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=90 * 1024 * 1024,
            identifier="feature.a",
        )

        PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=PreprodArtifactSizeMetrics.MetricsArtifactType.ANDROID_DYNAMIC_FEATURE,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=140 * 1024 * 1024,
            identifier="feature.b",
        )

        size_metrics_map = {
            artifact.id: list(PreprodArtifactSizeMetrics.objects.filter(preprod_artifact=artifact))
        }

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="",
            artifact_type=RuleArtifactType.ANDROID_DYNAMIC_FEATURE_ARTIFACT,
        )

        status, triggered_rules, _ = _compute_overall_status(
            [artifact], size_metrics_map, rules=[rule]
        )

        assert status == StatusCheckStatus.ACTION_REQUIRED
        assert len(triggered_rules) == 1
        assert (
            triggered_rules[0].metrics_artifact_type
            == PreprodArtifactSizeMetrics.MetricsArtifactType.ANDROID_DYNAMIC_FEATURE
        )
        assert triggered_rules[0].identifier == "feature.b"

    def test_filters_on_missing_fields_do_not_match(self) -> None:
        artifact_no_build_config = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
        )

        context = _get_artifact_filter_context(artifact_no_build_config)
        assert "build_configuration_name" not in context

        positive_rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="build_configuration_name:Debug",
        )
        negated_rule = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:Debug",
        )
        negated_in_rule = StatusCheckRule(
            id="rule3",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:[Debug,Release]",
        )

        assert _rule_matches_artifact(positive_rule, context) is False
        assert _rule_matches_artifact(negated_rule, context) is False
        assert _rule_matches_artifact(negated_in_rule, context) is False

    def test_negated_filters_still_work_when_field_present(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
            build_configuration_id=self.build_config_debug.id,
        )

        context = _get_artifact_filter_context(artifact)

        rule_not_release = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:Release",
        )
        rule_not_debug = StatusCheckRule(
            id="rule2",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="!build_configuration_name:Debug",
        )

        assert _rule_matches_artifact(rule_not_release, context) is True
        assert _rule_matches_artifact(rule_not_debug, context) is False

    def test_combined_filters_fail_when_any_field_missing(self) -> None:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=PreprodArtifact.ArtifactType.XCARCHIVE,
            app_id="com.example.app",
            commit_comparison=self.commit_comparison,
        )

        context = _get_artifact_filter_context(artifact)
        assert context["platform_name"] == "apple"
        assert "build_configuration_name" not in context

        rule = StatusCheckRule(
            id="rule1",
            metric="install_size",
            measurement="absolute",
            value=100 * 1024 * 1024,
            filter_query="platform_name:apple !build_configuration_name:Debug",
        )

        assert _rule_matches_artifact(rule, context) is False
