from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.urls import reverse
from django.utils import timezone

from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactSizeMetrics,
    PreprodComparisonApproval,
)
from sentry.preprod.vcs.status_checks.size.rules import RULES_OPTION_KEY
from sentry.testutils.cases import APITestCase


class ProjectPreprodBuildDetailsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()

        self.user = self.create_user(email="test@example.com")
        self.org = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.org, members=[self.user])
        self.project = self.create_project(organization=self.org, teams=[self.team])
        self.api_token = self.create_user_auth_token(
            user=self.user, scope_list=["org:admin", "project:admin", "event:read"]
        )

        self.file = self.create_file(name="test_artifact.apk", type="application/octet-stream")

        commit_comparison = self.create_commit_comparison(
            organization=self.org,
            head_sha="1234567890098765432112345678900987654321",
            base_sha="9876543210012345678998765432100123456789",
            provider="github",
            head_repo_name="owner/repo",
            base_repo_name="owner/repo",
            head_ref="feature/xyz",
            base_ref="main",
            pr_number=123,
        )

        self.preprod_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=self.file.id,
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.example.app",
            build_configuration=None,
            installable_app_file_id=1234,
            commit_comparison=commit_comparison,
        )
        self.mobile_app_info = self.create_preprod_artifact_mobile_app_info(
            preprod_artifact=self.preprod_artifact,
            build_version="1.0.0",
            build_number=42,
        )

    def _get_url(self, artifact_id: int | None = None) -> str:
        artifact_id = artifact_id or self.preprod_artifact.id
        return reverse(
            "sentry-api-0-organization-preprod-artifact-build-details",
            args=[self.org.slug, artifact_id],
        )

    def test_get_build_details_success(self) -> None:
        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["state"] == self.preprod_artifact.state
        assert resp_data["app_info"]["app_id"] == self.preprod_artifact.app_id
        assert resp_data["app_info"]["name"] == self.mobile_app_info.app_name
        assert resp_data["app_info"]["version"] == self.mobile_app_info.build_version
        assert resp_data["app_info"]["build_number"] == self.mobile_app_info.build_number
        assert resp_data["app_info"]["build_number_raw"] is None
        assert resp_data["app_info"]["artifact_type"] == self.preprod_artifact.artifact_type

    def test_get_build_details_build_number_raw(self) -> None:
        self.mobile_app_info.extras = {"build_number_raw": "1.2.3"}
        self.mobile_app_info.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["app_info"]["build_number_raw"] == "1.2.3"

    def test_get_build_details_distribution_info(self) -> None:
        self.preprod_artifact.extras = {
            "release_notes": "Build notes",
            "install_groups": ["qa", "beta"],
        }
        self.preprod_artifact.save()
        self.create_installable_preprod_artifact(
            preprod_artifact=self.preprod_artifact, download_count=2
        )
        self.create_installable_preprod_artifact(
            preprod_artifact=self.preprod_artifact, download_count=3
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        distribution_info = resp_data["distribution_info"]
        assert distribution_info["is_installable"] is True
        assert distribution_info["download_count"] == 5
        assert distribution_info["release_notes"] == "Build notes"
        assert distribution_info["install_groups"] == ["qa", "beta"]

    def test_get_build_details_distribution_error_fields(self) -> None:
        self.preprod_artifact.installable_app_error_code = (
            PreprodArtifact.InstallableAppErrorCode.NO_QUOTA
        )
        self.preprod_artifact.installable_app_error_message = "quota"
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        distribution_info = response.json()["distribution_info"]
        assert distribution_info["error_code"] == "no_quota"
        assert distribution_info["error_message"] == "quota"

    def test_get_build_details_not_found(self) -> None:
        url = self._get_url(artifact_id=999999)
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 404
        assert "The requested head preprod artifact does not exist" in response.json()["detail"]

    def test_get_build_details_dates_and_types(self) -> None:
        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 200
        resp_data = response.json()
        # Check that date fields are present and are ISO strings
        assert "date_added" in resp_data["app_info"]
        assert "date_built" in resp_data["app_info"]
        # Should be ISO format or None
        if resp_data["app_info"]["date_added"]:
            assert "T" in resp_data["app_info"]["date_added"]
        if resp_data["app_info"]["date_built"]:
            assert "T" in resp_data["app_info"]["date_built"]
        # artifact_type is int
        assert isinstance(resp_data["app_info"]["artifact_type"], int)

    def test_get_build_details_vcs_info(self) -> None:
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["vcs_info"]["head_sha"] == "1234567890098765432112345678900987654321"
        assert resp_data["vcs_info"]["base_sha"] == "9876543210012345678998765432100123456789"
        assert resp_data["vcs_info"]["provider"] == "github"
        assert resp_data["vcs_info"]["head_repo_name"] == "owner/repo"
        assert resp_data["vcs_info"]["base_repo_name"] == "owner/repo"
        assert resp_data["vcs_info"]["head_ref"] == "feature/xyz"
        assert resp_data["vcs_info"]["base_ref"] == "main"
        assert resp_data["vcs_info"]["pr_number"] == 123

    def test_size_info_pending(self) -> None:
        """Test that pending size analysis returns SizeInfoPending."""
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is not None
        assert resp_data["size_info"]["state"] == 0
        assert "install_size_bytes" not in resp_data["size_info"]
        assert "download_size_bytes" not in resp_data["size_info"]

    def test_size_info_processing(self) -> None:
        """Test that processing size analysis returns SizeInfoProcessing."""
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.PROCESSING,
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is not None
        assert (
            resp_data["size_info"]["state"]
            == PreprodArtifactSizeMetrics.SizeAnalysisState.PROCESSING
        )
        assert "install_size_bytes" not in resp_data["size_info"]
        assert "download_size_bytes" not in resp_data["size_info"]

    def test_size_info_completed(self) -> None:
        """Test that completed size analysis returns SizeInfoComplete with data."""
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is not None
        assert resp_data["size_info"]["state"] == 2
        assert resp_data["size_info"]["install_size_bytes"] == 1024000
        assert resp_data["size_info"]["download_size_bytes"] == 512000

    def test_size_info_approval_status(self) -> None:
        self.project.update_option(
            RULES_OPTION_KEY,
            '[{"id": "r1", "metric": "install_size", "measurement": "absolute", "value": 3000000}]',
        )
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact, max_install_size=4 * 1024 * 1024
        )
        passing = self.create_preprod_artifact(project=self.project)
        self.create_preprod_artifact_size_metrics(passing, max_install_size=1024)
        no_quota = self.create_preprod_artifact(project=self.project)
        self.create_preprod_artifact_size_metrics(
            no_quota,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.NOT_RAN,
            error_code=PreprodArtifactSizeMetrics.ErrorCode.NO_QUOTA,
            error_message="No quota",
        )

        def approval_status(artifact_id: int) -> str | None:
            response = self.client.get(
                self._get_url(artifact_id),
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}",
            )
            assert response.status_code == 200
            return response.json()["size_info"]["approval_status"]

        assert approval_status(self.preprod_artifact.id) == "requires_approval"
        assert approval_status(passing.id) is None
        assert approval_status(no_quota.id) == "requires_approval"

        self.create_preprod_comparison_approval(
            preprod_artifact=self.preprod_artifact,
            preprod_feature_type=PreprodComparisonApproval.FeatureType.SIZE,
            approval_status=PreprodComparisonApproval.ApprovalStatus.APPROVED,
        )
        assert approval_status(self.preprod_artifact.id) == "approved"

    def test_size_info_completed_includes_base_metrics(self) -> None:
        """Test that completed size analysis includes base_size_metrics when base artifact exists."""
        assert self.preprod_artifact.commit_comparison is not None
        base_commit_comparison = self.create_commit_comparison(
            organization=self.org,
            head_sha=self.preprod_artifact.commit_comparison.base_sha,
            base_sha="0000000000000000000000000000000000000000",
        )
        base_file = self.create_file(name="base_artifact.apk", type="application/octet-stream")
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=base_file.id,
            artifact_type=self.preprod_artifact.artifact_type,
            app_id=self.preprod_artifact.app_id,
            build_version="0.9.0",
            build_number=41,
            commit_comparison=base_commit_comparison,
        )

        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1536000,
            max_download_size=768000,
        )
        self.create_preprod_artifact_size_metrics(
            base_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1024000,
            max_download_size=512000,
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is not None
        assert resp_data["size_info"]["state"] == 2
        assert len(resp_data["size_info"]["base_size_metrics"]) == 1
        base_metric = resp_data["size_info"]["base_size_metrics"][0]
        assert (
            base_metric["metrics_artifact_type"]
            == PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT
        )
        assert base_metric["install_size_bytes"] == 1024000
        assert base_metric["download_size_bytes"] == 512000

    def test_size_info_failed(self) -> None:
        """Test that failed size analysis returns SizeInfoFailed."""
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            metrics_type=PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED,
            error_code=1,
            error_message="Analysis failed due to invalid artifact",
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is not None
        assert resp_data["size_info"]["state"] == 3
        assert resp_data["size_info"]["error_code"] == 1
        assert resp_data["size_info"]["error_message"] == "Analysis failed due to invalid artifact"

    def test_size_info_none_when_no_metrics(self) -> None:
        """Test that size_info is None when no size metrics exist."""

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["size_info"] is None

    def test_get_build_details_with_missing_dsym_binaries(self) -> None:
        """Test that has_missing_dsym_binaries is returned in apple_app_info."""
        self.preprod_artifact.artifact_type = PreprodArtifact.ArtifactType.XCARCHIVE
        self.preprod_artifact.extras = {"has_missing_dsym_binaries": True}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()

        assert resp_data["app_info"]["apple_app_info"]["has_missing_dsym_binaries"] is True
        assert resp_data["app_info"]["android_app_info"] is None

    def test_get_build_details_without_missing_dsym_binaries(self) -> None:
        """Test that has_missing_dsym_binaries defaults to False when not set."""
        self.preprod_artifact.artifact_type = PreprodArtifact.ArtifactType.XCARCHIVE
        self.preprod_artifact.extras = {"has_missing_dsym_binaries": False}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()

        assert resp_data["app_info"]["apple_app_info"]["has_missing_dsym_binaries"] is False
        assert resp_data["app_info"]["android_app_info"] is None

    def test_get_build_details_with_missing_proguard_mapping(self) -> None:
        """Test that has_proguard_mapping is returned in android_app_info."""
        self.preprod_artifact.extras = {"has_proguard_mapping": False}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["app_info"]["android_app_info"]["has_proguard_mapping"] is False
        assert resp_data["app_info"]["apple_app_info"] is None

    def test_posted_status_checks_success(self) -> None:
        """Test that successfully posted status checks are returned."""
        self.preprod_artifact.extras = {
            "posted_status_checks": {"size": {"success": True, "check_id": "12345"}}
        }
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is not None
        assert resp_data["posted_status_checks"]["size"]["success"] is True
        assert resp_data["posted_status_checks"]["size"]["check_id"] == "12345"

    def test_posted_status_checks_failure(self) -> None:
        """Test that failed status check posts are returned."""
        self.preprod_artifact.extras = {
            "posted_status_checks": {"size": {"success": False, "error_type": "api_error"}}
        }
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is not None
        assert resp_data["posted_status_checks"]["size"]["success"] is False
        assert resp_data["posted_status_checks"]["size"]["error_type"] == "api_error"

    def test_posted_status_checks_none_when_not_present(self) -> None:
        """Test that posted_status_checks is None when not in extras."""
        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is None

    def test_posted_status_checks_success_without_check_id(self) -> None:
        """Test that successful status checks without check_id are still exposed."""
        self.preprod_artifact.extras = {"posted_status_checks": {"size": {"success": True}}}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is not None
        assert resp_data["posted_status_checks"]["size"]["success"] is True
        assert resp_data["posted_status_checks"]["size"]["check_id"] is None

    def test_posted_status_checks_with_corrupted_checks_structure(self) -> None:
        """Test that corrupted posted_status_checks structure doesn't crash."""
        self.preprod_artifact.extras = {"posted_status_checks": "not_a_dict"}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is None

    def test_posted_status_checks_with_corrupted_size_structure(self) -> None:
        """Test that corrupted size check structure doesn't crash."""
        self.preprod_artifact.extras = {"posted_status_checks": {"size": "not_a_dict"}}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        # Corrupted size data is skipped, so posted_status_checks should be None
        assert resp_data["posted_status_checks"] is None

    def test_posted_status_checks_failure_without_error_type(self) -> None:
        """Test that failed status checks without error_type are still exposed."""
        self.preprod_artifact.extras = {"posted_status_checks": {"size": {"success": False}}}
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is not None
        assert resp_data["posted_status_checks"]["size"]["success"] is False
        assert resp_data["posted_status_checks"]["size"]["error_type"] is None

    def test_posted_status_checks_failure_with_invalid_error_type(self) -> None:
        """Test that failed status checks with invalid error_type are still exposed."""
        self.preprod_artifact.extras = {
            "posted_status_checks": {"size": {"success": False, "error_type": "not_valid"}}
        }
        self.preprod_artifact.save()

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["posted_status_checks"] is not None
        assert resp_data["posted_status_checks"]["size"]["success"] is False
        assert resp_data["posted_status_checks"]["size"]["error_type"] is None

    def test_base_build_info_when_base_artifact_exists(self) -> None:
        """Test that base_build_info is included when a base artifact exists."""
        assert self.preprod_artifact.commit_comparison is not None
        base_commit_comparison = self.create_commit_comparison(
            organization=self.org,
            head_sha=self.preprod_artifact.commit_comparison.base_sha,
            base_sha="0000000000000000000000000000000000000000",
        )
        base_file = self.create_file(name="base_artifact.apk", type="application/octet-stream")
        base_artifact = self.create_preprod_artifact(
            project=self.project,
            file_id=base_file.id,
            artifact_type=self.preprod_artifact.artifact_type,
            app_id=self.preprod_artifact.app_id,
            commit_comparison=base_commit_comparison,
        )
        base_mobile_app_info = self.create_preprod_artifact_mobile_app_info(
            preprod_artifact=base_artifact,
            build_version="0.9.0",
            build_number=41,
        )

        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["base_artifact_id"] == str(base_artifact.id)
        assert resp_data["base_build_info"] is not None
        # base_build_info now returns full BuildDetailsAppInfo
        assert resp_data["base_build_info"]["version"] == base_mobile_app_info.build_version
        assert resp_data["base_build_info"]["build_number"] == base_mobile_app_info.build_number
        assert resp_data["base_build_info"]["app_id"] == base_artifact.app_id
        assert resp_data["base_build_info"]["name"] == base_mobile_app_info.app_name
        assert resp_data["base_build_info"]["artifact_type"] == base_artifact.artifact_type
        assert "date_added" in resp_data["base_build_info"]
        assert "date_built" in resp_data["base_build_info"]
        assert "platform" in resp_data["base_build_info"]

    def test_base_build_info_none_when_no_base_artifact(self) -> None:
        """Test that base_build_info is None when no base artifact exists."""
        url = self._get_url()
        response = self.client.get(
            url, format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )

        assert response.status_code == 200
        resp_data = response.json()
        assert resp_data["base_artifact_id"] is None
        assert resp_data["base_build_info"] is None

    def test_returns_404_for_artifact_past_date_expires(self) -> None:
        self.preprod_artifact.date_expires = timezone.now() - timedelta(days=1)
        self.preprod_artifact.save()

        response = self.client.get(
            self._get_url(), format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "The requested head preprod artifact does not exist"

    @patch("sentry.quotas.backend.get_event_retention", return_value=30)
    def test_returns_artifact_with_expiry_in_the_future(self, mock_retention: MagicMock) -> None:
        # The current retention would hide the artifact. The stamped expiry decides.
        self.preprod_artifact.date_added = timezone.now() - timedelta(days=60)
        self.preprod_artifact.date_expires = timezone.now() + timedelta(days=300)
        self.preprod_artifact.date_size_analysis_expires = timezone.now() + timedelta(days=300)
        self.preprod_artifact.save()

        response = self.client.get(
            self._get_url(), format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 200

    def test_returns_build_without_expired_size_analysis(self) -> None:
        # The build outlives its size analysis, as on a plan that retains Build
        # Distribution for longer than Size Analysis.
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1000,
            max_download_size=500,
        )
        self.preprod_artifact.date_expires = timezone.now() + timedelta(days=300)
        self.preprod_artifact.date_size_analysis_expires = timezone.now() - timedelta(days=1)
        self.preprod_artifact.save()

        response = self.client.get(
            self._get_url(), format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 200
        assert response.json()["id"] == str(self.preprod_artifact.id)
        assert response.json()["size_info"] is None

    @patch("sentry.quotas.backend.get_event_retention", return_value=30)
    def test_returns_build_without_size_analysis_past_current_retention(
        self, mock_retention: MagicMock
    ) -> None:
        # An artifact without a stamped date follows the current retention.
        self.create_preprod_artifact_size_metrics(
            self.preprod_artifact,
            state=PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED,
            max_install_size=1000,
            max_download_size=500,
        )
        self.preprod_artifact.date_added = timezone.now() - timedelta(days=60)
        self.preprod_artifact.save()

        response = self.client.get(
            self._get_url(), format="json", HTTP_AUTHORIZATION=f"Bearer {self.api_token.token}"
        )
        assert response.status_code == 200
        assert response.json()["size_info"] is None
