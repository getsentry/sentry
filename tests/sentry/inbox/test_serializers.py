from typing import assert_type
from unittest.mock import patch
from uuid import uuid4

import meteorjson as orjson
import pytest
from openapi_schema_validator import OAS30Validator

from sentry.api.serializers import serialize
from sentry.apidocs.spectacular_ports import resolve_type_hint
from sentry.inbox.event_data import (
    InboxEventData,
    IssueAssignedDataResponse,
    IssueMentionedDataResponse,
    IssuePRReadyForReviewDataResponse,
    NotebookCompletedDataResponse,
    NotebookMentionedDataResponse,
)
from sentry.inbox.issue import (
    ISSUE_USER_PR_READY_FOR_REVIEW,
    IssueAssignedData,
    IssueMentionedData,
    IssuePRReadyForReviewData,
)
from sentry.inbox.notebook import (
    NOTEBOOK,
    NotebookCompletedData,
    NotebookMentionedData,
    NotebookParticipantAddedData,
    NotebookSubject,
)
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.response_types import InboxItemEventResponse
from sentry.inbox.serializers import InboxItemEventSerializer, InboxItemSerializer
from sentry.inbox.types import SYSTEM_ACTOR, InboxActor
from sentry.models.activity import ActivityIntegration
from sentry.models.group import Group, GroupStatus
from sentry.models.organization import Organization
from sentry.notebooks.models import NotebookStatus
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxItemEvent
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.users.models.user import User
from sentry.users.services.user.service import user_service
from sentry.utils.registry import NoRegistrationExistsError


@pytest.mark.parametrize(
    "latest_type,latest_data,expected_fragment",
    [
        ("issue.user_mentioned", {"comment_id": 456}, "#activity-456"),
        ("issue.team_mentioned", {"comment_id": 456, "summary": "Old wording"}, "#activity-456"),
        ("issue.user_assigned", {"activity_id": 789, "assignment_source": None}, "#activity-789"),
        ("issue.team_assigned", {"activity_id": 789, "assignment_source": None}, "#activity-789"),
        (
            "issue.user_pr_ready_for_review",
            {
                "activity_id": 789,
                "pr_urls": ["https://github.com/example/repo/pull/1"],
                "seer_run_id": 123,
            },
            "#activity-789",
        ),
    ],
)
@django_db_all
def test_latest_event_url(
    default_group: Group,
    default_user: User,
    latest_type: str,
    latest_data: dict[str, object],
    expected_fragment: str,
) -> None:
    item = Factories.create_inbox_item(
        organization=default_group.organization,
        user=default_user,
        subject_id=str(default_group.id),
    )
    latest = Factories.create_inbox_item_event(inbox_item=item, type=latest_type, data=latest_data)
    previous = Factories.create_inbox_item_event(
        inbox_item=item,
        type="issue.user_assigned",
        data={"activity_id": 123, "assignment_source": None},
    )
    previous.update(date_added=before_now(minutes=5))

    result = serialize(item, default_user, InboxItemSerializer())

    assert result is not None
    assert result["latestEvent"]["id"] == str(latest.id)
    organization = default_group.organization
    expected_url = organization.absolute_url(
        f"/organizations/{organization.slug}/inbox/issue/{default_group.id}/"
    )
    assert result["url"] == f"{expected_url}{expected_fragment}"


class InboxItemSerializerTest(TestCase):
    def test_notebook_subjects(self) -> None:
        first = self.create_notebook(organization=self.organization, title="First notebook")
        archived = self.create_notebook(
            organization=self.organization,
            title="Archived notebook",
            status=NotebookStatus.ARCHIVED,
        )
        other_org = self.create_notebook(
            organization=self.create_organization(), title="Another organization's notebook"
        )
        deleted = self.create_notebook(organization=self.organization, title="Deleted notebook")
        deleted_id = str(deleted.id)
        deleted.delete()

        assert inbox_item_type_registry.get("notebook") is NOTEBOOK
        assert NOTEBOOK.get_subject_id(first) == str(first.id)
        assert NOTEBOOK.get_organization_id(first) == self.organization.id
        with self.assertNumQueries(1):
            subjects = NOTEBOOK.get_subjects(
                organization=self.organization,
                subject_ids=[
                    str(first.id),
                    str(archived.id),
                    str(other_org.id),
                    deleted_id,
                    "invalid",
                ],
            )
        assert subjects == {
            str(first.id): NotebookSubject(id=first.id, title="First notebook"),
            str(archived.id): NotebookSubject(id=archived.id, title="Archived notebook"),
        }

        items = [
            self.create_inbox_item(subject_type="notebook", subject_id=subject_id)
            for subject_id in [str(first.id), str(archived.id), str(other_org.id), deleted_id]
        ]
        for item in items:
            self.create_inbox_item_event(
                inbox_item=item,
                type="notebook.participant_added",
                data={"investigation_run_uuid": str(uuid4())},
            )

        with self.assertNumQueries(3):
            results = serialize(items, self.user, InboxItemSerializer())

        assert [result["subject"] for result in results if result is not None] == [
            {"id": str(first.id), "type": "notebook", "title": "First notebook", "metadata": {}},
            {
                "id": str(archived.id),
                "type": "notebook",
                "title": "Archived notebook",
                "metadata": {},
            },
        ]
        assert results[2:] == [None, None]

    def test_notebook_url_without_inbox_item(self) -> None:
        notebook = self.create_notebook(organization=self.organization, title="Notebook")
        expected = self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/notebook/{notebook.id}/"
        )

        with self.assertNumQueries(0):
            assert (
                NOTEBOOK.get_url(organization=self.organization, subject_id=str(notebook.id))
                == expected
            )

    def test_bulk_summaries_and_unread_counts(self) -> None:
        first = self.create_group(project=self.project, data={"title": "First issue"})
        other_project = self.create_project()
        second = self.create_group(
            project=other_project, data={"title": "Second issue"}, status=GroupStatus.RESOLVED
        )
        older = before_now(minutes=5)
        item = self.create_inbox_item(subject_id=str(first.id), last_read_at=older)
        other = self.create_inbox_item(subject_id=str(second.id))
        previous = self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )
        previous.update(date_added=older)
        latest = self.create_inbox_item_event(
            inbox_item=item,
            type="issue.user_mentioned",
            data={"comment_id": 123},
        )
        self.create_inbox_item_event(
            inbox_item=other, data={"assignment_source": None, "activity_id": 1}
        )

        with self.assertNumQueries(3):
            results = serialize([item, other], self.user, InboxItemSerializer())

        assert results[0] is not None
        assert results[1] is not None
        assert results[0]["subject"] == {
            "id": str(first.id),
            "type": "issue",
            "title": "First issue",
            "metadata": {
                "shortId": first.qualified_short_id,
                "status": "unresolved",
                "project": {"id": str(self.project.id), "slug": self.project.slug},
            },
        }
        assert results[0]["subtitle"] == "Mentioned you"
        assert results[0]["eventCount"] == 2
        assert results[0]["unreadEventCount"] == 1
        assert results[0]["eventTypes"] == ["issue.user_assigned", "issue.user_mentioned"]
        assert results[0]["latestEvent"]["id"] == str(latest.id)
        assert dict(results[0]["latestEvent"]["data"]) == {"commentId": "123"}
        assert results[0]["url"] == self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/issue/{first.id}/",
            fragment="activity-123",
        )
        assert results[1]["subject"] == {
            "id": str(second.id),
            "type": "issue",
            "title": "Second issue",
            "metadata": {
                "shortId": second.qualified_short_id,
                "status": "resolved",
                "project": {"id": str(other_project.id), "slug": other_project.slug},
            },
        }
        assert results[1]["url"] == self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/issue/{second.id}/",
            fragment="activity-1",
        )

    def test_unregistered_event_type(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id))
        self.create_inbox_item_event(inbox_item=item, type="removed.event", data={})

        with pytest.raises(NoRegistrationExistsError, match="removed.event"):
            serialize(item, self.user, InboxItemSerializer())

    def test_unregistered_subject_type(self) -> None:
        item = self.create_inbox_item(subject_type="removed.type", subject_id=str(self.group.id))
        self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )

        assert serialize(item, self.user, InboxItemSerializer()) is None

    def test_deleted_subject(self) -> None:
        group = self.create_group(project=self.project)
        item = self.create_inbox_item(subject_id=str(group.id))
        self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )
        group.delete()

        assert serialize(item, self.user, InboxItemSerializer()) is None


class TestNotebookEvents:
    @pytest.mark.parametrize(
        "event_type,data,has_actor,expected_data,expected_summary,expected_query",
        [
            (
                "notebook.completed",
                NotebookCompletedData(seer_run_id=123, generation=1),
                False,
                {"seerRunId": "123", "generation": 1},
                "Seer completed the investigation",
                "",
            ),
            (
                "notebook.user_mentioned",
                NotebookMentionedData(comment_id=123),
                True,
                {"commentId": "123", "blockId": None},
                "Example User mentioned you",
                "?comments=open&comment=123",
            ),
            (
                "notebook.user_mentioned",
                NotebookMentionedData(comment_id=123, block_id=456),
                False,
                {"commentId": "123", "blockId": "456"},
                "Mentioned you",
                "?comments=open&comment=123&commentsBlock=456",
            ),
            (
                "notebook.team_mentioned",
                NotebookMentionedData(comment_id=123),
                False,
                {"commentId": "123", "blockId": None},
                "Mentioned your team",
                "?comments=open&comment=123",
            ),
            (
                "notebook.team_mentioned",
                NotebookMentionedData(comment_id=123, block_id=456),
                True,
                {"commentId": "123", "blockId": "456"},
                "Example User mentioned your team",
                "?comments=open&comment=123&commentsBlock=456",
            ),
            (
                "notebook.participant_added",
                NotebookParticipantAddedData(investigation_run_uuid=str(uuid4())),
                True,
                {},
                "Example User added you to the investigation",
                "",
            ),
            (
                "notebook.participant_added",
                NotebookParticipantAddedData(investigation_run_uuid=str(uuid4())),
                False,
                {},
                "Added you to the investigation",
                "",
            ),
        ],
    )
    @with_feature(
        {"organizations:universal-inbox-recording": True, "organizations:universal-inbox": False}
    )
    @django_db_all
    def test_notebook_events(
        self,
        default_organization: Organization,
        default_user: User,
        event_type: str,
        data: InboxEventData,
        has_actor: bool,
        expected_data: dict[str, str | int | None],
        expected_summary: str,
        expected_query: str,
    ) -> None:
        notebook = Factories.create_notebook(organization=default_organization, title="Notebook")
        event_type_definition = inbox_item_event_type_registry.get(event_type)
        assert event_type_definition.item_type is NOTEBOOK
        assert event_type_definition.data_class is type(data)

        actor = (
            InboxActor.user(Factories.create_user(name="Example User").id)
            if has_actor
            else SYSTEM_ACTOR
        )
        event_type_definition.record(
            subject=notebook, data=data, recipient_user_ids=[default_user.id], actor=actor
        )

        item = InboxItem.objects.get()
        event = InboxItemEvent.objects.get(inbox_item=item)
        result = serialize(event, default_user, InboxItemEventSerializer())

        assert item.organization_id == default_organization.id
        assert item.subject_type == "notebook"
        assert item.subject_id == str(notebook.id)
        assert result["type"] == event_type
        assert result["summary"] == expected_summary
        assert dict(result["data"]) == expected_data
        expected_url = default_organization.absolute_url(
            f"/organizations/{default_organization.slug}/inbox/notebook/{notebook.id}/"
        )
        item_result = serialize(item, default_user, InboxItemSerializer())
        assert item_result is not None
        assert item_result["url"] == f"{expected_url}{expected_query}"


class InboxItemEventSerializerTest(TestCase):
    def test_missing_required_payload_fields_are_broken_data(self) -> None:
        event = self.create_inbox_item_event(
            inbox_item=self.create_inbox_item(),
            type="notebook.completed",
            data={"seer_run_id": 123},
        )

        with pytest.raises(TypeError, match="generation"):
            InboxItemEventSerializer().serialize(event, {}, self.user)

    def test_summary_comes_from_event_definition(self) -> None:
        item = self.create_inbox_item()
        for payload in ({"comment_id": 123}, {"comment_id": 123, "summary": "Old wording"}):
            event = self.create_inbox_item_event(
                inbox_item=item, type="issue.user_mentioned", data=payload
            )

            result = serialize(event, self.user, InboxItemEventSerializer())

            assert result["summary"] == "Mentioned you"
            assert dict(result["data"]) == {"commentId": "123"}

    def test_assignment_summary_names_the_acting_user(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id))
        actor = self.create_user(name="Example User")
        self.create_inbox_item_event(
            inbox_item=item, actor=actor, data={"assignment_source": None, "activity_id": 1}
        )

        result = serialize(item, self.user, InboxItemSerializer())

        assert result is not None
        assert result["subtitle"] == "Assigned to you by Example User"
        assert result["latestEvent"]["summary"] == "Assigned to you by Example User"

    def test_assignment_summary_for_former_member(self) -> None:
        actor = self.create_user()
        event = self.create_inbox_item_event(
            inbox_item=self.create_inbox_item(),
            actor=actor,
            data={"assignment_source": None, "activity_id": 1},
        )

        with patch.object(user_service, "serialize_many", return_value=[]):
            result = serialize(event, self.user, InboxItemEventSerializer())

        assert result["summary"] == "Assigned to you by A former member"

    def test_bulk_parent_loading(self) -> None:
        read_at = before_now(minutes=1)
        read_item = self.create_inbox_item(subject_id="1", last_read_at=read_at)
        unread_item = self.create_inbox_item(subject_id="2")
        read_event = self.create_inbox_item_event(
            inbox_item=read_item, data={"assignment_source": None, "activity_id": 1}
        )
        read_event.update(date_added=read_at)
        unread_event = self.create_inbox_item_event(
            inbox_item=unread_item, data={"assignment_source": None, "activity_id": 1}
        )
        events = list(
            InboxItemEvent.objects.filter(id__in=[read_event.id, unread_event.id]).order_by("id")
        )

        with self.assertNumQueries(1):
            results = serialize(events, self.user, InboxItemEventSerializer())

        assert [event["isUnread"] for event in results] == [False, True]

        with self.assertNumQueries(0):
            serialize(events, self.user, InboxItemEventSerializer())

    def test_bulk_actor_resolution(self) -> None:
        item = self.create_inbox_item(last_read_at=before_now(minutes=1))
        actor = self.create_user(name="Example User")
        first = self.create_inbox_item_event(
            inbox_item=item,
            actor=actor,
            data={"assignment_source": None, "activity_id": 1},
        )
        first.update(date_added=before_now(minutes=5))
        second = self.create_inbox_item_event(
            inbox_item=item,
            actor=actor,
            type="issue.user_pr_ready_for_review",
            data={"activity_id": 34, "pr_urls": ["https://example.com/pr/1"], "seer_run_id": 12},
        )
        system = self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )

        with patch.object(
            user_service,
            "serialize_many",
            return_value=[{"id": str(actor.id), "name": "Example User", "avatar": None}],
        ) as users:
            results = serialize([first, second, system], self.user, InboxItemEventSerializer())

        assert users.call_count == 1
        assert results[0]["actor"]["name"] == "Example User"
        assert results[0]["actor"]["id"] == str(actor.id)
        assert results[0]["isUnread"] is False
        assert results[1]["isUnread"] is True
        assert dict(results[1]["data"]) == {
            "activityId": "34",
            "prUrls": ["https://example.com/pr/1"],
            "seerRunId": "12",
        }
        assert results[2]["actor"] == {
            "type": "system",
            "id": None,
            "name": "Sentry",
            "avatar": None,
        }

    def test_missing_user_actor(self) -> None:
        item = self.create_inbox_item()
        actor = self.create_user()
        event = self.create_inbox_item_event(
            inbox_item=item,
            actor=actor,
            data={"assignment_source": None, "activity_id": 1},
        )

        with patch.object(user_service, "serialize_many", return_value=[]):
            result = serialize(event, self.user, InboxItemEventSerializer())

        assert result["actor"] == {
            "type": "user",
            "id": str(actor.id),
            "name": "A former member",
            "avatar": None,
        }


@pytest.mark.parametrize(
    "event_type,assignment_source,has_actor,expected_summary",
    [
        ("issue.user_assigned", None, False, "Assigned to you"),
        ("issue.team_assigned", None, False, "Assigned to your team"),
        ("issue.user_assigned", None, True, "Assigned to you by Example User"),
        ("issue.team_assigned", None, True, "Assigned to your team by Example User"),
        (
            "issue.user_assigned",
            "codeowners",
            False,
            "Assigned to you via Codeowners",
        ),
        (
            "issue.team_assigned",
            "codeowners",
            False,
            "Assigned to your team via Codeowners",
        ),
        (
            "issue.user_assigned",
            "projectOwnership",
            False,
            "Assigned to you via ownership rules",
        ),
        (
            "issue.user_assigned",
            "suspectCommitter",
            False,
            "Assigned to you via suspect commit",
        ),
        (
            "issue.user_assigned",
            "seerSuggested",
            False,
            "Assigned to you via Seer",
        ),
        ("issue.user_assigned", "slack", True, "Assigned to you by Example User"),
        ("issue.team_assigned", "msteams", True, "Assigned to your team by Example User"),
        ("issue.user_assigned", "discord", True, "Assigned to you by Example User"),
        ("issue.user_assigned", "slack", False, "Assigned to you"),
        ("issue.user_assigned", "removedSource", False, "Assigned to you"),
        (
            "issue.user_assigned",
            "removedSource",
            True,
            "Assigned to you by Example User",
        ),
    ],
)
@django_db_all
def test_assignment_summary(
    default_user: User,
    default_organization: Organization,
    event_type: str,
    assignment_source: str | None,
    has_actor: bool,
    expected_summary: str,
) -> None:
    item = Factories.create_inbox_item(organization=default_organization, user=default_user)
    actor = Factories.create_user(name="Example User") if has_actor else None
    event = Factories.create_inbox_item_event(
        inbox_item=item,
        type=event_type,
        actor=actor,
        data={"activity_id": 1, "assignment_source": assignment_source},
    )

    result = serialize(event, default_user, InboxItemEventSerializer())

    assert result["summary"] == expected_summary


@pytest.mark.parametrize(
    "event_type,expected_summary",
    [
        ("issue.user_mentioned", "Example User mentioned you"),
        ("issue.team_mentioned", "Example User mentioned your team"),
    ],
)
def test_issue_mention_summary(event_type: str, expected_summary: str) -> None:
    event = inbox_item_event_type_registry.get(event_type)
    assert (
        event.get_summary(data=IssueMentionedData(comment_id=123), actor_name="Example User")
        == expected_summary
    )


@pytest.mark.parametrize(
    "pr_urls,expected_summary",
    [
        ([], "Pull request ready for review"),
        (["https://example.com/review"], "Pull request ready for review"),
        (["https://github.com/example/repo/pull/123"], "example/repo#123 ready for review"),
        (
            [
                "https://github.com/example/repo/pull/123",
                "https://github.com/example/repo/pull/456",
            ],
            "2 pull requests ready for review",
        ),
    ],
)
def test_pr_ready_for_review_summary(pr_urls: list[str], expected_summary: str) -> None:
    data = IssuePRReadyForReviewData(activity_id=1, pr_urls=pr_urls, seer_run_id=2)
    assert (
        ISSUE_USER_PR_READY_FOR_REVIEW.get_summary(data=data, actor_name=None) == expected_summary
    )


@pytest.mark.parametrize(
    "event_type,data,expected_data",
    [
        (
            "issue.user_assigned",
            {"activity_id": 0, "assignment_source": None},
            {"activityId": "0", "assignmentSource": None},
        ),
        (
            "issue.team_assigned",
            {"activity_id": 123, "assignment_source": "slack"},
            {"activityId": "123", "assignmentSource": "slack"},
        ),
        (
            "issue.user_mentioned",
            {"comment_id": 123, "external_id": 789, "summary": "Old wording"},
            {"commentId": "123"},
        ),
        (
            "issue.team_mentioned",
            {"comment_id": "123"},
            {"commentId": "123"},
        ),
        (
            "issue.team_pr_ready_for_review",
            {"activity_id": 123, "seer_run_id": 456, "pr_urls": ["https://example.com/pr/1"]},
            {"activityId": "123", "seerRunId": "456", "prUrls": ["https://example.com/pr/1"]},
        ),
        (
            "notebook.completed",
            {"seer_run_id": 456, "generation": 2},
            {"seerRunId": "456", "generation": 2},
        ),
        (
            "notebook.user_mentioned",
            {"comment_id": 123},
            {"commentId": "123", "blockId": None},
        ),
        (
            "notebook.team_mentioned",
            {"comment_id": 123, "block_id": 456},
            {"commentId": "123", "blockId": "456"},
        ),
        (
            "notebook.participant_added",
            {"investigation_run_uuid": str(uuid4())},
            {},
        ),
    ],
    ids=[
        "zero-id",
        "assignment-source",
        "unknown-fields",
        "string-id",
        "pull-request",
        "completed-investigation",
        "default-block-id",
        "block-comment",
        "participant-run",
    ],
)
@django_db_all
def test_stored_payload_serialization(
    default_user: User,
    default_organization: Organization,
    event_type: str,
    data: dict[str, str | int | None],
    expected_data: dict[str, str | int | None],
) -> None:
    item = Factories.create_inbox_item(organization=default_organization, user=default_user)
    original_data = data.copy()
    event = Factories.create_inbox_item_event(
        inbox_item=item,
        type=event_type,
        data=data,
    )

    serialized = serialize(event, default_user, InboxItemEventSerializer())
    result = orjson.loads(orjson.dumps(serialized))

    assert result["data"] == expected_data
    assert event.data == original_data
    OAS30Validator(resolve_type_hint(InboxItemEventResponse)).validate(result)


def test_payload_response_types() -> None:
    assert_type(
        IssueAssignedData(assignment_source=ActivityIntegration.SLACK, activity_id=123).serialize(),
        IssueAssignedDataResponse,
    )
    assert_type(IssueMentionedData(comment_id=123).serialize(), IssueMentionedDataResponse)
    assert_type(
        IssuePRReadyForReviewData(
            activity_id=1, pr_urls=["https://example.com/pr/1"], seer_run_id=123
        ).serialize(),
        IssuePRReadyForReviewDataResponse,
    )
    assert_type(
        NotebookCompletedData(seer_run_id=123, generation=2).serialize(),
        NotebookCompletedDataResponse,
    )
    assert_type(NotebookMentionedData(comment_id=123).serialize(), NotebookMentionedDataResponse)
