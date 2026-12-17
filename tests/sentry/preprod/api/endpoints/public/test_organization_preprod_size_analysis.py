from datetime import timedelta
from io import BytesIO
from typing import Any

from django.urls import reverse
from django.utils import timezone

from sentry.models.files.file import File
from sentry.preprod.api.models.public.size_analysis import ComparisonResponseDict
from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeComparison,
    PreprodArtifactSizeMetrics,
)
from sentry.preprod.vcs.status_checks.size.rules import ENABLED_OPTION_KEY, RULES_OPTION_KEY
from sentry.testutils.cases import APITestCase
from sentry.utils import json


class ProjectPreprodPublicSizeAnalysisEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-preprod-artifact-public-size-analysis"

    def setUp(self) -> None:
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.organization)
        self.login_as(user=self.user)

        self.file = self.create_file(name="test_artifact.apk", type="application/octet-stream")

        self.preprod_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=self.file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.example.app",
        )
        self.mobile_app_info = self.create_preprod_artifact_mobile_app_info(
            preprod_artifact=self.preprod_artifact,
            build_version="1.0.0",
            build_number=42,
        )

    def _get_url(self, artifact_id: int | None = None) -> str:
        artifact_id = artifact_id or self.preprod_artifact.id
        return reverse(
            self.endpoint,
            args=[self.organization.slug, artifact_id],
        )

    def _create_analysis_file(self, data: dict[str, Any]) -> File:
        f = self.create_file(name="analysis.json", type="application/json")
        f.putfile(BytesIO(json.dumps(data).encode()))
        return f

    def _make_analysis_data(self, **overrides: Any) -> dict[str, Any]:
        defaults = {
            "analysis_duration": 1.5,
            "download_size": 512000,
            "install_size": 1024000,
            "analysis_version": "1.0.0",
            "treemap": None,
            "insights": None,
            "file_analysis": None,
            "app_components": None,
        }
        defaults.update(overrides)
        return defaults

    def _create_and_fetch_comparison(
        self, comparison_file_id: int | None
    ) -> ComparisonResponseDict:
        head_artifact, head_metric, base_artifact, base_metric = (
            self.create_preprod_artifact_pair_for_comparison()
        )
        analysis_file = self._create_analysis_file(self._make_analysis_data())
        head_metric.update(analysis_file_id=analysis_file.id)
        self.create_preprod_artifact_size_comparison(
            organization=self.organization,
            head_size_analysis=head_metric,
            base_size_analysis=base_metric,
            state=PreprodArtifactSizeComparison.State.SUCCESS,
            file_id=comparison_file_id,
        )

        response = self.client.get(self._get_url(head_artifact.id))

        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "COMPLETED"
        assert data["baseBuildId"] == str(base_artifact.id)
        assert len(data["comparisons"]) == 1
        return data["comparisons"][0]

    def test_artifact_not_found(self) -> None:
        response = self.client.get(self._get_url(artifact_id=999999))
        assert response.status_code == 404
        assert "The requested preprod artifact does not exist" in response.json()["detail"]

    def test_no_size_metrics_returns_pending(self) -> None:
        response = self.client.get(self._get_url())
        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "PENDING"
        assert data["buildId"] == str(self.preprod_artifact.id)
        assert data["downloadSize"] is None
        assert data["installSize"] is None
        assert data["errorCode"] is None
        assert data["errorMessage"] is None

    def test_pending_state(self) -> None:
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
        )

        response = self.client.get(self._get_url())
        assert response.status_code == 200
        data = response.json()
        assert data["buildId"] == str(self.preprod_artifact.id)
        assert data["state"] == "PENDING"
        assert data["gitInfo"] is None
        assert data["downloadSize"] is None
        assert data["installSize"] is None

    def test_processing_state(self) -> None:
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PROCESSING,
        )

        response = self.client.get(self._get_url())
        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "PROCESSING"

    def test_failed_state(self) -> None:
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED,
            error_code=1,
            error_message="Analysis failed",
        )

        response = self.client.get(self._get_url())
        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "FAILED"
        assert data["errorCode"] == "TIMEOUT"
        assert data["errorMessage"] == "Analysis failed"
        assert data["downloadSize"] is None
        assert data["installSize"] is None

    def test_completed_state(self) -> None:
        analysis_data = self._make_analysis_data(
            insights={"platform": "android", "duplicate_files": None},
            app_components=[
                {
                    "component_type": PreprodArtifactSizeMetrics.MetricsArtifactType.WATCH_ARTIFACT,
                    "name": "Watch App",
                    "app_id": "com.example.watch",
                    "path": "/watch",
                    "download_size": 100000,
                    "install_size": 200000,
                }
            ],
            treemap={
                "root": {"name": "root", "size": 100, "is_dir": True, "children": []},
                "file_count": 1,
                "category_breakdown": {},
                "platform": "android",
            },
            file_analysis={"items": [{"path": "/test", "hash": "abc123", "children": []}]},
        )
        analysis_file = self._create_analysis_file(analysis_data)

        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "COMPLETED"
        assert data["downloadSize"] == 512000
        assert data["installSize"] == 1024000
        assert data["analysisDuration"] == 1.5
        assert data["analysisVersion"] == "1.0.0"
        assert data["insights"]["platform"] == "android"
        assert len(data["appComponents"]) == 1
        assert data["appComponents"][0]["name"] == "Watch App"
        assert data["appComponents"][0]["componentType"] == "WATCH_ARTIFACT"
        assert set(data["appComponents"][0]) == {
            "componentType",
            "name",
            "appId",
            "path",
            "downloadSize",
            "installSize",
        }
        assert data["baseBuildId"] is None
        assert data["baseAppInfo"] is None
        assert data["comparisons"] is None
        assert data["errorCode"] is None
        assert data["errorMessage"] is None
        assert "treemap" not in data
        assert "fileAnalysis" not in data

    def _create_base_build_from_commit(self) -> PreprodArtifact:
        commit_comparison = self.create_commit_comparison(
            organization=self.organization,
            head_sha="1234567890098765432112345678900987654321",
            base_sha="9876543210012345678998765432100123456789",
        )
        self.preprod_artifact.commit_comparison = commit_comparison
        self.preprod_artifact.save()

        base_commit_comparison = self.create_commit_comparison(
            organization=self.organization,
            head_sha=commit_comparison.base_sha,
            base_sha="0000000000000000000000000000000000000000",
        )
        base_file = self.create_file(name="base_artifact.apk", type="application/octet-stream")
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=base_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id=self.preprod_artifact.app_id,
            commit_comparison=base_commit_comparison,
        )
        self.create_preprod_artifact_mobile_app_info(
            preprod_artifact=base_artifact,
            build_version="0.9.0",
            build_number=41,
        )

        analysis_file = self._create_analysis_file(self._make_analysis_data())
        head_size_metric = self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        base_analysis_file = self.create_file(name="base_analysis.json", type="application/json")
        base_size_metric = self.create_preprod_artifact_size_metrics(
            base_artifact,
            analysis_file_id=base_analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=900000,
            max_download_size=450000,
        )

        comparison_data = {
            "diff_items": [{"size_diff": 100, "path": "/test", "type": "added"}],
            "insight_diff_items": [],
            "size_metric_diff_item": {
                "metrics_artifact_type": PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                "identifier": None,
                "head_install_size": 1024000,
                "head_download_size": 512000,
                "base_install_size": 900000,
                "base_download_size": 450000,
            },
            "skipped_diff_item_comparison": False,
        }
        comparison_file = self._create_analysis_file(comparison_data)
        self.create_preprod_artifact_size_comparison(
            head_size_analysis=head_size_metric,
            base_size_analysis=base_size_metric,
            organization=self.organization,
            state=PreprodArtifactSizeComparison.State.SUCCESS,
            file_id=comparison_file.id,
        )
        return base_artifact

    def test_completed_state_with_base_build(self) -> None:
        base_artifact = self._create_base_build_from_commit()

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        data = response.json()
        assert data["baseBuildId"] == str(base_artifact.id)
        assert data["baseAppInfo"] is not None
        assert data["comparisons"] is not None
        assert len(data["comparisons"]) == 1
        comparison = data["comparisons"][0]
        assert comparison["state"] == "SUCCESS"
        assert comparison["metricsArtifactType"] == "MAIN_ARTIFACT"
        assert comparison["diffItems"] is not None
        assert comparison["sizeMetricDiff"] is not None
        assert comparison["sizeMetricDiff"]["metricsArtifactType"] == "MAIN_ARTIFACT"

    def test_completed_state_with_explicit_base_id(self) -> None:
        base_file = self.create_file(name="base_artifact.apk", type="application/octet-stream")
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=base_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id=self.preprod_artifact.app_id,
        )
        self.create_preprod_artifact_mobile_app_info(
            preprod_artifact=base_artifact,
            build_version="0.9.0",
            build_number=41,
        )

        analysis_file = self._create_analysis_file(self._make_analysis_data())
        head_size_metric = self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        base_analysis_file = self.create_file(name="base_analysis.json", type="application/json")
        base_size_metric = self.create_preprod_artifact_size_metrics(
            base_artifact,
            analysis_file_id=base_analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=900000,
            max_download_size=450000,
        )

        comparison_data = {
            "diff_items": [],
            "insight_diff_items": [],
            "size_metric_diff_item": {
                "metrics_artifact_type": PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
                "identifier": None,
                "head_install_size": 1024000,
                "head_download_size": 512000,
                "base_install_size": 900000,
                "base_download_size": 450000,
            },
            "skipped_diff_item_comparison": False,
        }
        comparison_file = self._create_analysis_file(comparison_data)
        self.create_preprod_artifact_size_comparison(
            head_size_analysis=head_size_metric,
            base_size_analysis=base_size_metric,
            organization=self.organization,
            state=PreprodArtifactSizeComparison.State.SUCCESS,
            file_id=comparison_file.id,
        )

        response = self.client.get(self._get_url() + f"?baseArtifactId={base_artifact.id}")

        assert response.status_code == 200
        data = response.json()
        assert data["baseBuildId"] == str(base_artifact.id)
        assert data["comparisons"] is not None

    def test_base_build_from_commit_with_expired_size_analysis_is_ignored(self) -> None:
        base_artifact = self._create_base_build_from_commit()
        base_artifact.update(date_size_analysis_expires=timezone.now() - timedelta(days=1))

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "COMPLETED"
        assert data["baseBuildId"] is None
        assert data["comparisons"] is None

    def test_explicit_base_build_with_expired_size_analysis(self) -> None:
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            app_id=self.preprod_artifact.app_id,
            date_size_analysis_expires=timezone.now() - timedelta(days=1),
        )
        analysis_file = self._create_analysis_file(self._make_analysis_data())
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
        )

        response = self.client.get(self._get_url() + f"?baseArtifactId={base_artifact.id}")

        assert response.status_code == 404
        assert response.json()["detail"] == "The requested base build's size data has expired."

    def test_expired_explicit_base_build(self) -> None:
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            app_id=self.preprod_artifact.app_id,
            date_expires=timezone.now() - timedelta(days=1),
        )
        analysis_file = self._create_analysis_file(self._make_analysis_data())
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
        )

        response = self.client.get(self._get_url() + f"?baseArtifactId={base_artifact.id}")

        assert response.status_code == 404
        assert "base preprod artifact does not exist" in response.json()["detail"]

    def test_expired_artifact(self) -> None:
        self.preprod_artifact.update(date_expires=timezone.now() - timedelta(days=1))

        response = self.client.get(self._get_url())

        assert response.status_code == 404
        assert response.json()["detail"] == "The requested preprod artifact does not exist"

    def test_expired_size_analysis(self) -> None:
        self.preprod_artifact.update(date_size_analysis_expires=timezone.now() - timedelta(days=1))

        response = self.client.get(self._get_url())

        assert response.status_code == 404
        assert response.json()["detail"] == "This build's size data has expired."

    def test_comparison_without_file_id(self) -> None:
        comparison = self._create_and_fetch_comparison(comparison_file_id=None)

        assert comparison["state"] == "FAILED"
        assert comparison["errorCode"] == "FILE_ERROR"
        assert comparison["errorMessage"] == "Comparison file missing"

    def test_comparison_file_not_found(self) -> None:
        comparison = self._create_and_fetch_comparison(comparison_file_id=999999)

        assert comparison["state"] == "FAILED"
        assert comparison["errorCode"] == "FILE_ERROR"
        assert comparison["errorMessage"] == "Comparison file not found"

    def test_invalid_state(self) -> None:
        self.create_preprod_artifact_size_metrics(self.preprod_artifact, state=99)

        response = self.client.get(self._get_url())

        assert response.status_code == 500
        assert response.json() == {"detail": "There was an error retrieving size analysis results"}

    def test_completed_state_without_analysis_file_id(self) -> None:
        self.create_preprod_artifact_size_metrics(self.preprod_artifact, analysis_file_id=None)

        response = self.client.get(self._get_url())

        assert response.status_code == 500
        assert response.json() == {"detail": "There was an error retrieving size analysis results"}

    def test_completed_state_analysis_file_not_found(self) -> None:
        self.create_preprod_artifact_size_metrics(self.preprod_artifact, analysis_file_id=999999)

        response = self.client.get(self._get_url())

        assert response.status_code == 404
        assert response.json() == {"detail": "Analysis file not found"}

    def test_invalid_base_id(self) -> None:
        analysis_file = self._create_analysis_file(self._make_analysis_data())

        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        response = self.client.get(self._get_url() + "?baseArtifactId=999999")

        assert response.status_code == 404
        assert "base preprod artifact does not exist" in response.json()["detail"]

    def test_same_org_artifact_without_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        limited_user = self.create_user()
        accessible_team = self.create_team(organization=self.organization)
        self.project.add_team(accessible_team)
        self.create_member(
            user=limited_user,
            organization=self.organization,
            teams=[accessible_team],
            has_global_access=False,
        )
        restricted_project = self.create_project(organization=self.organization)
        restricted_file = self.create_file(
            name="restricted_artifact.apk", type="application/octet-stream"
        )
        restricted_artifact = self.create_preprod_artifact(
            project=restricted_project,
            file_id=restricted_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.restricted.app",
        )

        self.login_as(user=limited_user)
        response = self.client.get(self._get_url(artifact_id=restricted_artifact.id))

        assert response.status_code == 404
        assert "The requested preprod artifact does not exist" in response.json()["detail"]

    def test_cross_org_artifact_access(self) -> None:
        other_org = self.create_organization(owner=self.user)
        other_project = self.create_project(organization=other_org)
        other_file = self.create_file(name="other_artifact.apk", type="application/octet-stream")
        other_artifact = self.create_preprod_artifact(
            project=other_project,
            file_id=other_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.other.app",
        )

        response = self.client.get(self._get_url(artifact_id=other_artifact.id))
        assert response.status_code == 404
        assert "The requested preprod artifact does not exist" in response.json()["detail"]

    def test_base_artifact_different_project(self) -> None:
        other_project = self.create_project(organization=self.organization)
        other_file = self.create_file(name="other_artifact.apk", type="application/octet-stream")
        other_artifact = self.create_preprod_artifact(
            project=other_project,
            file_id=other_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.other.app",
        )

        analysis_file = self._create_analysis_file(self._make_analysis_data())

        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        response = self.client.get(self._get_url() + f"?baseArtifactId={other_artifact.id}")

        assert response.status_code == 404
        assert "base preprod artifact does not exist" in response.json()["detail"]

    def test_base_artifact_different_org(self) -> None:
        other_org = self.create_organization(owner=self.user)
        other_project = self.create_project(organization=other_org)
        other_file = self.create_file(name="other_artifact.apk", type="application/octet-stream")
        other_artifact = self.create_preprod_artifact(
            project=other_project,
            file_id=other_file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.other.app",
        )

        analysis_file = self._create_analysis_file(self._make_analysis_data())

        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        response = self.client.get(self._get_url() + f"?baseArtifactId={other_artifact.id}")

        assert response.status_code == 404
        assert "base preprod artifact does not exist" in response.json()["detail"]

    def _fetch_completed_status(self) -> str | None:
        analysis_file = self._create_analysis_file(self._make_analysis_data())
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            analysis_file_id=analysis_file.id,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        return response.json()["status"]

    def test_status_null_when_status_checks_off(self) -> None:
        self.project.update_option(ENABLED_OPTION_KEY, False)

        assert self._fetch_completed_status() is None

    def test_status_success_when_under_limit(self) -> None:
        self.project.update_option(
            RULES_OPTION_KEY,
            '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 100000000000}]',
        )

        assert self._fetch_completed_status() == "success"

    def test_status_action_required_when_over_limit(self) -> None:
        self.project.update_option(
            RULES_OPTION_KEY,
            '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 1}]',
        )

        assert self._fetch_completed_status() == "action_required"
