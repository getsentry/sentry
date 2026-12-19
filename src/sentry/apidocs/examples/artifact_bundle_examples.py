from drf_spectacular.utils import OpenApiExample

from sentry.api.serializers.models.artifactbundle import ArtifactBundlesSerializerResponse

ARTIFACT_BUNDLE: ArtifactBundlesSerializerResponse = {
    "bundleId": "7227e105-744e-4066-8c69-3e5e344723fc",
    "associations": [{"release": "frontend@1.2.3", "dist": None}],
    "fileCount": 4,
    "dateModified": "2026-03-24T23:31:18Z",
    "date": "2026-03-24T23:31:18Z",
}


class ArtifactBundleExamples:
    LIST_PROJECT_ARTIFACT_BUNDLES = [
        OpenApiExample(
            "List a project's artifact bundles",
            value=[ARTIFACT_BUNDLE],
            status_codes=["200"],
            response_only=True,
        )
    ]
