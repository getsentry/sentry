import os
import zipfile
from datetime import timedelta
from hashlib import sha1
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import requests
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from symbolic.debuginfo import Archive

from sentry.models.debugfile import (
    DifMeta,
    ProjectDebugFile,
    create_dif_from_file,
)
from sentry.models.files.file import File
from sentry.models.files.fileblob import FileBlob
from sentry.models.release import Release
from sentry.models.releasefile import ReleaseFile
from sentry.tasks.assemble import assemble_dif
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.objectstore import debug_files_test_both_backends
from sentry.testutils.skips import requires_objectstore
from sentry.users.models.user import User

# This is obviously a freely generated UUID and not the checksum UUID.
# This is permissible if users want to send different UUIDs
PROGUARD_UUID = "6dc7fdb0-d2fb-4c8e-9d6b-bb1aa98929b1"
PROGUARD_SOURCE = b"""\
org.slf4j.helpers.Util$ClassContextSecurityManager -> org.a.b.g$a:
65:65:void <init>() -> <init>
67:67:java.lang.Class[] getClassContext() -> getClassContext
65:65:void <init>(org.slf4j.helpers.Util$1) -> <init>
"""


class DebugFilesTestCases(APITestCase):
    def setUp(self) -> None:
        self.url = reverse(
            "sentry-api-0-dsym-files",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)

    def _upload_proguard(self, url: str, uuid: str) -> Response:
        out = BytesIO()
        f = zipfile.ZipFile(out, "w")
        f.writestr("proguard/%s.txt" % uuid, PROGUARD_SOURCE)
        f.close()

        response: Response = self.client.post(
            url,
            {
                "file": SimpleUploadedFile(
                    "symbols.zip", out.getvalue(), content_type="application/zip"
                )
            },
            format="multipart",
        )
        return response

    def _upload_wasm(self) -> Response:
        """Uploads a WASM fixture."""

        out = BytesIO()
        with open(
            os.path.join(os.path.dirname(__file__), "../../models/fixtures/index.wasm"), "rb"
        ) as wasm:
            f = zipfile.ZipFile(out, "w")
            f.writestr("index.wasm", wasm.read())
            f.close()

        response: Response = self.client.post(
            self.url,
            {
                "file": SimpleUploadedFile(
                    "symbols.zip", out.getvalue(), content_type="application/zip"
                )
            },
            format="multipart",
        )
        return response

    def _upload_wasm_legacy(self) -> None:
        """
        Uploads the same WASM fixture as `_upload_wasm`, but
        with its legacy code and debug IDs.

        This means we can't use the endpoint, but have to finagle
        this manually.
        """
        wasm_path = os.path.join(os.path.dirname(__file__), "../../models/fixtures/index.wasm")
        obj = Archive.open(wasm_path)._get_object(0)
        meta = DifMeta.from_object(obj, wasm_path, name="index.wasm")

        # Replace code and debug ID with their legacy values and clear
        # those out, simulating an old upload.
        meta.debug_id = meta.legacy_debug_id  # type: ignore[assignment]
        meta.code_id = meta.legacy_code_id
        meta.legacy_debug_id = None
        meta.legacy_code_id = None

        file = self.create_file(name="index.wasm")
        file.size = 17
        file.checksum = "foobar"
        create_dif_from_file(self.project, meta, file)

    def _assert_successful_download(
        self, response: HttpResponse, content: bytes, filename: str | None = None
    ) -> None:
        if response.status_code == 302:
            location = response["Location"]
            # In dev/test the host may be rewritten to the Docker-internal `objectstore` hostname
            # (so Symbolicator can reach it); rewrite it back so this host-side test can follow it.
            location = location.replace("://objectstore:", "://127.0.0.1:")
            download = requests.get(location)
            assert download.status_code == 200, download.text
            assert download.content == content
            if filename is not None:
                assert (
                    download.headers["Content-Disposition"] == f'attachment; filename="{filename}"'
                )
        else:
            assert response.status_code == 200, response.content
            if filename is not None:
                assert response.get("Content-Disposition") == f'attachment; filename="{filename}"'
                assert response.get("Content-Length") == str(len(content))
            assert response.get("Content-Type") == "application/octet-stream"
            assert content == close_streaming_response(response)


@debug_files_test_both_backends
class DebugFilesTest(DebugFilesTestCases):
    def test_simple_proguard_upload(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        assert len(response.data) == 1
        assert response.data[0]["headers"] == {"Content-Type": "text/x-proguard+plain"}
        assert response.data[0]["sha1"] == "e6d3c5185dac63eddfdc1a5edfffa32d46103b44"
        assert response.data[0]["uuid"] == PROGUARD_UUID
        assert response.data[0]["objectName"] == "proguard-mapping"
        assert response.data[0]["cpuName"] == "any"
        assert response.data[0]["symbolType"] == "proguard"

    def test_upload_rejects_non_file_field(self) -> None:
        response = self.client.post(self.url, {"file": "/etc/hostname"}, format="multipart")
        assert response.status_code == 400, response.content
        assert response.data == {"detail": "Missing uploaded file"}
        assert not ProjectDebugFile.objects.filter(project_id=self.project.id).exists()

    def test_dsyms_search(self) -> None:
        for i in range(25):
            last_uuid = str(uuid4())
            self._upload_proguard(self.url, last_uuid)

        # Test max 20 per page
        response = self.client.get(self.url)
        assert response.status_code == 200, response.content
        dsyms = response.data
        assert len(dsyms) == 20

        # Test should return last
        response = self.client.get(self.url + "?query=" + last_uuid)
        assert response.status_code == 200, response.content
        dsyms = response.data
        assert len(dsyms) == 1

        response = self.client.get(self.url + "?query=proguard")
        assert response.status_code == 200, response.content
        dsyms = response.data
        assert len(dsyms) == 20

    def test_dsyms_lookup_by_id_renews_files(self) -> None:
        old = timezone.now() - timedelta(days=60)
        by_debug_id = self.create_dif_file(
            debug_id="dfb8e43a-f242-3d73-a453-aeb6a777ef75", code_id="ae0459704fc7256"
        )
        by_code_id = self.create_dif_file(
            debug_id="a223507a-29b5-0f71-32d4-4901c2228311", code_id="658794f3a75293d1"
        )
        ProjectDebugFile.objects.filter(id__in=[by_debug_id.id, by_code_id.id]).update(
            date_accessed=old
        )

        for query in ("debug_id=dfb8e43a-f242-3d73-a453-aeb6a777ef75", "code_id=658794f3a75293d1"):
            response = self.client.get(f"{self.url}?{query}")
            assert response.status_code == 200, response.content
            assert len(response.data) == 1

        by_debug_id.refresh_from_db()
        by_code_id.refresh_from_db()
        assert by_debug_id.date_accessed > old
        assert by_code_id.date_accessed > old

    def test_dsyms_search_and_format_filter_do_not_renew(self) -> None:
        old = timezone.now() - timedelta(days=60)
        dif = self.create_dif_file(
            debug_id="a223507a-29b5-0f71-32d4-4901c2228311", code_id="658794f3a75293d1"
        )
        ProjectDebugFile.objects.filter(id=dif.id).update(date_accessed=old)

        for query in ("query=658794f3a75293d1", "code_id=658794f3a75293d1&file_formats=pe"):
            response = self.client.get(f"{self.url}?{query}")
            assert response.status_code == 200, response.content

        dif.refresh_from_db()
        assert dif.date_accessed == old

    def test_dsyms_debugid_codeid_full_match(self) -> None:
        self._do_test_dsyms_by_debugid_and_codeid(
            ("dfb8e43a-f242-3d73-a453-aeb6a777ef75", "ae0459704fc7256"),
            [(True, "dfb8e43a-f242-3d73-a453-aeb6a777ef75", "ae0459704fc7256")],
        )

    def test_dsyms_debugid_codeid_full_match_and_partials(self) -> None:
        self._do_test_dsyms_by_debugid_and_codeid(
            ("dfb8e43a-f242-3d73-a453-aeb6a777ef75", "ae0459704fc7256"),
            [
                (True, "dfb8e43a-f242-3d73-a453-aeb6a777ef75", "ae0459704fc7256"),
                (False, "00000000-000000000-0000-000000000000", "ae0459704fc7256"),
                (True, "dfb8e43a-f242-3d73-a453-aeb6a777ef75", "000000000000000"),
            ],
        )

    def test_dsyms_debugid_codeid_only_codeid(self) -> None:
        self._do_test_dsyms_by_debugid_and_codeid(
            ("22222222-000000000-0000-000000000000", "ae0459704fc7256"),
            [
                (True, "10000000-000000000-0000-000000000000", "ae0459704fc7256"),
                (True, "00000000-000000000-0000-000000000000", "ae0459704fc7256"),
                (False, "dfb8e43a-f242-3d73-a453-aeb6a777ef75", "000000000000000"),
            ],
        )

    def test_wasm_legacy_ids(self) -> None:
        self._upload_wasm()

        debug_ids = [
            "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3",
            "10da03eb-5d63-d750-faab-0fb8e7cc12a1",
        ]
        code_ids = [
            "da03eb5d63d750faab0fb8e7cc12a1c3",
            "10da03eb5d63d750faab0fb8e7cc12a1c3",
        ]

        # Try every combination of debug_id/code_id for the query.
        for query in (
            [f"debug_id={id}" for id in debug_ids]
            + [f"query={id}" for id in debug_ids]
            + [f"code_id={id}" for id in code_ids]
            + [f"debug_id={did}&code_id={cid}" for did in debug_ids for cid in code_ids]
            + [f"query={did}&code_id={cid}" for did in debug_ids for cid in code_ids]
        ):
            response = self.client.get(f"{self.url}?{query}")

            assert response.status_code == 200, response.content

            # The file that we find should have the correct debug ID.
            assert response.data[0]["debugId"] == "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3"

    def test_wasm_legacy_ids_old_upload(self) -> None:
        self._upload_wasm_legacy()

        debug_ids = [
            "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3",
            "10da03eb-5d63-d750-faab-0fb8e7cc12a1",
        ]
        code_ids = [
            "da03eb5d63d750faab0fb8e7cc12a1c3",
            "10da03eb5d63d750faab0fb8e7cc12a1c3",
        ]

        # Try every combination of debug_id/code_id for the query.
        for query in (
            [f"debug_id={id}" for id in debug_ids]
            + [f"query={id}" for id in debug_ids]
            + [f"code_id={id}" for id in code_ids]
            + [f"debug_id={did}&code_id={cid}" for did in debug_ids for cid in code_ids]
            + [f"query={did}&code_id={cid}" for did in debug_ids for cid in code_ids]
        ):
            response = self.client.get(f"{self.url}?{query}")

            assert response.status_code == 200, response.content

            # The file that we find should have the legacy debug ID.
            assert response.data[0]["debugId"] == "10da03eb-5d63-d750-faab-0fb8e7cc12a1"

    def test_wasm_source_map_listed_with_its_module(self) -> None:
        self._upload_wasm()

        # The source map shares the debug id of the module it was built with.
        debug_id = "da03eb5d-63d7-50fa-ab0f-b8e7cc12a1c3"
        source_map = b'{"version": 3, "sources": ["src/main.c"], "names": [], "mappings": "AAAA"}'
        blob = FileBlob.from_file_with_organization(ContentFile(source_map), self.organization)
        assemble_dif(
            project_id=self.project.id,
            name="index.wasm.map",
            checksum=sha1(source_map).hexdigest(),
            chunks=[blob.checksum],
            debug_id=debug_id,
        )

        # This is the query Symbolicator sends to find the files for a module.
        response = self.client.get(f"{self.url}?debug_id={debug_id}")
        assert response.status_code == 200, response.content
        difs_by_type = {dif["symbolType"]: dif for dif in response.data}
        assert sorted(difs_by_type) == ["wasm", "wasmsourcemap"]

        source_map_dif = difs_by_type["wasmsourcemap"]
        assert source_map_dif["debugId"] == debug_id
        assert source_map_dif["objectName"] == "index.wasm.map"

        # Symbolicator then downloads the file by id.
        response = self.client.get(f"{self.url}?id={source_map_dif['id']}")
        self._assert_successful_download(response, source_map, filename=f"{debug_id}.wasm.map")

        # Events from SDKs with the old WASM build id bug send the legacy id (INGEST-1282).
        # The map must be found by it too, not only the module.
        response = self.client.get(f"{self.url}?debug_id=10da03eb-5d63-d750-faab-0fb8e7cc12a1")
        assert response.status_code == 200, response.content
        assert sorted(dif["symbolType"] for dif in response.data) == ["wasm", "wasmsourcemap"]

    def _do_test_dsyms_by_debugid_and_codeid(
        self, query: tuple[str, ...], files: list[tuple[bool, str, str]]
    ) -> None:
        for _, debug_id, code_id in files:
            self.create_dif_file(debug_id=debug_id, code_id=code_id)

        response = self.client.get(f"{self.url}?debug_id={query[0]}&code_id={query[1]}")
        assert response.status_code == 200, response.content

        actual = sorted((dsym["debugId"], dsym["codeId"]) for dsym in response.data)
        assert actual == sorted((debug_id, code_id) for (exp, debug_id, code_id) in files if exp)

    def test_access_control(self) -> None:
        # create a debug files such as proguard:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        assert len(response.data) == 1

        response = self.client.get(self.url)
        assert response.status_code == 200, response.content

        (dsym,) = response.data
        download_id = dsym["id"]

        # `self.user` has access to these files
        response = self.client.get(f"{self.url}?id={download_id}")
        self._assert_successful_download(response, PROGUARD_SOURCE)

        # with another user on a different org
        other_user = self.create_user()
        other_org = self.create_organization(name="other-org", owner=other_user)
        other_project = self.create_project(organization=other_org)
        url = reverse(
            "sentry-api-0-dsym-files",
            kwargs={
                "organization_id_or_slug": other_org.slug,
                "project_id_or_slug": other_project.slug,
            },
        )
        self.login_as(user=other_user)

        # accessing foreign files should not work
        response = self.client.get(f"{url}?id={download_id}")
        assert response.status_code == 404

    def test_dsyms_requests(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        assert len(response.data) == 1

        response = self.client.get(self.url)
        assert response.status_code == 200, response.content

        (dsym,) = response.data
        assert dsym["cpuName"] == "any"
        assert dsym["headers"] == {"Content-Type": "text/x-proguard+plain"}
        assert dsym["objectName"] == "proguard-mapping"
        assert dsym["sha1"] == "e6d3c5185dac63eddfdc1a5edfffa32d46103b44"
        assert dsym["symbolType"] == "proguard"
        assert dsym["uuid"] == "6dc7fdb0-d2fb-4c8e-9d6b-bb1aa98929b1"
        download_id = dsym["id"]

        # Download as a user with sufficient role
        self.organization.update_option("sentry:debug_files_role", "admin")
        response = self.client.get(self.url + "?id=" + download_id)
        self._assert_successful_download(response, PROGUARD_SOURCE, filename=f"{PROGUARD_UUID}.txt")

        # Download as a superuser
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)
        response = self.client.get(self.url + "?id=" + download_id)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        # Download as a user without sufficient role
        self.organization.update_option("sentry:debug_files_role", "owner")
        member_user = self.create_user("bar@localhost")
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(user=member_user)
        response = self.client.get(self.url + "?id=" + download_id)
        assert response.status_code == 403, response.content

        # Download as a user with no permissions
        user_no_permission = self.create_user("baz@localhost", username="baz")
        self.login_as(user=user_no_permission)
        response = self.client.get(self.url + "?id=" + download_id)
        assert response.status_code == 403, response.content

        # Try to delete with no permissions
        response = self.client.delete(self.url + "?id=" + download_id)
        assert response.status_code == 403, response.content

        # Login again with permissions
        self.login_as(user=self.user)

        response = self.client.delete(self.url + "?id=888")
        assert response.status_code == 404, response.content
        assert ProjectDebugFile.objects.count() == 1

        response = self.client.delete(self.url + "?id=" + download_id)
        assert response.status_code == 204, response.content
        assert ProjectDebugFile.objects.count() == 0

    def test_delete_without_id_returns_404(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201

        response = self.client.delete(self.url)
        assert response.status_code == 404, response.content
        assert ProjectDebugFile.objects.count() == 1

    def test_dsyms_as_team_admin(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201
        assert len(response.data) == 1

        response = self.client.post(
            self.url,
            {
                "checksums": ["e6d3c5185dac63eddfdc1a5edfffa32d46103b44"],
                "platform": "android",
                "name": "MyApp",
                "appId": "com.example.myapp",
                "version": "1.0",
                "build": "1",
            },
            format="json",
        )

        response = self.client.get(self.url)
        download_id = response.data[0]["id"]

        assert response.status_code == 200

        team_admin = self.create_user()
        team_admin_without_access = self.create_user()

        self.create_member(
            user=team_admin,
            organization=self.organization,
            role="member",
        )
        self.create_member(
            user=team_admin_without_access,
            organization=self.organization,
            role="member",
        )
        self.create_team_membership(user=team_admin, team=self.team, role="admin")
        self.create_team_membership(
            user=team_admin_without_access, team=self.create_team(), role="admin"
        )

        self.login_as(team_admin_without_access)
        # Team admin without project access can't download
        response = self.client.get(self.url + "?id=" + download_id)
        assert response.status_code == 403, response.content

        # Team admin without project access can't delete
        response = self.client.delete(self.url + "?id=" + download_id)
        assert response.status_code == 404, response.content
        assert ProjectDebugFile.objects.count() == 1

        self.login_as(team_admin)
        # Team admin with project access can download
        response = self.client.get(self.url + "?id=" + download_id)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        # Team admin with project access can delete
        response = self.client.delete(self.url + "?id=" + download_id)
        assert response.status_code == 204, response.content
        assert ProjectDebugFile.objects.count() == 0

    def test_project_debug_files_role_overrides_organization(self) -> None:
        """Test that project-level debug_files_role option overrides organization-level setting"""
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201
        assert len(response.data) == 1

        response = self.client.get(self.url)
        download_id = response.data[0]["id"]

        # Create a member user with limited permissions
        member_user = self.create_user("member@localhost")
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(user=member_user)

        # Set organization debug_files_role to "owner" - member should not be able to download
        self.organization.update_option("sentry:debug_files_role", "owner")
        response = self.client.get(f"{self.url}?id={download_id}")
        assert response.status_code == 403, response.content

        # Set project debug_files_role to "member" - member should now be able to download
        self.project.update_option("sentry:debug_files_role", "member")
        response = self.client.get(f"{self.url}?id={download_id}")
        self._assert_successful_download(response, PROGUARD_SOURCE)

        # Remove project option - should fall back to organization setting (owner)
        self.project.delete_option("sentry:debug_files_role")
        response = self.client.get(f"{self.url}?id={download_id}")
        assert response.status_code == 403, response.content

        # Set organization to "member" - member should be able to download
        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(f"{self.url}?id={download_id}")
        self._assert_successful_download(response, PROGUARD_SOURCE)

    def test_dsyms_download_as_sentry_app(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        url = f"{self.url}?id={response.data[0]['id']}"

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

        # The member role lets integrations with read access download
        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)
        response = self.client.get(url, HTTP_AUTHORIZATION=write_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        # Any stricter role requires write access
        self.organization.update_option("sentry:debug_files_role", "admin")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        response = self.client.get(url, HTTP_AUTHORIZATION=write_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        self.organization.update_option("sentry:debug_files_role", "manager")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        response = self.client.get(url, HTTP_AUTHORIZATION=write_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        self.organization.update_option("sentry:debug_files_role", "owner")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        response = self.client.get(url, HTTP_AUTHORIZATION=write_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

    def test_dsyms_download_as_published_sentry_app(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        url = f"{self.url}?id={response.data[0]['id']}"

        app = self.create_sentry_app(
            name="Third Party",
            organization=self.create_organization(),
            scopes=("project:read",),
            published=True,
        )
        install = self.create_sentry_app_installation(
            organization=self.organization, slug=app.slug, user=self.user
        )
        token = self.create_internal_integration_token(user=self.user, install=install)
        auth = f"Bearer {token.token}"

        # A read-only integration from another organization can't download by default
        response = self.client.get(url, HTTP_AUTHORIZATION=auth)
        assert response.status_code == 403, response.content

        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(url, HTTP_AUTHORIZATION=auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

    def _upload_and_get_url(self) -> str:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        return f"{self.url}?id={response.data[0]['id']}"

    def _token_auth(self, user: User, scopes: list[str]) -> str:
        token = self.create_user_auth_token(user=user, scope_list=scopes)
        return f"Bearer {token.token}"

    def test_artifact_scope_tokens_as_admin(self) -> None:
        url = self._upload_and_get_url()
        admin = self.create_user()
        self.create_member(user=admin, organization=self.organization, role="admin")

        read_auth = self._token_auth(admin, ["artifact:read"])
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)
        response = self.client.delete(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content

        admin_auth = self._token_auth(admin, ["artifact:admin"])
        response = self.client.delete(url, HTTP_AUTHORIZATION=admin_auth)
        assert response.status_code == 204, response.content
        assert ProjectDebugFile.objects.count() == 0

    def test_artifact_scope_tokens_as_member(self) -> None:
        url = self._upload_and_get_url()
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        auth = self._token_auth(member, ["artifact:read", "artifact:admin"])

        # The member role doesn't hold `artifact:admin`, so the token can't delete.
        response = self.client.delete(url, HTTP_AUTHORIZATION=auth)
        assert response.status_code == 403, response.content
        assert ProjectDebugFile.objects.count() == 1

        # Downloads still follow the debug files role.
        response = self.client.get(url, HTTP_AUTHORIZATION=auth)
        assert response.status_code == 403, response.content
        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(url, HTTP_AUTHORIZATION=auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

    def test_artifact_scope_tokens_as_team_admin(self) -> None:
        url = self._upload_and_get_url()
        team_admin = self.create_user()
        self.create_member(user=team_admin, organization=self.organization, role="member")
        self.create_team_membership(user=team_admin, team=self.team, role="admin")
        auth = self._token_auth(team_admin, ["artifact:read", "artifact:admin"])

        response = self.client.get(url, HTTP_AUTHORIZATION=auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)
        response = self.client.delete(url, HTTP_AUTHORIZATION=auth)
        assert response.status_code == 204, response.content
        assert ProjectDebugFile.objects.count() == 0

    def test_dsyms_download_as_sentry_app_with_artifact_scopes(self) -> None:
        url = self._upload_and_get_url()
        read_app = self.create_internal_integration(
            name="Read", organization=self.organization, scopes=("artifact:read",)
        )
        admin_app = self.create_internal_integration(
            name="Admin",
            organization=self.organization,
            scopes=("artifact:read", "artifact:admin"),
        )
        read_token = self.create_internal_integration_token(
            user=self.user, internal_integration=read_app
        )
        admin_token = self.create_internal_integration_token(
            user=self.user, internal_integration=admin_app
        )
        read_auth = f"Bearer {read_token.token}"
        admin_auth = f"Bearer {admin_token.token}"

        self.organization.update_option("sentry:debug_files_role", "member")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)

        self.organization.update_option("sentry:debug_files_role", "admin")
        response = self.client.get(url, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        response = self.client.get(url, HTTP_AUTHORIZATION=admin_auth)
        self._assert_successful_download(response, PROGUARD_SOURCE)


@requires_objectstore
class DebugFileObjectstoreRedirectTest(DebugFilesTestCases):
    """Explicit coverage of both redirect branches for Objectstore-backed debug files."""

    def _upload_and_get_download_id(self) -> str:
        with self.feature("organizations:objectstore-debugfiles-exclusive-write"):
            response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        download_response: Response = self.client.get(self.url)
        download_id = download_response.data[0]["id"]
        if not isinstance(download_id, str):
            raise TypeError("Debug file download has no id")
        return download_id

    def test_internal_request_redirects_to_objectstore(self) -> None:
        download_id = self._upload_and_get_download_id()

        with patch("sentry.auth.system.is_internal_ip", return_value=True):
            response = self.client.get(f"{self.url}?id={download_id}")

        assert response.status_code == 302
        # Internal callers are redirected straight to Objectstore, not through the cell proxy.
        assert "/organizations/" not in response["Location"]
        self._assert_successful_download(response, PROGUARD_SOURCE)

    def test_external_request_redirects_to_cell_proxy(self) -> None:
        download_id = self._upload_and_get_download_id()

        with patch("sentry.auth.system.is_internal_ip", return_value=False):
            response = self.client.get(f"{self.url}?id={download_id}")

        assert response.status_code == 302
        location = response["Location"]
        assert (
            f"/organizations/{self.organization.id}/objectstore/v1/objects/debug_files/" in location
        )
        assert "os_auth=" in location

    def test_file_backed_dif_does_not_redirect(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        download_id = response.data[0]["id"]
        dif = ProjectDebugFile.objects.get(id=download_id)
        assert dif.file_id is not None
        assert dif.storage_path is None

        response = self.client.get(f"{self.url}?id={download_id}")

        assert response.status_code == 200
        assert close_streaming_response(response) == PROGUARD_SOURCE


@debug_files_test_both_backends
class AssociateDebugFilesTest(DebugFilesTestCases):
    def setUp(self) -> None:
        super().setUp()
        self.associate_url = reverse(
            "sentry-api-0-associate-dsym-files",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

    def test_associate_proguard_dsym(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        assert len(response.data) == 1
        assert response.data[0]["headers"] == {"Content-Type": "text/x-proguard+plain"}
        assert response.data[0]["sha1"] == "e6d3c5185dac63eddfdc1a5edfffa32d46103b44"
        assert response.data[0]["uuid"] == PROGUARD_UUID
        assert response.data[0]["objectName"] == "proguard-mapping"
        assert response.data[0]["cpuName"] == "any"
        assert response.data[0]["symbolType"] == "proguard"

        response = self.client.post(
            self.associate_url,
            {
                "checksums": ["e6d3c5185dac63eddfdc1a5edfffa32d46103b44"],
                "platform": "android",
                "name": "MyApp",
                "appId": "com.example.myapp",
                "version": "1.0",
                "build": "1",
            },
            format="json",
        )

        assert response.status_code == 200, response.content
        assert "associatedDsymFiles" in response.data
        assert response.data["associatedDsymFiles"] == []

    def test_associate_proguard_dsym_no_build(self) -> None:
        response = self._upload_proguard(self.url, PROGUARD_UUID)
        assert response.status_code == 201, response.content
        assert len(response.data) == 1
        assert response.data[0]["headers"] == {"Content-Type": "text/x-proguard+plain"}
        assert response.data[0]["sha1"] == "e6d3c5185dac63eddfdc1a5edfffa32d46103b44"
        assert response.data[0]["uuid"] == PROGUARD_UUID
        assert response.data[0]["objectName"] == "proguard-mapping"
        assert response.data[0]["cpuName"] == "any"
        assert response.data[0]["symbolType"] == "proguard"

        response = self.client.post(
            self.associate_url,
            {
                "checksums": ["e6d3c5185dac63eddfdc1a5edfffa32d46103b44"],
                "platform": "android",
                "name": "MyApp",
                "appId": "com.example.myapp",
                "version": "1.0",
            },
            format="json",
        )

        assert response.status_code == 200, response.content
        assert "associatedDsymFiles" in response.data
        assert response.data["associatedDsymFiles"] == []


class SourceMapsEndpointTest(APITestCase):
    def setUp(self) -> None:
        self.url = reverse(
            "sentry-api-0-source-maps",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)

    def test_source_maps(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="1")
        release2 = Release.objects.create(organization_id=self.project.organization_id, version="2")
        release3 = Release.objects.create(organization_id=self.project.organization_id, version="3")
        release.add_project(self.project)
        release2.add_project(self.project)
        release3.add_project(self.project)

        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application.js", type="release.file"),
            name="http://example.com/application.js",
        )
        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application2.js", type="release.file"),
            name="http://example.com/application2.js",
        )
        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release2.id,
            file=File.objects.create(name="application3.js", type="release.file"),
            name="http://example.com/application2.js",
            artifact_count=0,
        )

        response = self.client.get(self.url)

        assert response.status_code == 200, response.content
        assert len(response.data) == 3
        # No ReleaseFile.
        assert response.data[0]["name"] == str(release3.version)
        assert response.data[0]["fileCount"] == -1
        # ReleaseFile with zero artifacts.
        assert response.data[1]["name"] == str(release2.version)
        assert response.data[1]["fileCount"] == 0
        # ReleaseFile with multiple artifacts.
        assert response.data[2]["name"] == str(release.version)
        assert response.data[2]["fileCount"] == 2

    def test_source_maps_sorting(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="1")
        release2 = Release.objects.create(organization_id=self.project.organization_id, version="2")
        release.add_project(self.project)
        release2.add_project(self.project)

        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application.js", type="release.file"),
            name="http://example.com/application.js",
        )
        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application2.js", type="release.file"),
            name="http://example.com/application2.js",
        )

        release_ids = [release.id, release2.id]

        response = self.client.get(self.url + "?sortBy=date_added")
        assert response.status_code == 200, response.content
        assert list(map(lambda value: value["id"], response.data)) == release_ids

        response = self.client.get(self.url + "?sortBy=-date_added")
        assert response.status_code == 200, response.content
        assert list(map(lambda value: value["id"], response.data)) == release_ids[::-1]

        response = self.client.get(self.url + "?sortBy=invalid")
        assert response.status_code == 400
        assert response.data["error"] == "You can either sort via 'date_added' or '-date_added'"

    def test_source_maps_delete_archive(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="1")
        release.add_project(self.project)

        ReleaseFile.objects.create(
            organization_id=self.project.organization_id,
            release_id=release.id,
            file=File.objects.create(name="application.js", type="release.file"),
            name="http://example.com/application.js",
        )

        response = self.client.delete(self.url + "?name=1")
        assert response.status_code == 204
        assert not ReleaseFile.objects.filter(release_id=release.id).exists()

    def test_source_maps_release_archive(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="1")
        release.add_project(self.project)

        self.create_release_archive(release=release.version)

        response = self.client.get(self.url)

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["name"] == str(release.version)
        assert response.data[0]["fileCount"] == 2
