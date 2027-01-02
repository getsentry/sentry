from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase
from sentry.models.artifactbundle import ProjectArtifactBundle, ReleaseArtifactBundle


class ArtifactBundlesDocsTest(APIDocsTestCase):
    def setUp(self) -> None:
        self.artifact_bundle = self.create_artifact_bundle(self.organization, artifact_count=6)
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=self.artifact_bundle,
        )
        ReleaseArtifactBundle.objects.create(
            organization_id=self.organization.id,
            release_name="1.0",
            dist_name="android",
            artifact_bundle=self.artifact_bundle,
        )
        self.url = reverse(
            "sentry-api-0-artifact-bundles",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        request = RequestFactory().get(self.url)

        self.validate_schema(request, response)

    def test_delete(self) -> None:
        url = f"{self.url}?bundleId={self.artifact_bundle.bundle_id}"
        response = self.client.delete(url)
        request = RequestFactory().delete(url)

        assert response.status_code == 204
        self.validate_schema(request, response)
