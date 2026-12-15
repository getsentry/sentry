from typing import Any

from sentry.models.eventattachment import EventAttachment
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.skips import requires_snuba

pytestmark = [requires_snuba]


class EventAttachmentsTest(APITestCase):
    def test_simple(self) -> None:
        self.login_as(user=self.user)

        min_ago = before_now(minutes=1).isoformat()
        event1 = self.store_event(
            data={"fingerprint": ["group1"], "timestamp": min_ago}, project_id=self.project.id
        )
        event2 = self.store_event(
            data={"fingerprint": ["group1"], "timestamp": min_ago}, project_id=self.project.id
        )

        attachment1 = EventAttachment.objects.create(
            project_id=event1.project_id,
            event_id=event1.event_id,
            type="event.attachment",
            name="hello.png",
            content_type="image/png",
            size=18,
            sha1="d3f299af02d6abbe92dd8368bab781824a9702ed",
            blob_path=":File contents here",
        )

        attachment2 = EventAttachment.objects.create(
            project_id=event2.project_id,
            event_id=event2.event_id,
            type="event.attachment",
            name="hello.png",
            content_type="image/png",
            size=1234,
            sha1="1234",
        )

        path = f"/api/0/projects/{event1.project.organization.slug}/{event1.project.slug}/events/{event1.event_id}/attachments/"

        with self.feature("organizations:event-attachments"):
            response = self.client.get(path)

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(attachment1.id)
        assert response.data[0]["event_id"] == attachment1.event_id
        assert response.data[0]["type"] == "event.attachment"
        assert response.data[0]["name"] == "hello.png"
        assert response.data[0]["mimetype"] == "image/png"
        assert response.data[0]["size"] == 18
        assert response.data[0]["sha1"] is None
        assert response.data[0]["headers"] == {"Content-Type": "image/png"}

        path = f"/api/0/projects/{event2.project.organization.slug}/{event2.project.slug}/events/{event2.event_id}/attachments/"

        with self.feature("organizations:event-attachments"):
            response = self.client.get(path)

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(attachment2.id)
        assert response.data[0]["event_id"] == attachment2.event_id
        assert response.data[0]["type"] == "event.attachment"
        assert response.data[0]["name"] == "hello.png"
        assert response.data[0]["mimetype"] == "image/png"
        assert response.data[0]["size"] == 1234
        assert response.data[0]["sha1"] is None
        assert response.data[0]["headers"] == {"Content-Type": "image/png"}

    def test_is_screenshot(self) -> None:
        self.login_as(user=self.user)

        min_ago = before_now(minutes=1).isoformat()
        event1 = self.store_event(
            data={"fingerprint": ["group1"], "timestamp": min_ago}, project_id=self.project.id
        )

        EventAttachment.objects.create(
            event_id=event1.event_id,
            project_id=event1.project_id,
            name="screenshot.png",
            content_type="image/png",
        )
        EventAttachment.objects.create(
            event_id=event1.event_id,
            project_id=event1.project_id,
            name="crash_screenshot.png",
        )
        EventAttachment.objects.create(
            event_id=event1.event_id,
            project_id=event1.project_id,
            name="foo.png",
        )

        path = f"/api/0/projects/{event1.project.organization.slug}/{event1.project.slug}/events/{event1.event_id}/attachments/"

        with self.feature("organizations:event-attachments"):
            response = self.client.get(f"{path}?query=is:screenshot")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        for attachment in response.data:
            assert attachment["event_id"] == event1.event_id
            # foo.png will not be included
            assert attachment["name"] in ["screenshot.png", "crash_screenshot.png"]


class EventAttachmentsScopeTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        event = self.store_event(
            data={"timestamp": before_now(minutes=1).isoformat()}, project_id=self.project.id
        )
        self.attachment = EventAttachment.objects.create(
            project_id=event.project_id,
            event_id=event.event_id,
            type="event.attachment",
            name="hello.png",
            content_type="image/png",
            size=18,
        )
        self.path = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/events/{event.event_id}/attachments/"

    def get_with_token(self, scope: str) -> Any:
        token = self.create_user_auth_token(user=self.user, scope_list=[scope])
        with self.feature("organizations:event-attachments"):
            return self.client.get(self.path, HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_attachment_read_token(self) -> None:
        response = self.get_with_token("attachment:read")
        assert response.status_code == 200, response.content
        assert [attachment["id"] for attachment in response.data] == [str(self.attachment.id)]

    def test_org_read_token(self) -> None:
        response = self.get_with_token("org:read")
        assert response.status_code == 200, response.content
        assert [attachment["id"] for attachment in response.data] == [str(self.attachment.id)]

    def test_token_without_read_scope(self) -> None:
        assert self.get_with_token("event:read").status_code == 403
