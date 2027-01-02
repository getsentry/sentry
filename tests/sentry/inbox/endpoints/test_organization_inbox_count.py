from unittest.mock import patch

from sentry.constants import ObjectStatus
from sentry.db.models import BoundedBigIntegerField
from sentry.inbox.registry import inbox_item_type_registry
from sentry.models.group import GroupStatus
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature


@with_feature("organizations:universal-inbox")
class OrganizationInboxCountTest(APITestCase):
    endpoint = "sentry-api-0-organization-inbox-count"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_counts_only_the_viewers_active_items(self) -> None:
        read_at = before_now(minutes=1)
        subject_id = str(self.group.id)
        self.create_inbox_item(subject_id=subject_id)
        self.create_inbox_item(subject_id=str(self.create_group().id), last_read_at=read_at)
        self.create_inbox_item(
            subject_id=str(self.create_group().id), last_activity_at=read_at, last_read_at=read_at
        )
        self.create_inbox_item(
            subject_id=str(self.create_group().id), status=ObjectStatus.PENDING_DELETION
        )
        self.create_inbox_item(subject_id=str(self.create_group().id), is_archived=True)
        self.create_inbox_item(subject_type="other", subject_id=subject_id)
        self.create_inbox_item(subject_id=subject_id, user=self.create_user())
        self.create_inbox_item(subject_id=subject_id, organization=self.create_organization())

        response = self.get_success_response(self.organization.slug)

        assert response.data == {"count": 3}

        response = self.get_success_response(self.organization.slug, is_read="false")
        assert response.data == {"count": 2}

        response = self.get_success_response(self.organization.slug, is_read="true")
        assert response.data == {"count": 1}

        response = self.get_success_response(self.organization.slug, is_archived="true")
        assert response.data == {"count": 1}
        response = self.get_success_response(
            self.organization.slug, is_archived="true", is_read="true"
        )
        assert response.data == {"count": 0}

    def test_omits_issues_being_deleted_or_merged(self) -> None:
        for status in (
            GroupStatus.PENDING_DELETION,
            GroupStatus.DELETION_IN_PROGRESS,
            GroupStatus.PENDING_MERGE,
        ):
            group = self.create_group(status=status)
            self.create_inbox_item(subject_id=str(group.id))

        response = self.get_success_response(self.organization.slug)
        assert response.data == {"count": 0}

    @patch.dict(inbox_item_type_registry.registrations, clear=True)
    def test_no_registered_types(self) -> None:
        self.create_inbox_item(subject_id=str(self.group.id))
        response = self.get_success_response(self.organization.slug)
        assert response.data == {"count": 0}

    def test_subject_event_and_id_filters(self) -> None:
        group = self.create_group(id=BoundedBigIntegerField.MAX_VALUE)
        first = self.create_inbox_item(subject_id=str(group.id))
        second = self.create_inbox_item(subject_id=str(self.create_group().id))
        self.create_inbox_item(subject_type="other", subject_id=first.subject_id)
        self.create_inbox_item_event(
            inbox_item=first, type="issue.user_pr_ready_for_review", data={"summary": "PR ready"}
        )
        self.create_inbox_item_event(
            inbox_item=first,
            type="issue.team_pr_ready_for_review",
            data={"summary": "Another PR ready"},
        )

        response = self.get_success_response(self.organization.slug, subject_type="issue")
        assert response.data == {"count": 2}

        response = self.get_success_response(
            self.organization.slug, subject_type="issue", subject_id=first.subject_id
        )
        assert response.data == {"count": 1}

        response = self.get_success_response(
            self.organization.slug,
            event_type=["issue.user_pr_ready_for_review", "issue.team_pr_ready_for_review"],
        )
        assert response.data == {"count": 1}

        response = self.get_success_response(
            self.organization.slug, id=[str(first.id), str(second.id)]
        )
        assert response.data == {"count": 2}

    def test_recipient_filter(self) -> None:
        team = self.create_inbox_item(subject_id=str(self.group.id))
        self.create_inbox_item_event(inbox_item=team, type="issue.team_assigned")
        self.create_inbox_item_event(inbox_item=team, type="issue.team_mentioned")
        user = self.create_inbox_item(subject_id=str(self.create_group().id))
        self.create_inbox_item_event(inbox_item=user, type="issue.user_pr_ready_for_review")

        response = self.get_success_response(self.organization.slug, recipient="team")
        assert response.data == {"count": 1}
        response = self.get_success_response(self.organization.slug, recipient="user")
        assert response.data == {"count": 1}
        response = self.get_success_response(self.organization.slug, recipient=["team", "user"])
        assert response.data == {"count": 2}

    def test_invalid_filters(self) -> None:
        for params in (
            {"subject_type": "unknown"},
            {"subject_id": "1"},
            {"event_type": "unknown"},
            {"recipient": "invalid"},
            {"is_read": "invalid"},
        ):
            with self.subTest(params=params):
                response = self.get_error_response(
                    self.organization.slug, status_code=400, **params
                )
                assert "detail" in response.data

    def test_feature_disabled(self) -> None:
        with self.feature({"organizations:universal-inbox": False}):
            self.get_error_response(self.organization.slug, status_code=404)
