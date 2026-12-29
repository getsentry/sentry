from unittest import mock

from django.core.cache import cache
from django.urls import reverse

from sentry.analytics.events.issue_viewed import IssueViewedEvent
from sentry.issues.constants import cache_key_for_issue_view
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.analytics import (
    assert_not_analytics_event,
    get_matching_analytics_events,
)
from sentry.testutils.skips import requires_snuba

pytestmark = [requires_snuba]


class ShortIdLookupEndpointTest(APITestCase):
    def setUp(self) -> None:
        self.group = self.create_group(project=self.project, short_id=self.project.next_short_id())
        self.url = reverse(
            "sentry-api-0-short-id-lookup",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "issue_id": self.group.qualified_short_id,
            },
        )

    def test_simple(self) -> None:
        self.login_as(user=self.user)
        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["organizationSlug"] == self.organization.slug
        assert response.data["projectSlug"] == self.project.slug
        assert response.data["groupId"] == str(self.group.id)
        assert response.data["group"]["id"] == str(self.group.id)

    def test_access_non_member_project(self) -> None:
        # disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # user has no access to the first project
        user_no_team = self.create_user(is_superuser=False)
        self.create_member(
            user=user_no_team, organization=self.organization, role="member", teams=[]
        )
        self.login_as(user_no_team)

        response = self.client.get(self.url, format="json")
        assert response.status_code == 403, response.content
        assert response.data["detail"] == "You do not have permission to perform this action."

    def test_cli_records_issue_viewed(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["event:read"])

        with mock.patch("sentry.analytics.record") as mock_record:
            response = self.client.get(
                self.url,
                headers={
                    "authorization": f"Bearer {token.token}",
                    "user-agent": "sentry-cli/2.0.0",
                },
            )

        assert response.status_code == 200, response.content
        assert get_matching_analytics_events(mock_record, IssueViewedEvent) == [
            IssueViewedEvent(
                organization_id=self.organization.id,
                project_id=self.project.id,
                group_id=self.group.id,
                client="cli",
                user_id=self.user.id,
            )
        ]
        assert cache.get(cache_key_for_issue_view(self.group.id, "mcp")) is None

    def test_other_clients_do_not_record_issue_viewed(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["event:read"])

        for user_agent in ("sentry-mcp/0.35.0 (https://mcp.sentry.dev)", "python-requests/2.32.0"):
            with mock.patch("sentry.analytics.record") as mock_record:
                response = self.client.get(
                    self.url,
                    headers={
                        "authorization": f"Bearer {token.token}",
                        "user-agent": user_agent,
                    },
                )

            assert response.status_code == 200, response.content
            assert_not_analytics_event(mock_record, IssueViewedEvent)
            assert cache.get(cache_key_for_issue_view(self.group.id, "mcp")) is None

    def test_cli_forbidden_does_not_record_issue_viewed(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["org:read"])

        with mock.patch("sentry.analytics.record") as mock_record:
            response = self.client.get(
                self.url,
                headers={
                    "authorization": f"Bearer {token.token}",
                    "user-agent": "sentry-cli/2.0.0",
                },
            )

        assert response.status_code == 403, response.content
        assert_not_analytics_event(mock_record, IssueViewedEvent)
