from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase
from sentry.models.artifactbundle import ProjectArtifactBundle, ReleaseArtifactBundle


class ProjectArtifactBundleFilesDocsTest(APIDocsTestCase):
    def setUp(self) -> None:
        artifact_bundle = self.create_artifact_bundle(
            self.organization, artifact_count=6, fixture_path="artifact_bundle_debug_ids"
        )
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=artifact_bundle,
        )
        ReleaseArtifactBundle.objects.create(
            organization_id=self.organization.id,
            release_name="1.0",
            dist_name="android",
            artifact_bundle=artifact_bundle,
        )
        self.url = reverse(
            "sentry-api-0-project-artifact-bundle-files",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
                "bundle_id": artifact_bundle.bundle_id,
            },
        )
        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        request = RequestFactory().get(self.url)

        assert len(response.data["files"]) == 6
        self.validate_schema(request, response)
