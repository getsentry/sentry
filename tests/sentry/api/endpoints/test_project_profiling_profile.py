from io import BytesIO
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.http import HttpResponse
from django.urls import reverse

from sentry.models.profilechunkattachment import ProfileChunkAttachment
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options

PROFILING_FEATURES = {"organizations:profiling": True}


class ProjectProfilingProfileTest(APITestCase):
    endpoint = "sentry-api-0-project-profiling-profile"

    def setUp(self) -> None:
        self.login_as(user=self.user)

    def test_feature_flag_disabled(self) -> None:
        response = self.get_response(self.project.organization.slug, self.project.id, str(uuid4()))
        assert response.status_code == 404

    def test_telemetry_read_token(self) -> None:
        # Without the profiling feature the endpoint 404s, so a 404 means the token got past
        # the permission check.
        token = self.create_user_auth_token(user=self.user, scope_list=["telemetry:read"])
        response = self.client.get(
            reverse(self.endpoint, args=(self.organization.slug, self.project.slug, uuid4().hex)),
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        assert response.status_code == 404

    def test_token_without_telemetry_or_project_scope(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["event:read"])
        response = self.client.get(
            reverse(self.endpoint, args=(self.organization.slug, self.project.slug, uuid4().hex)),
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        assert response.status_code == 403


class ProjectProfilingChunkAttachmentTest(APITestCase):
    endpoint = "sentry-api-0-project-profiling-chunk-attachment"
    features = {
        "organizations:continuous-profiling-perfetto": True,
    }

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.profiler_id = uuid4().hex
        self.chunk_id = uuid4().hex
        self.attachment = ProfileChunkAttachment.objects.create(
            project_id=self.project.id,
            profiler_id=self.profiler_id,
            chunk_id=self.chunk_id,
            name="trace.perfetto",
            content_type="application/x-perfetto",
            stored_id=uuid4().hex,
        )

    def get_url(self, attachment_id: int | None = None) -> str:
        return reverse(
            self.endpoint,
            args=(
                self.organization.slug,
                self.project.slug,
                self.profiler_id,
                self.chunk_id,
                attachment_id if attachment_id is not None else self.attachment.id,
            ),
        )

    def test_no_feature(self) -> None:
        response = self.client.get(self.get_url())
        assert response.status_code == 404

    def test_unknown_attachment(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.get_url(attachment_id=1234567))
        assert response.status_code == 404

    def test_returns_metadata_without_download(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.get_url())
        assert response.status_code == 200
        assert response.data["id"] == str(self.attachment.id)
        assert response.data["name"] == "trace.perfetto"

    @patch("sentry.api.endpoints.project_profiling_profile.get_session")
    def test_downloads_blob(self, mock_session: MagicMock) -> None:
        blob = MagicMock()
        blob.payload = BytesIO(b"perfetto-bytes")
        blob.metadata.compression = None
        mock_session.return_value.get.return_value = blob

        with self.feature(self.features):
            response = self.client.get(self.get_url(), {"download": "1"})

        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"perfetto-bytes"
        assert response["Content-Disposition"] == 'attachment; filename="trace.perfetto"'
        mock_session.return_value.get.assert_called_once()

    @patch("sentry.api.endpoints.project_profiling_profile.get_session")
    def test_download_tolerates_expired_blob(self, mock_session: MagicMock) -> None:
        # The blob's Objectstore TTL and this row's cleanup are not perfectly
        # synchronized, so the blob may already be gone while the row lingers.
        mock_session.return_value.get.return_value = None

        with self.feature(self.features):
            response = self.client.get(self.get_url(), {"download": "1"})

        assert response.status_code == 404

    def test_cannot_access_attachment_from_other_project(self) -> None:
        other_project = self.create_project(organization=self.organization)
        other_attachment = ProfileChunkAttachment.objects.create(
            project_id=other_project.id,
            profiler_id=self.profiler_id,
            chunk_id=self.chunk_id,
            name="trace.perfetto",
            content_type="application/x-perfetto",
            stored_id=uuid4().hex,
        )

        # Requesting the other project's attachment through this project's URL must 404.
        with self.feature(self.features):
            response = self.client.get(self.get_url(attachment_id=other_attachment.id))
        assert response.status_code == 404

    def test_member_cannot_access_for_higher_attachments_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.login_as(user=member)

        with self.feature(self.features):
            response = self.client.get(self.get_url(), {"download": "1"})
        assert response.status_code == 403

    def test_attachment_read_token_can_access(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["attachment:read"])
        with self.feature(self.features):
            response = self.client.get(self.get_url(), HTTP_AUTHORIZATION=f"Bearer {token.token}")
        assert response.status_code == 200, response.content

    def test_attachment_read_token_cannot_access_for_higher_attachments_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        token = self.create_user_auth_token(user=member, scope_list=["attachment:read"])
        with self.feature(self.features):
            response = self.client.get(self.get_url(), HTTP_AUTHORIZATION=f"Bearer {token.token}")
        assert response.status_code == 403, response.content

    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_project_read_token_cannot_access(self) -> None:
        # This endpoint is private, so it only accepts attachment:read.
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])
        with self.feature(self.features):
            response = self.client.get(self.get_url(), HTTP_AUTHORIZATION=f"Bearer {token.token}")
        assert response.status_code == 403, response.content


SHADOW_FEATURE = "organizations:profiling-raw-reads-vroomrs-shadow"


class ProjectProfilingRawProfileShadowTest(APITestCase):
    endpoint = "sentry-api-0-project-profiling-raw-profile"

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.profile_id = uuid4().hex

    @patch("sentry.api.endpoints.project_profiling_profile.proxy_raw_profile_with_shadow")
    @patch("sentry.api.endpoints.project_profiling_profile.proxy_profiling_service")
    def test_shadow_disabled(self, mock_proxy: MagicMock, mock_shadow: MagicMock) -> None:
        mock_proxy.return_value = HttpResponse(b"{}", status=200)

        with self.feature(PROFILING_FEATURES):
            response = self.get_response(self.organization.slug, self.project.slug, self.profile_id)

        assert response.status_code == 200
        mock_shadow.assert_not_called()

    @patch("sentry.api.endpoints.project_profiling_profile.proxy_raw_profile_with_shadow")
    @patch("sentry.api.endpoints.project_profiling_profile.proxy_profiling_service")
    def test_shadow_enabled_returns_vroom_response(
        self, mock_proxy: MagicMock, mock_shadow: MagicMock
    ) -> None:
        mock_proxy.return_value = HttpResponse(b'{"from": "vroom"}', status=200)
        mock_shadow.side_effect = lambda proxy, *args: proxy()

        with self.feature({**PROFILING_FEATURES, SHADOW_FEATURE: True}):
            response = self.get_response(self.organization.slug, self.project.slug, self.profile_id)

        assert response.status_code == 200
        assert response.content == b'{"from": "vroom"}'
        mock_proxy.assert_called_once()
        assert mock_shadow.call_args.args[1:] == (
            self.organization.id,
            self.project.id,
            self.profile_id,
        )


class ProjectProfilingRawChunkShadowTest(APITestCase):
    endpoint = "sentry-api-0-project-profiling-raw-chunk"
    features = {"organizations:continuous-profiling": True}

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.profiler_id = uuid4().hex
        self.chunk_id = uuid4().hex

    @patch("sentry.api.endpoints.project_profiling_profile.proxy_raw_chunk_with_shadow")
    @patch("sentry.api.endpoints.project_profiling_profile.proxy_profiling_service")
    def test_shadow_disabled(self, mock_proxy: MagicMock, mock_shadow: MagicMock) -> None:
        mock_proxy.return_value = HttpResponse(b"{}", status=200)

        with self.feature(self.features):
            response = self.get_response(
                self.organization.slug, self.project.slug, self.profiler_id, self.chunk_id
            )

        assert response.status_code == 200
        mock_shadow.assert_not_called()

    @patch("sentry.api.endpoints.project_profiling_profile.proxy_raw_chunk_with_shadow")
    @patch("sentry.api.endpoints.project_profiling_profile.proxy_profiling_service")
    def test_shadow_enabled_returns_vroom_response(
        self, mock_proxy: MagicMock, mock_shadow: MagicMock
    ) -> None:
        mock_proxy.return_value = HttpResponse(b'{"from": "vroom"}', status=200)
        mock_shadow.side_effect = lambda proxy, *args: proxy()

        with self.feature({**self.features, SHADOW_FEATURE: True}):
            response = self.get_response(
                self.organization.slug, self.project.slug, self.profiler_id, self.chunk_id
            )

        assert response.status_code == 200
        assert response.content == b'{"from": "vroom"}'
        mock_proxy.assert_called_once()
        assert mock_shadow.call_args.args[1:] == (
            self.organization.id,
            self.project.id,
            self.profiler_id,
            self.chunk_id,
        )
