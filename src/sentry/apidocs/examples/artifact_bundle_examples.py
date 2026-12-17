from drf_spectacular.utils import OpenApiExample

from sentry.api.serializers.models.artifactbundle import (
    ArtifactBundleFilesResponse,
    ArtifactBundlesSerializerResponse,
)

ARTIFACT_BUNDLE: ArtifactBundlesSerializerResponse = {
    "bundleId": "7227e105-744e-4066-8c69-3e5e344723fc",
    "associations": [{"release": "frontend@1.0.0", "dist": None}],
    "fileCount": 2,
    "dateModified": "2024-01-01T00:00:00Z",
    "date": "2024-01-01T00:00:00Z",
}

ARTIFACT_BUNDLE_FILES: ArtifactBundleFilesResponse = {
    **ARTIFACT_BUNDLE,
    "files": [
        {
            "id": "ZmlsZXMvXy9fL21haW4uanM=",
            "fileType": 2,
            "filePath": "~/main.js",
            "fileSize": 1024,
            "debugId": "eb6e60f1-65ff-4f6f-adff-f1bbeded627b",
            "sourcemap": "main.js.map",
        },
        {
            "id": "ZmlsZXMvXy9fL21haW4uanMubWFw",
            "fileType": 3,
            "filePath": "~/main.js.map",
            "fileSize": 2048,
            "debugId": "eb6e60f1-65ff-4f6f-adff-f1bbeded627b",
            "sourcemap": None,
        },
    ],
}


class ArtifactBundleExamples:
    LIST_ARTIFACT_BUNDLES = [
        OpenApiExample(
            "Return a list of artifact bundles for a project",
            value=[ARTIFACT_BUNDLE],
            response_only=True,
            status_codes=["200"],
        )
    ]

    LIST_ARTIFACT_BUNDLE_FILES = [
        OpenApiExample(
            "Return an artifact bundle and its files",
            value=ARTIFACT_BUNDLE_FILES,
            response_only=True,
            status_codes=["200"],
        )
    ]
