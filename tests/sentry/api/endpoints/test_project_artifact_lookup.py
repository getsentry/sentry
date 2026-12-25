import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from hashlib import sha1
from io import BytesIO
from typing import Any, cast
from unittest import mock
from uuid import uuid4

import meteorjson as orjson
import pytest
import requests
from django.core.files.base import ContentFile
from django.urls import reverse

from sentry.api.endpoints.artifact_lookup import (
    extract_file_stem,
    get_legacy_release_bundles,
    get_legacy_releasefile_by_file_url,
)
from sentry.models.artifactbundle import (
    ArtifactBundle,
    DebugIdArtifactBundle,
    ProjectArtifactBundle,
    ReleaseArtifactBundle,
)
from sentry.models.distribution import Distribution
from sentry.models.files.file import File
from sentry.models.files.fileblob import FileBlob
from sentry.models.project import Project
from sentry.models.releasefile import (
    ReleaseFile,
    read_artifact_index,
    update_artifact_index,
)
from sentry.tasks.assemble import assemble_artifacts
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.skips import requires_objectstore


def make_file(
    artifact_name: str,
    content: bytes,
    type: str = "artifact.bundle",
    headers: dict[str, str] | None = None,
) -> File:
    file = File.objects.create(name=artifact_name, type=type, headers=(headers or {}))
    file.putfile(BytesIO(content))
    return file


def make_compressed_zip_file(files: dict[str, dict[str, Any]]) -> bytes:
    def remove_and_return(dictionary: dict[str, Any], key: str) -> dict[str, Any]:
        dictionary.pop(key)
        return dictionary

    compressed = BytesIO()
    with zipfile.ZipFile(compressed, mode="w") as zip_file:
        for file_path, info in files.items():
            zip_file.writestr(file_path, bytes(info["content"]))

        zip_file.writestr(
            "manifest.json",
            orjson.dumps(
                {
                    # We remove the "content" key in the original dict, thus no subsequent calls should be made.
                    "files": {
                        file_path: remove_and_return(info, "content")
                        for file_path, info in files.items()
                    }
                }
            ).decode(),
        )
    compressed.seek(0)

    return compressed.getvalue()


def upload_bundle(
    bundle_file: bytes, project: Project, release: str | None = None, dist: str | None = None
) -> None:
    blob1 = FileBlob.from_file_with_organization(ContentFile(bundle_file), project.organization)
    total_checksum = sha1(bundle_file).hexdigest()

    return assemble_artifacts(
        org_id=project.organization.id,
        project_ids=[project.id],
        version=cast(str, release),
        dist=dist,
        checksum=total_checksum,
        chunks=[blob1.checksum],
    )


@pytest.mark.parametrize(
    ("path", "stem"),
    [
        ("https://example.com/bundle.js", "/bundle"),
        ("https://example.com/bundle.min.js", "/bundle"),
        ("https://example.com/assets/bundle.js", "/assets/bundle"),
        ("https://example.com/assets/bundle.min.js", "/assets/bundle"),
        ("https://example.com/assets/bundle.min.js?foo=1&bar=baz", "/assets/bundle"),
        ("https://example.com/assets/bundle.min.js#wat", "/assets/bundle"),
        ("https://example.com/assets/bundle.min.js?foo=1&bar=baz#wat", "/assets/bundle"),
        ("https://example.com/assets/bundle.js.map", "/assets/bundle"),
        ("app:///_next/server/pages/_error.js", "/_next/server/pages/_error"),
        ("app:///polyfills.e9f8f1606b76a9c9.js", "/polyfills.e9f8f1606b76a9c9"),
        ("~/path/to/app.js", "/path/to/app"),
        ("~/with/tilde", "/with/tilde"),
        ("/absolute/unix/path", "/absolute/unix/path"),
        ("https://example.com/", "/"),
        ("https://example.com/some/path/file.js", "/some/path/file"),
        ("https://example.com", "example.com"),
        ("https://example.com/资源/应用.min.js?v=✨", "/资源/应用"),
        ("https://例子.中国/路径/文件.js.map", "/路径/文件"),
        ("~/📦/bundle🚀.js#🔥", "/📦/bundle🚀"),
        ("application.js", "application.js"),
        ("", ""),
    ],
)
def test_extract_file_stem(path: str, stem: str) -> None:
    assert extract_file_stem(path) == stem
    # Symbolicator sends stems until it leaves normalization to Sentry.
    assert extract_file_stem(stem) == stem


@pytest.mark.parametrize(
    "path",
    [
        "https://example.com/app.js?u=https://cdn.example.com/vendor.js",
        "~~/app.js",
    ],
)
def test_extract_file_stem_second_pass_only_shortens(path: str) -> None:
    # A stem that still contains `://` or starts with `~` changes when it is normalized again. The
    # result is a suffix of the stem, so the substring match finds at least the same files.
    stem = extract_file_stem(path)
    assert stem.endswith(extract_file_stem(stem))


@requires_objectstore
class ObjectstoreArtifactLookupTest(APITestCase):
    endpoint = "sentry-api-0-project-artifact-lookup"

    def create_bundle(self) -> ArtifactBundle:
        bundle = self.create_artifact_bundle(org=self.organization, use_objectstore=True)
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=bundle,
        )
        self.login_as(self.user)
        return bundle

    def test_foreign_bundle_linked_to_project_returns_404(self) -> None:
        foreign_bundle = self.create_artifact_bundle(
            org=self.create_organization(), use_objectstore=True
        )
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=foreign_bundle,
        )
        self.login_as(self.user)

        response = self.get_response(
            self.organization.slug,
            self.project.slug,
            download=f"artifact_bundle/{foreign_bundle.id}",
        )
        assert response.status_code == 404

    def _get_redirect(self, bundle: ArtifactBundle, *, internal: bool) -> str:
        with (
            mock.patch("sentry.auth.system.is_internal_ip", return_value=internal),
            mock.patch("sentry.objectstore._IS_SYMBOLICATOR_CONTAINER", False),
        ):
            response = self.get_response(
                self.organization.slug, self.project.slug, download=f"artifact_bundle/{bundle.id}"
            )
        assert response.status_code == 302
        return response["Location"]

    def test_internal_redirect(self) -> None:
        bundle = self.create_bundle()
        location = self._get_redirect(bundle, internal=True)
        assert "/v1/objects/artifact_bundles/" in location
        assert "os_auth=" in location
        downloaded = requests.get(location, timeout=10)
        assert downloaded.status_code == 200
        assert sha1(downloaded.content).hexdigest() == bundle.get_checksum()

    @override_options({"sourcemaps.artifact-bundles.presigned-urls": True})
    def test_presigned_internal_redirect(self) -> None:
        bundle = self.create_bundle()
        location = self._get_redirect(bundle, internal=True)
        assert "os_sig=" in location
        downloaded = requests.get(location, timeout=10)
        assert downloaded.status_code == 200
        assert sha1(downloaded.content).hexdigest() == bundle.get_checksum()

    @override_options({"sourcemaps.artifact-bundles.presigned-urls": True})
    def test_presigned_external_redirect(self) -> None:
        bundle = self.create_bundle()
        location = self._get_redirect(bundle, internal=False)
        assert (
            f"/organizations/{self.organization.id}/objectstore/v1/objects/artifact_bundles/"
            in location
        )
        assert "os_sig=" in location
        assert "os_duration=300" in location
        assert "os_auth=" not in location
        downloaded = self.client.get(location)
        assert downloaded.status_code == 200
        assert sha1(close_streaming_response(downloaded)).hexdigest() == bundle.get_checksum()


class ArtifactLookupTest(APITestCase):
    def assert_download_matches_file(self, url: str, file_contents: bytes) -> None:
        response = self.client.get(url)
        file = BytesIO(file_contents)
        for chunk in response:
            assert file.read(len(chunk)) == chunk

    def create_archive(
        self,
        fields: dict[str, Any],
        files: dict[str, Any],
        dist: Distribution | None = None,
    ) -> tuple[ReleaseFile, bytes]:
        manifest = dict(
            fields, files={filename: {"url": f"fake://{filename}"} for filename in files}
        )
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, mode="w") as zf:
            zf.writestr("manifest.json", orjson.dumps(manifest).decode())
            for filename, content in files.items():
                zf.writestr(filename, content)

        buffer.seek(0)
        name = f"release-artifacts-{uuid.uuid4().hex}.zip"
        file_ = File.objects.create(name=name, type="release.bundle")
        file_.putfile(buffer)
        file_.update(timestamp=datetime(2021, 6, 11, 9, 13, 1, 317902, tzinfo=timezone.utc))

        return (
            cast(ReleaseFile, update_artifact_index(self.release, dist, file_)),
            buffer.getvalue(),
        )

    def lookup_with_legacy_calls(self, query: str) -> tuple[list[dict[str, Any]], int]:
        """
        Runs a lookup and counts the calls of the two legacy `ReleaseFile` queries.
        """
        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        with (
            mock.patch(
                "sentry.api.endpoints.artifact_lookup.get_legacy_release_bundles",
                wraps=get_legacy_release_bundles,
            ) as release_bundles,
            mock.patch(
                "sentry.api.endpoints.artifact_lookup.get_legacy_releasefile_by_file_url",
                wraps=get_legacy_releasefile_by_file_url,
            ) as release_files,
        ):
            response = self.client.get(f"{url}?{query}").json()
        return response, release_bundles.call_count + release_files.call_count

    def test_query_by_debug_ids(self) -> None:
        debug_id_a = "aaaaaaaa-0000-0000-0000-000000000000"
        debug_id_b = "bbbbbbbb-0000-0000-0000-000000000000"
        file_ab = make_compressed_zip_file(
            {
                "path/in/zip/a": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"foo_id",
                    "headers": {
                        "debug-id": debug_id_a,
                    },
                },
                "path/in/zip/b": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"bar_id",
                    "headers": {
                        "debug-id": debug_id_b,
                    },
                },
            },
        )
        upload_bundle(file_ab, self.project)

        debug_id_c = "cccccccc-0000-0000-0000-000000000000"
        file_c = make_compressed_zip_file(
            {
                "path/in/zip/c": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"baz_id",
                    "headers": {
                        "debug-id": debug_id_c,
                    },
                },
            },
        )
        upload_bundle(file_c, self.project)

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        # query by one debug-id
        response = self.client.get(f"{url}?debug_id={debug_id_a}").json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], file_ab)

        # query by another debug-id pointing to the same bundle
        response = self.client.get(f"{url}?debug_id={debug_id_b}").json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], file_ab)

        # query by another debug-id pointing to different bundles
        response = self.client.get(f"{url}?debug_id={debug_id_c}").json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], file_c)

    def test_query_by_url(self) -> None:
        debug_id_a = "aaaaaaaa-0000-0000-0000-000000000000"
        dist = self.release.add_dist("whatever")

        file_a = make_compressed_zip_file(
            {
                "path/in/zip": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"foo_url",
                    "headers": {
                        "debug-id": debug_id_a,
                    },
                },
            },
        )
        upload_bundle(file_a, self.project, self.release.version, dist.name)

        file_b = make_compressed_zip_file(
            {
                "path/in/zip_a": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"foo_url",
                },
                "path/in/zip_b": {
                    "url": "~/path/to/other/app.js",
                    "type": "source_map",
                    "content": b"bar_url",
                },
            },
        )
        upload_bundle(file_b, self.project, self.release.version, dist.name)

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        # query by url that is in both files, so we get both files
        response = self.client.get(
            f"{url}?release={self.release.version}&dist={dist.name}&url=path/to/app"
        ).json()

        assert len(response) == 2
        assert response[0]["type"] == "bundle"
        assert response[1]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], file_a)
        self.assert_download_matches_file(response[1]["url"], file_b)

        # query by both debug-id and url with overlapping bundles
        response = self.client.get(
            f"{url}?release={self.release.version}&dist={dist.name}&debug_id={debug_id_a}&url=path/to/app"
        ).json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], file_a)

    def test_query_by_url_from_releasefiles(self) -> None:
        file_headers = {"Sourcemap": "application.js.map"}
        file = make_file("application.js", b"wat", "release.file", file_headers)
        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=self.release.id,
            file=file,
            name="http://example.com/application.js",
        )

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        response = self.client.get(
            f"{url}?release={self.release.version}&url=application.js"
        ).json()

        assert len(response) == 1
        assert response[0]["type"] == "file"
        assert response[0]["abs_path"] == "http://example.com/application.js"
        assert response[0]["headers"] == file_headers
        self.assert_download_matches_file(response[0]["url"], b"wat")

        # query by a full url, which is reduced to its file stem
        response = self.client.get(
            url,
            {
                "release": self.release.version,
                "url": "https://cdn.example.org/application.min.js?v=1",
            },
        ).json()

        assert len(response) == 1
        assert response[0]["abs_path"] == "http://example.com/application.js"

    def test_query_by_unicode_url_from_releasefiles(self) -> None:
        file = make_file("应用.js", b"wat", "release.file")
        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=self.release.id,
            file=file,
            name="~/资源/应用🚀.js",
        )
        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        response = self.client.get(
            url,
            {"release": self.release.version, "url": "https://example.com/资源/应用🚀.min.js?v=✨"},
        ).json()

        assert len(response) == 1
        assert response[0]["abs_path"] == "~/资源/应用🚀.js"

    def test_query_by_url_from_legacy_bundle(self) -> None:
        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        assert read_artifact_index(self.release, None) is None

        archive1, archive1_file = self.create_archive(
            fields={},
            files={
                "foo": "foo1",
                "bar": "bar1",
            },
        )

        assert read_artifact_index(self.release, None) == {
            "files": {
                "fake://foo": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "foo",
                    "sha1": "18a16d4530763ef43321d306c9f6c59ffed33072",
                    "size": 4,
                },
                "fake://bar": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "bar",
                    "sha1": "763675d6a1d8d0a3a28deca62bb68abd8baf86f3",
                    "size": 4,
                },
            },
        }

        # Should download 1 archives as both files are within a single archive
        response = self.client.get(f"{url}?release={self.release.version}&url=foo&url=bar").json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)

        # Override `bar` file inside the index. It will now have different `sha1`` and different `archive_ident` as it comes from other archive.
        archive2, archive2_file = self.create_archive(
            fields={},
            files={
                "bar": "BAR1",
            },
        )

        assert read_artifact_index(self.release, None) == {
            "files": {
                "fake://foo": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "foo",
                    "sha1": "18a16d4530763ef43321d306c9f6c59ffed33072",
                    "size": 4,
                },
                "fake://bar": {
                    "archive_ident": archive2.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "bar",
                    "sha1": "7f9353c7b307875542883ba558a1692706fcad33",
                    "size": 4,
                },
            },
        }

        response = self.client.get(f"{url}?release={self.release.version}&url=foo").json()

        assert len(response) == 2
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)
        assert response[1]["type"] == "bundle"
        self.assert_download_matches_file(response[1]["url"], archive2_file)

        response = self.client.get(f"{url}?release={self.release.version}&url=bar").json()

        assert len(response) == 2
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)
        assert response[1]["type"] == "bundle"
        self.assert_download_matches_file(response[1]["url"], archive2_file)

    def test_query_by_url_and_dist_from_legacy_bundle(self) -> None:
        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        dist = self.release.add_dist("foo")

        archive1, archive1_file = self.create_archive(
            fields={},
            files={
                "foo": "foo2",
                "bar": "bar2",
            },
            dist=dist,
        )

        # No index for dist-less requests.
        assert read_artifact_index(self.release, None) is None

        assert read_artifact_index(self.release, dist) == {
            "files": {
                "fake://foo": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "foo",
                    "sha1": "aaadd94977b8fbf3f6fb09fc3bbbc9edbdfa8427",
                    "size": 4,
                },
                "fake://bar": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "bar",
                    "sha1": "033c4846b506a4a48e32cdf54515c91d3499adb3",
                    "size": 4,
                },
            },
        }

        # Should download 1 archives as both files are within a single archive
        response = self.client.get(
            f"{url}?release={self.release.version}&url=foo&url=bar&dist=foo"
        ).json()

        assert len(response) == 1
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)

        # Override `bar` file inside the index. It will now have different `sha1`` and different `archive_ident` as it comes from other archive.
        archive2, archive2_file = self.create_archive(
            fields={},
            files={
                "bar": "BAR2",
            },
            dist=dist,
        )

        assert read_artifact_index(self.release, dist) == {
            "files": {
                "fake://foo": {
                    "archive_ident": archive1.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "foo",
                    "sha1": "aaadd94977b8fbf3f6fb09fc3bbbc9edbdfa8427",
                    "size": 4,
                },
                "fake://bar": {
                    "archive_ident": archive2.ident,
                    "date_created": "2021-06-11T09:13:01.317902Z",
                    "filename": "bar",
                    "sha1": "528c5563f06a1e98954d17d365a219b68dd93baf",
                    "size": 4,
                },
            },
        }

        response = self.client.get(
            f"{url}?release={self.release.version}&dist={dist.name}&url=foo"
        ).json()

        assert len(response) == 2
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)
        assert response[1]["type"] == "bundle"
        self.assert_download_matches_file(response[1]["url"], archive2_file)

        # Should download 2 archives as they have different `archive_ident`
        response = self.client.get(
            f"{url}?release={self.release.version}&dist={dist.name}&url=bar"
        ).json()

        assert len(response) == 2
        assert response[0]["type"] == "bundle"
        self.assert_download_matches_file(response[0]["url"], archive1_file)
        assert response[1]["type"] == "bundle"
        self.assert_download_matches_file(response[1]["url"], archive2_file)

    @freeze_time("2023-05-23 10:00:00")
    def test_renewal_with_debug_id(self) -> None:
        for days_before, expected_date_added, debug_id in (
            (
                2,
                datetime.now(tz=timezone.utc) - timedelta(days=2),
                "2432d9ad-fe87-4f77-938d-50cc9b2b2e2a",
            ),
            (35, datetime.now(tz=timezone.utc), "ef88bc3e-d334-4809-9723-5c5dbc8bd4e9"),
        ):
            file_zip = make_compressed_zip_file(
                {
                    "path/in/zip/c": {
                        "url": "~/path/to/app.js",
                        "type": "source_map",
                        "content": b"baz_renew",
                        "headers": {
                            "debug-id": debug_id,
                        },
                    },
                },
            )
            file = make_file("bundle_c.zip", file_zip)
            bundle_id = uuid4()
            date_added = datetime.now(tz=timezone.utc) - timedelta(days=days_before)

            artifact_bundle = ArtifactBundle.objects.create(
                organization_id=self.organization.id,
                bundle_id=bundle_id,
                file=file,
                artifact_count=1,
                date_added=date_added,
            )
            ProjectArtifactBundle.objects.create(
                organization_id=self.organization.id,
                project_id=self.project.id,
                artifact_bundle=artifact_bundle,
                date_added=date_added,
            )
            DebugIdArtifactBundle.objects.create(
                organization_id=self.organization.id,
                debug_id=debug_id,
                artifact_bundle=artifact_bundle,
                date_added=date_added,
            )

            self.login_as(user=self.user)

            url = reverse(
                "sentry-api-0-project-artifact-lookup",
                kwargs={
                    "organization_id_or_slug": self.project.organization.slug,
                    "project_id_or_slug": self.project.slug,
                },
            )

            with self.tasks():
                self.client.get(f"{url}?debug_id={debug_id}")

            assert (
                ArtifactBundle.objects.get(id=artifact_bundle.id).date_added == expected_date_added
            )
            assert (
                ProjectArtifactBundle.objects.get(artifact_bundle_id=artifact_bundle.id).date_added
                == expected_date_added
            )
            assert (
                DebugIdArtifactBundle.objects.get(artifact_bundle_id=artifact_bundle.id).date_added
                == expected_date_added
            )

    @freeze_time("2023-05-23 10:00:00")
    def test_renewal_with_url(self) -> None:
        file_zip = make_compressed_zip_file(
            {
                "path/in/zip/c": {
                    "url": "~/path/to/app.js",
                    "type": "source_map",
                    "content": b"baz_renew",
                },
            },
        )
        file = make_file("bundle_c.zip", file_zip)

        for days_before, expected_date_added, release in (
            (
                2,
                datetime.now(tz=timezone.utc) - timedelta(days=2),
                self.create_release(version="1.0"),
            ),
            (35, datetime.now(tz=timezone.utc), self.create_release(version="2.0")),
        ):
            dist = release.add_dist("android")
            bundle_id = uuid4()
            date_added = datetime.now(tz=timezone.utc) - timedelta(days=days_before)

            artifact_bundle = ArtifactBundle.objects.create(
                organization_id=self.organization.id,
                bundle_id=bundle_id,
                file=file,
                artifact_count=1,
                date_added=date_added,
            )
            ProjectArtifactBundle.objects.create(
                organization_id=self.organization.id,
                project_id=self.project.id,
                artifact_bundle=artifact_bundle,
                date_added=date_added,
            )
            ReleaseArtifactBundle.objects.create(
                organization_id=self.organization.id,
                release_name=release.version,
                dist_name=dist.name,
                artifact_bundle=artifact_bundle,
                date_added=date_added,
            )

            self.login_as(user=self.user)

            url = reverse(
                "sentry-api-0-project-artifact-lookup",
                kwargs={
                    "organization_id_or_slug": self.project.organization.slug,
                    "project_id_or_slug": self.project.slug,
                },
            )

            with self.tasks():
                self.client.get(f"{url}?release={release.version}&dist={dist.name}&url=path/to/app")

            assert (
                ArtifactBundle.objects.get(id=artifact_bundle.id).date_added == expected_date_added
            )
            assert (
                ProjectArtifactBundle.objects.get(artifact_bundle_id=artifact_bundle.id).date_added
                == expected_date_added
            )
            assert (
                ReleaseArtifactBundle.objects.get(artifact_bundle_id=artifact_bundle.id).date_added
                == expected_date_added
            )

    def test_renewal_of_releasefiles(self) -> None:
        old_timestamp = datetime.now(tz=timezone.utc) - timedelta(days=45)

        file_headers = {"Sourcemap": "application.js.map"}
        file = make_file("application.js", b"wat", "release.file", file_headers)
        releasefile = ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=self.release.id,
            file=file,
            name="http://example.com/application.js",
            date_accessed=old_timestamp,
        )

        archive1, archive1_file = self.create_archive(
            fields={},
            files={
                "foo": "foo1",
                "bar": "bar1",
            },
        )
        archive1.date_accessed = old_timestamp
        archive1.save()

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        response = self.client.get(
            f"{url}?release={self.release.version}&url=application.js"
        ).json()

        # the lookup finds both, as the bundle is resolved only by the release
        assert len(response) == 2
        assert response[0]["type"] == "file"
        assert response[1]["type"] == "bundle"
        assert ReleaseFile.objects.get(id=releasefile.id).date_accessed > old_timestamp
        assert ReleaseFile.objects.get(id=archive1.id).date_accessed > old_timestamp

    def test_legacy_lookup_runs_by_default_for_release_without_release_files(self) -> None:
        self.login_as(user=self.user)

        response, legacy_calls = self.lookup_with_legacy_calls(
            f"release={self.release.version}&url=application.js"
        )

        assert response == []
        assert legacy_calls == 2

    @override_options({"sourcemaps.artifact-lookup.skip-legacy-without-release-files": True})
    def test_legacy_lookup_skipped_for_release_without_release_files(self) -> None:
        self.login_as(user=self.user)

        response, legacy_calls = self.lookup_with_legacy_calls(
            f"release={self.release.version}&url=application.js"
        )

        assert response == []
        assert legacy_calls == 0

    @override_options({"sourcemaps.artifact-lookup.skip-legacy-without-release-files": True})
    def test_legacy_lookup_not_skipped_for_release_with_release_files(self) -> None:
        file = make_file("application.js", b"wat", "release.file", {})
        releasefile = self.create_release_file(file=file, name="http://example.com/application.js")
        archive, _ = self.create_archive(fields={}, files={"foo": "foo1"})
        self.login_as(user=self.user)

        response, legacy_calls = self.lookup_with_legacy_calls(
            f"release={self.release.version}&url=application.js"
        )

        assert legacy_calls == 2
        assert [(artifact["id"], artifact["type"]) for artifact in response] == [
            (f"release_file/{releasefile.id}", "file"),
            (f"release_file/{archive.id}", "bundle"),
        ]

    @override_options({"sourcemaps.artifact-lookup.skip-legacy-without-release-files": True})
    def test_legacy_lookup_skip_checks_requested_dist(self) -> None:
        dist = self.release.add_dist("foo")
        file = make_file("application.js", b"wat", "release.file", {})
        releasefile = self.create_release_file(
            file=file, name="http://example.com/application.js", dist_id=dist.id
        )
        self.login_as(user=self.user)

        response, legacy_calls = self.lookup_with_legacy_calls(
            f"release={self.release.version}&url=application.js"
        )

        assert response == []
        assert legacy_calls == 0

        response, legacy_calls = self.lookup_with_legacy_calls(
            f"release={self.release.version}&dist={dist.name}&url=application.js"
        )

        assert legacy_calls == 2
        assert [artifact["id"] for artifact in response] == [f"release_file/{releasefile.id}"]

    def test_access_control(self) -> None:
        # release file
        file_a = make_file("application.js", b"wat", "release.file", {})
        release_file = ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=self.release.id,
            file=file_a,
            name="http://example.com/application.js",
        )

        # artifact bundle
        file_b_zip = make_compressed_zip_file(
            {
                "path/in/zip/c": {
                    "url": "~/path/to/app.js",
                    "type": "minified_source",
                    "content": b"accezzzz",
                    "headers": {},
                },
            },
        )
        file_b = make_file("bundle_b.zip", file_b_zip)
        bundle_id = uuid4()
        artifact_bundle = ArtifactBundle.objects.create(
            organization_id=self.organization.id,
            bundle_id=bundle_id,
            file=file_b,
            artifact_count=1,
        )
        ProjectArtifactBundle.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            artifact_bundle=artifact_bundle,
        )

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        # `self.user` has access to these files
        self.assert_download_matches_file(f"{url}?download=release_file/{release_file.id}", b"wat")
        self.assert_download_matches_file(
            f"{url}?download=artifact_bundle/{artifact_bundle.id}", file_b_zip
        )

        # legacy `File`-based download does not work
        response = self.client.get(f"{url}?download={file_a.id}")
        assert response.status_code == 400

        # with another user on a different org
        other_user = self.create_user()
        other_org = self.create_organization(name="other-org", owner=other_user)
        other_project = self.create_project(organization=other_org)
        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": other_org.slug,
                "project_id_or_slug": other_project.slug,
            },
        )
        self.login_as(user=other_user)

        # accessing foreign files should not work
        response = self.client.get(f"{url}?download=release_file/{release_file.id}")
        assert response.status_code == 404
        response = self.client.get(f"{url}?download=artifact_bundle/{artifact_bundle.id}")
        assert response.status_code == 404

    def test_cross_project_release_file_download_blocked(self) -> None:
        """Downloading a ReleaseFile from Project B via Project A's endpoint must return 404."""
        project_b = self.create_project(organization=self.organization, name="project-b")
        release_b = self.create_release(project=project_b, version="cross-proj-v1")

        secret_content = b"secret-data-from-project-b"
        file_b = make_file("secret.js", secret_content, "release.file", {})
        rf_b = ReleaseFile.objects.create(
            organization_id=self.organization.id,
            release_id=release_b.id,
            file=file_b,
            name="http://example.com/secret.js",
        )

        self.login_as(user=self.user)

        url_a = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        response = self.client.get(f"{url_a}?download=release_file/{rf_b.id}")
        assert response.status_code == 404

    def test_same_project_release_file_download_allowed(self) -> None:
        """Downloading a ReleaseFile through the project that owns the release must succeed."""
        file_content = b"legitimate-project-a-data"
        file_a = make_file("app.js", file_content, "release.file", {})
        rf_a = ReleaseFile.objects.create(
            organization_id=self.organization.id,
            release_id=self.release.id,
            file=file_a,
            name="http://example.com/app.js",
        )

        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        self.assert_download_matches_file(f"{url}?download=release_file/{rf_a.id}", file_content)

    def test_release_file_download_as_sentry_app(self) -> None:
        file = make_file("app.js", b"File contents here", "release.file", {})
        releasefile = self.create_release_file(
            self.release.id, file=file, name="http://example.com/app.js"
        )
        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        url = f"{url}?download=release_file/{releasefile.id}"

        read_app = self.create_internal_integration(
            name="Read", organization=self.organization, scopes=("project:read",)
        )
        write_app = self.create_internal_integration(
            name="Write",
            organization=self.organization,
            scopes=("project:read", "project:write"),
        )
        read_token = self.create_internal_integration_token(
            user=self.user, internal_integration=read_app
        )
        write_token = self.create_internal_integration_token(
            user=self.user, internal_integration=write_app
        )
        read_auth = f"Bearer {read_token.token}"
        write_auth = f"Bearer {write_token.token}"

        # The default debug files role requires write access
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        response = self.client.get(url, HTTP_AUTHORIZATION=write_auth)
        assert response.status_code == 200, response.content
        assert b"File contents here" == close_streaming_response(response)

        # The member role only requires read access
        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 200, response.content
        assert b"File contents here" == close_streaming_response(response)

    def test_download_invalid_id(self) -> None:
        self.login_as(user=self.user)

        url = reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        # Try to download a file with a non-integer ID
        response = self.client.get(f"{url}?download=release_file/abcde")
        assert response.status_code == 400
