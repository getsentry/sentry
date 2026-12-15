from unittest.mock import patch

import pytest
import requests
from django.test import override_settings

from sentry.attachments.base import CachedAttachment
from sentry.issues.action_log import GroupActionActor
from sentry.issues.action_log.types import DeletedAttachmentAction
from sentry.models.activity import Activity
from sentry.models.eventattachment import EventAttachment
from sentry.testutils.cases import APITestCase, PermissionTestCase, TestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.skips import requires_objectstore, requires_snuba
from sentry.types.activity import ActivityType
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

pytestmark = [requires_snuba]

ATTACHMENT_CONTENT = b"File contents here" * 10_000


class CreateAttachmentMixin(TestCase):
    def create_attachment(
        self, content: bytes | None = None, group_id: int | None = None
    ) -> EventAttachment:
        self.project = self.create_project()
        self.release = self.create_release(self.project, self.user)
        min_ago = before_now(minutes=1).isoformat()
        self.event = self.store_event(
            data={
                "fingerprint": ["group1"],
                "timestamp": min_ago,
                "tags": {"sentry:release": self.release.version},
            },
            project_id=self.project.id,
        )

        data = content if content is not None else ATTACHMENT_CONTENT
        attachment = CachedAttachment(
            name="hello.png", content_type="image/png; foo=bar", data=data
        )
        file = EventAttachment.putfile(self.project.id, attachment)

        assert attachment.name is not None
        self.attachment = EventAttachment.objects.create(
            event_id=self.event.event_id,
            project_id=self.event.project_id,
            group_id=group_id,
            type=attachment.type,
            name=attachment.name,
            content_type=file.content_type,
            size=file.size,
            sha1=file.sha1,
            # storage:
            blob_path=file.blob_path,
        )

        return self.attachment


class EventAttachmentDetailsTest(APITestCase, CreateAttachmentMixin):
    @with_feature("organizations:event-attachments")
    def test_simple(self) -> None:
        self.login_as(user=self.user)

        self.create_attachment()
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"

        response = self.client.get(path)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.attachment.id)
        assert response.data["mimetype"] == "image/png"
        assert response.data["event_id"] == self.event.event_id

    @with_feature("organizations:event-attachments")
    def test_non_integer_attachment_id(self) -> None:
        self.login_as(user=self.user)
        self.create_attachment()
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/invalid/"

        response = self.client.get(path)

        assert response.status_code == 404

    @with_feature("organizations:event-attachments")
    def test_out_of_range_attachment_id(self) -> None:
        self.login_as(user=self.user)
        self.create_attachment()
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/999999999999999999999/"

        response = self.client.delete(path)

        assert response.status_code == 404

    @with_feature("organizations:event-attachments")
    def test_download(self) -> None:
        self.login_as(user=self.user)

        # Attachments not backed by Objectstore are streamed through Sentry.
        with override_options({"objectstore.enable_for.attachments": 0}):
            self.create_attachment()

        assert not self.attachment.uses_objectstore()
        path1 = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/?download"

        response = self.client.get(path1)

        assert response.status_code == 200, response.content
        assert response.get("Content-Disposition") == 'attachment; filename="hello.png"'
        assert response.get("Content-Length") == str(self.attachment.size)
        assert response.get("Content-Type") == "image/png"
        assert close_streaming_response(response) == ATTACHMENT_CONTENT

    @with_feature("organizations:event-attachments")
    @requires_objectstore
    @override_options({"objectstore.presigned-urls": True})
    def test_download_objectstore_redirects_internal_to_objectstore(self) -> None:
        self.login_as(user=self.user)

        with override_options({"objectstore.enable_for.attachments": 1}):
            attachment = self.create_attachment()
            assert attachment.uses_objectstore()

            path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{attachment.id}/?download"
            with patch("sentry.auth.system.is_internal_ip", return_value=True):
                response = self.client.get(path)

            assert response.status_code == 302
            location = response["Location"]
            # Internal callers are redirected straight to Objectstore, not through the cell proxy.
            assert "/organizations/" not in location
            assert "os_sig=" in location
            assert "os_auth=" not in location
            # In dev/test the host may be rewritten to the Docker-internal `objectstore`
            # hostname (so Symbolicator can reach it); rewrite it back so we can follow it.
            downloaded = requests.get(location.replace("://objectstore:", "://127.0.0.1:"))
            assert downloaded.status_code == 200, downloaded.text
            assert downloaded.content == ATTACHMENT_CONTENT

    @with_feature("organizations:event-attachments")
    @requires_objectstore
    def test_download_objectstore_redirects_external_to_cell_proxy(self) -> None:
        self.login_as(user=self.user)

        with override_options({"objectstore.enable_for.attachments": 1}):
            attachment = self.create_attachment()
            assert attachment.uses_objectstore()

            path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{attachment.id}/?download"
            with patch("sentry.auth.system.is_internal_ip", return_value=False):
                response = self.client.get(path)

            assert response.status_code == 302
            location = response["Location"]
            assert (
                f"/organizations/{self.organization.id}/objectstore/v1/objects/attachments/"
                in location
            )
            assert "os_auth=" in location

    @with_feature("organizations:event-attachments")
    def test_zero_sized_attachment(self) -> None:
        self.login_as(user=self.user)

        self.create_attachment(b"")

        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"

        response = self.client.get(path)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.attachment.id)
        assert response.data["event_id"] == self.event.event_id
        assert response.data["size"] == 0
        assert response.data["sha1"] is None

        path = f"{path}?download"

        response = self.client.get(path)

        assert response.status_code == 200, response.content
        assert response.get("Content-Disposition") == 'attachment; filename="hello.png"'
        assert response.get("Content-Length") == "0"
        assert response.get("Content-Type") == "image/png"
        assert close_streaming_response(response) == b""

    @with_feature("organizations:event-attachments")
    def test_delete(self) -> None:
        self.login_as(user=self.user)

        self.create_attachment()
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"

        response = self.client.delete(path)

        assert response.status_code == 204, response.content
        assert EventAttachment.objects.count() == 0

    @with_feature("organizations:event-attachments")
    def test_delete_activity_no_group(self) -> None:
        self.login_as(user=self.user)

        self.create_attachment(group_id=None)
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"
        response = self.client.delete(path)
        assert response.status_code == 204

        # an activity with no group cannot be associated with an issue or displayed in an issue details page
        with pytest.raises(Activity.DoesNotExist):
            Activity.objects.get(type=ActivityType.DELETED_ATTACHMENT.value)

    @with_feature("organizations:event-attachments")
    def test_delete_activity_with_group(self) -> None:
        self.login_as(user=self.user)

        group_id = self.create_group().id
        self.create_attachment(group_id=group_id)
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"
        response = self.client.delete(path)
        assert response.status_code == 204

        delete_activity = Activity.objects.get(type=ActivityType.DELETED_ATTACHMENT.value)
        assert delete_activity.project == self.project
        assert delete_activity.group_id == group_id
        assert delete_activity.group is not None
        assert delete_activity.group.id == group_id

    @with_feature("organizations:event-attachments")
    def test_delete_activity_attributes_to_request_user(self) -> None:
        self.login_as(user=self.user)

        group_id = self.create_group().id
        self.create_attachment(group_id=group_id)
        path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/"
        with capture_action_log() as log:
            response = self.client.delete(path)
        assert response.status_code == 204

        log.assert_logged(
            DeletedAttachmentAction, group_id=group_id, actor=GroupActionActor.user(self.user.id)
        )


class EventAttachmentDetailsPermissionTest(PermissionTestCase, CreateAttachmentMixin):
    def setUp(self) -> None:
        super().setUp()
        # `PermissionTestCase` treats any 3xx as "access denied", so keep the attachment on
        # the streaming path rather than the Objectstore redirect.
        with override_options({"objectstore.enable_for.attachments": 0}):
            self.create_attachment()
        self.path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{self.event.event_id}/attachments/{self.attachment.id}/?download"

    @with_feature("organizations:event-attachments")
    def test_member_can_access_by_default(self) -> None:
        close_streaming_response(self.assert_member_can_access(self.path))
        close_streaming_response(self.assert_can_access(self.owner, self.path))

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:event-attachments")
    def test_service_account_cannot_access_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["event:read"], all_projects=True
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )
        response = self.client.get(self.path, HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_member_cannot_access_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        self.assert_member_cannot_access(self.path)
        close_streaming_response(self.assert_can_access(self.owner, self.path))

    def create_member_token(self, scope_list: list[str]) -> str:
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, teams=[self.team])
        return self.create_user_auth_token(user=user, scope_list=scope_list).token

    def create_member_attachment_read_token(self) -> str:
        return self.create_member_token(["attachment:read"])

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_project_read_token_can_access_through_translation(self) -> None:
        token = self.create_member_token(["project:read"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_project_admin_token_cannot_delete(self) -> None:
        # DELETE is private, so it only accepts attachment:write, which project:admin
        # doesn't translate to.
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, role="manager")
        token = self.create_user_auth_token(user=user, scope_list=["project:admin"]).token
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_project_read_token_cannot_access_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        token = self.create_member_token(["project:read"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_project_read_token_can_access_without_translation(self) -> None:
        token = self.create_member_token(["project:read"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_project_read_token_cannot_access_for_owner_role_without_translation(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        token = self.create_member_token(["project:read"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_project_write_token_can_access(self) -> None:
        token = self.create_member_token(["project:write"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature(["organizations:event-attachments", "organizations:granular-permission-scopes"])
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_project_write_token_can_access_once_deprecated_scopes_are_rejected(
        self,
    ) -> None:
        token = self.create_member_token(["project:write"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        # project:write implies project:read, which translates to attachment:read.
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature(["organizations:event-attachments", "organizations:granular-permission-scopes"])
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_project_read_token_can_access_once_deprecated_scopes_are_rejected(self) -> None:
        token = self.create_member_token(["project:read"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    def create_internal_integration_auth(self, scopes: tuple[str, ...]) -> str:
        app = self.create_internal_integration(
            name="Attachments", organization=self.organization, scopes=scopes
        )
        token = self.create_internal_integration_token(user=self.user, internal_integration=app)
        return f"Bearer {token.token}"

    def assert_internal_integration_cannot_read_or_delete(self) -> None:
        read_auth = self.create_internal_integration_auth(("project:read",))
        response = self.client.get(self.path, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 403, response.content
        admin_auth = self.create_internal_integration_auth(("project:admin",))
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=admin_auth)
        assert response.status_code == 403, response.content

    @with_feature(["organizations:event-attachments", "organizations:granular-permission-scopes"])
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_internal_integration_project_scopes_cannot_access_through_translation(
        self,
    ) -> None:
        self.assert_internal_integration_cannot_read_or_delete()

    @with_feature(["organizations:event-attachments", "organizations:granular-permission-scopes"])
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_internal_integration_with_attachment_scopes_can_access(self) -> None:
        read_auth = self.create_internal_integration_auth(("project:read", "attachment:read"))
        response = self.client.get(self.path, HTTP_AUTHORIZATION=read_auth)
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature(["organizations:event-attachments", "organizations:granular-permission-scopes"])
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_internal_integration_cannot_delete(self) -> None:
        # Only members and service accounts can delete attachments.
        write_auth = self.create_internal_integration_auth(("project:admin", "attachment:write"))
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=write_auth)
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    @override_options({"auth.deprecated-scope-translation.enabled": False})
    def test_internal_integration_project_scopes_cannot_access_without_translation(
        self,
    ) -> None:
        self.assert_internal_integration_cannot_read_or_delete()

    @with_feature("organizations:event-attachments")
    def test_api_key_cannot_delete(self) -> None:
        api_key = self.create_api_key(
            organization=self.organization, scope_list=["attachment:write"]
        )
        response = self.client.delete(
            self.path, HTTP_AUTHORIZATION=self.create_basic_auth_header(api_key.key)
        )
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_attachment_read_token_can_access(self) -> None:
        token = self.create_member_attachment_read_token()
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature("organizations:event-attachments")
    def test_attachment_read_token_cannot_access_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        token = self.create_member_attachment_read_token()
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_read_only_bundle_token_can_access(self) -> None:
        token = self.create_member_token(["bundle:read_only"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        close_streaming_response(response)

    @with_feature("organizations:event-attachments")
    def test_read_only_bundle_token_cannot_access_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        token = self.create_member_token(["bundle:read_only"])
        response = self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_team_admin_can_delete(self) -> None:
        # The team admin role grants attachment:write on the team's projects.
        user = self.create_user()
        member = self.create_member(user=user, organization=self.organization, role="member")
        self.create_team_membership(team=self.team, member=member, role="admin")
        self.login_as(user)
        response = self.client.delete(self.path)
        assert response.status_code == 204, response.content

    @with_feature("organizations:event-attachments")
    def test_member_cannot_delete(self) -> None:
        self.assert_member_cannot_access(self.path, method="DELETE")

    @with_feature("organizations:event-attachments")
    def test_manager_cannot_delete_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        self.assert_role_cannot_access(self.path, "manager", method="DELETE")

    @with_feature("organizations:event-attachments")
    def test_owner_can_delete_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        self.assert_owner_can_access(self.path, method="DELETE")

    @with_feature("organizations:event-attachments")
    def test_team_admin_cannot_delete_for_admin_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "admin")
        user = self.create_user()
        member = self.create_member(user=user, organization=self.organization, role="member")
        self.create_team_membership(team=self.team, member=member, role="admin")
        self.login_as(user)
        response = self.client.delete(self.path)
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_attachment_write_token_cannot_delete_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, role="manager")
        token = self.create_user_auth_token(user=user, scope_list=["attachment:write"]).token
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_attachment_write_token_can_delete(self) -> None:
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, role="manager")
        token = self.create_user_auth_token(user=user, scope_list=["attachment:write"]).token
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 204, response.content

    def attachment_write_service_account_viewer_context(self) -> str:
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["attachment:write"], all_projects=True
        )
        return encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:event-attachments")
    def test_service_account_with_attachment_write_can_delete(self) -> None:
        viewer_context = self.attachment_write_service_account_viewer_context()
        response = self.client.delete(self.path, HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 204, response.content

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:event-attachments")
    def test_service_account_with_attachment_write_cannot_delete_for_owner_role(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        viewer_context = self.attachment_write_service_account_viewer_context()
        response = self.client.delete(self.path, HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_attachment_read_token_cannot_delete(self) -> None:
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, role="manager")
        token = self.create_user_auth_token(user=user, scope_list=["attachment:read"]).token
        response = self.client.delete(self.path, HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 403, response.content

    @with_feature("organizations:event-attachments")
    def test_random_user_cannot_access(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        user = self.create_user()

        self.assert_cannot_access(user, self.path)

    @with_feature("organizations:event-attachments")
    def test_superuser_can_access(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        superuser = self.create_user(is_superuser=True)

        close_streaming_response(self.assert_can_access(superuser, self.path))

        with self.settings(SENTRY_SELF_HOSTED=False):
            close_streaming_response(self.assert_can_access(superuser, self.path))
            self.assert_can_access(superuser, self.path, method="DELETE")

    @with_feature("organizations:event-attachments")
    @override_options({"superuser.read-write.ga-rollout": True})
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_superuser_read_access(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        superuser = self.create_user(is_superuser=True)

        close_streaming_response(self.assert_can_access(superuser, self.path))

        self.assert_cannot_access(superuser, self.path, method="DELETE")

    @with_feature("organizations:event-attachments")
    @override_options({"superuser.read-write.ga-rollout": True})
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_superuser_write_can_access(self) -> None:
        self.organization.update_option("sentry:attachments_role", "owner")
        superuser = self.create_user(is_superuser=True)

        self.add_user_permission(superuser, "superuser.write")

        close_streaming_response(self.assert_can_access(superuser, self.path))

        self.assert_can_access(superuser, self.path, method="DELETE")
