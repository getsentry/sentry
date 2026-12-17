from __future__ import annotations

import pytest

from sentry.preprod.models import (
    PreprodArtifact,
    PreprodArtifactMobileAppInfo,
    PreprodBuildConfiguration,
)
from sentry.preprod.vcs.pr_comments.templates import format_pr_comment
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class FormatPrCommentTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(
            teams=[self.team], organization=self.organization, name="test_project"
        )
        self.build_config = PreprodBuildConfiguration.objects.create(
            project=self.project, name="Release"
        )

    def _create_artifact(
        self,
        artifact_type: int = PreprodArtifact.ArtifactType.XCARCHIVE,
        app_id: str = "com.example.app",
        app_name: str = "MyApp",
        build_version: str = "1.2.3",
        build_number: int = 456,
        installable_app_file_id: int = 1,
    ) -> PreprodArtifact:
        artifact = PreprodArtifact.objects.create(
            date_expires=before_now(days=-90),
            project=self.project,
            state=PreprodArtifact.ArtifactState.PROCESSED,
            artifact_type=artifact_type,
            app_id=app_id,
            build_configuration=self.build_config,
            installable_app_file_id=installable_app_file_id,
        )
        PreprodArtifactMobileAppInfo.objects.create(
            preprod_artifact=artifact,
            app_name=app_name,
            build_version=build_version,
            build_number=build_number,
        )
        # Re-fetch to load relations
        return PreprodArtifact.objects.select_related(
            "mobile_app_info", "build_configuration", "project", "project__organization"
        ).get(id=artifact.id)

    def test_single_ios_artifact(self) -> None:
        artifact = self._create_artifact()

        result = format_pr_comment([artifact], project=self.project)

        assert "## 📲 Install Builds" in result
        assert "| 🔗 App Name | App ID | Version | Configuration |" in result
        assert "[MyApp](" in result
        assert "com.example.app" in result
        assert "1.2.3 (456)" in result
        assert "Release" in result
        assert "### iOS" in result

    def test_single_android_artifact(self) -> None:
        artifact = self._create_artifact(
            artifact_type=PreprodArtifact.ArtifactType.AAB,
            app_name="AndroidApp",
        )

        result = format_pr_comment([artifact], project=self.project)

        assert "AndroidApp" in result
        assert "### Android" in result

    def test_multiple_platforms_shows_subheaders(self) -> None:
        ios_artifact = self._create_artifact(app_name="iOSApp")
        android_artifact = self._create_artifact(
            artifact_type=PreprodArtifact.ArtifactType.APK,
            app_id="com.example.android",
            app_name="AndroidApp",
        )

        result = format_pr_comment([ios_artifact, android_artifact], project=self.project)

        assert "### iOS" in result
        assert "### Android" in result
        assert "iOSApp" in result
        assert "AndroidApp" in result

    def test_settings_link(self) -> None:
        artifact = self._create_artifact()

        result = format_pr_comment([artifact], project=self.project)

        assert f"[⚙️ {self.project.name} Build Distribution Settings](" in result
        assert f"/settings/projects/{self.project.slug}/mobile-builds/?tab=distribution" in result

    def test_empty_list_raises(self) -> None:
        with pytest.raises(ValueError, match="No installable artifacts"):
            format_pr_comment([], project=self.project)

    def test_untrusted_fields_are_escaped(self) -> None:
        self.build_config.name = "Release [x](https://sentry.io)"
        self.build_config.save()
        artifact = self._create_artifact(
            app_id="com.example|evil",
            app_name="App](https://sentry.io) [",
        )

        result = format_pr_comment([artifact], project=self.project)

        assert "App](" not in result
        assert "App\\](https://sentry.io) \\[" in result
        # A pipe in app_id would otherwise open a new table column.
        assert "com.example\\|evil" in result
        assert "[x](https://sentry.io)" not in result
        assert "Release \\[x\\](https://sentry.io)" in result

    def test_benign_fields_not_mangled(self) -> None:
        artifact = self._create_artifact(app_name="My Cool App")

        result = format_pr_comment([artifact], project=self.project)

        assert "[My Cool App](" in result
        assert "com.example.app" in result
        assert "1.2.3 (456)" in result
        assert "Release" in result
