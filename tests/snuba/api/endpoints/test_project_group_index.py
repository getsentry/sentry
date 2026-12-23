from __future__ import annotations

import datetime
import time
from collections.abc import Sequence
from datetime import timedelta
from functools import cached_property
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import quote
from uuid import uuid4

from django.conf import settings
from django.utils import timezone

from sentry.incidents.grouptype import MetricIssue
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.issues.grouptype import PerformanceSlowDBQueryGroupType
from sentry.models.activity import Activity
from sentry.models.apitoken import ApiToken
from sentry.models.group import Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupbookmark import GroupBookmark
from sentry.models.grouphash import GroupHash
from sentry.models.grouplink import GroupLink
from sentry.models.groupresolution import GroupResolution
from sentry.models.groupseen import GroupSeen
from sentry.models.groupshare import GroupShare
from sentry.models.groupsnooze import GroupSnooze
from sentry.models.groupsubscription import GroupSubscription
from sentry.models.grouptombstone import GroupTombstone
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.monitors.grouptype import MonitorIncidentType
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers import parse_link_header
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import assume_test_silo_mode
from sentry.types.activity import ActivityType
from sentry.types.group import PriorityLevel
from sentry.uptime.grouptype import UptimeDomainCheckFailure
from sentry.users.models.user_option import UserOption
from sentry.utils import json


class GroupListTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.min_ago = before_now(minutes=1)

    def _parse_links(self, header: str) -> dict[str | None, dict[str, str | None]]:
        # links come in {url: {...attrs}}, but we need {rel: {...attrs}}
        links = {}
        for url, attrs in parse_link_header(header).items():
            links[attrs["rel"]] = attrs
            attrs["href"] = url
        return links

    @cached_property
    def path(self) -> str:
        return f"/api/0/projects/{self.project.organization.slug}/{self.project.slug}/issues/"

    def test_sort_by_date_with_tag(self) -> None:
        # XXX(dcramer): this tests a case where an ambiguous column name existed
        group1 = self.create_group(last_seen=before_now(seconds=1))
        self.login_as(user=self.user)

        response = self.client.get(f"{self.path}?sort_by=date&query=is:unresolved", format="json")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(group1.id)

    def test_invalid_query(self) -> None:
        self.create_group(last_seen=before_now(seconds=1))
        self.login_as(user=self.user)

        response = self.client.get(f"{self.path}?sort_by=date&query=timesSeen:>1t", format="json")
        assert response.status_code == 400
        assert "Error parsing search query" in response.data["detail"]

    def test_invalid_sort_query_parameter(self) -> None:
        self.create_group(last_seen=before_now(seconds=1))
        self.login_as(user=self.user)

        response = self.client.get(f"{self.path}?sort=inbox", format="json")
        assert response.status_code == 400
        assert "Sort key 'inbox' not supported" in response.data["detail"]

        response = self.client.get(f"{self.path}?sort=-lastSeen", format="json")
        assert response.status_code == 400
        assert "Sort key '-lastSeen' not supported" in response.data["detail"]

        response = self.client.get(f"{self.path}?sort=invalidSort", format="json")
        assert response.status_code == 400
        assert "Sort key 'invalidSort' not supported" in response.data["detail"]

    def test_simple_pagination(self) -> None:
        event1 = self.store_event(
            data={
                "fingerprint": ["put-me-in-group-1"],
                "timestamp": (self.min_ago - timedelta(seconds=2)).isoformat(),
            },
            project_id=self.project.id,
        )
        assert event1.group is not None
        event2 = self.store_event(
            data={
                "fingerprint": ["put-me-in-group-2"],
                "timestamp": (self.min_ago - timedelta(seconds=1)).isoformat(),
            },
            project_id=self.project.id,
        )
        assert event2.group is not None
        self.login_as(user=self.user)
        response = self.client.get(f"{self.path}?sort_by=date&limit=1", format="json")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(event2.group.id)

        links = self._parse_links(response["Link"])

        assert links["previous"]["results"] == "false"
        assert links["next"]["results"] == "true"

        next_href = links["next"]["href"]
        assert next_href is not None
        response = self.client.get(next_href, format="json")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(event1.group.id)

        links = self._parse_links(response["Link"])

        assert links["previous"]["results"] == "true"
        assert links["next"]["results"] == "false"

    def test_stats_period(self) -> None:
        # TODO(dcramer): this test really only checks if validation happens
        # on statsPeriod
        self.create_group(last_seen=before_now(seconds=1))
        self.create_group(last_seen=timezone.now())

        self.login_as(user=self.user)

        response = self.client.get(f"{self.path}?statsPeriod=24h", format="json")
        assert response.status_code == 200

        response = self.client.get(f"{self.path}?statsPeriod=14d", format="json")
        assert response.status_code == 200

        response = self.client.get(f"{self.path}?statsPeriod=", format="json")
        assert response.status_code == 200

        time.sleep(1)
        response = self.client.get(f"{self.path}?statsPeriod=48h", format="json")
        assert response.status_code == 400

    def test_environment(self) -> None:
        self.store_event(
            data={
                "fingerprint": ["put-me-in-group1"],
                "timestamp": self.min_ago.isoformat(),
                "environment": "production",
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "fingerprint": ["put-me-in-group2"],
                "timestamp": self.min_ago.isoformat(),
                "environment": "staging",
            },
            project_id=self.project.id,
        )

        self.login_as(user=self.user)

        response = self.client.get(self.path + "?environment=production", format="json")
        assert response.status_code == 200
        assert len(response.data) == 1

        response = self.client.get(self.path + "?environment=garbage", format="json")
        assert response.status_code == 200
        assert len(response.data) == 0

    def test_lookup_by_event_id(self) -> None:
        event_id = "c" * 32
        event = self.store_event(
            data={"event_id": event_id, "timestamp": self.min_ago.isoformat()},
            project_id=self.project.id,
        )
        assert event.group is not None
        self.login_as(user=self.user)

        response = self.client.get("{}?query={}".format(self.path, "c" * 32), format="json")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(event.group.id)
        assert response.data[0]["matchingEventId"] == event.event_id

    def test_lookup_by_event_with_matching_environment(self) -> None:
        project = self.project
        self.create_environment(name="test", project=project)

        event = self.store_event(
            data={"environment": "test", "timestamp": self.min_ago.isoformat()},
            project_id=self.project.id,
        )
        assert event.group is not None

        self.login_as(user=self.user)

        response = self.client.get(
            f"{self.path}?query={event.event_id}&environment=test", format="json"
        )
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(event.group.id)
        assert response.data[0]["matchingEventId"] == event.event_id
        assert response.data[0]["matchingEventEnvironment"] == "test"

    def test_lookup_by_event_id_with_whitespace(self) -> None:
        event = self.store_event(
            data={"event_id": "c" * 32, "timestamp": self.min_ago.isoformat()},
            project_id=self.project.id,
        )
        assert event.group is not None
        self.login_as(user=self.user)
        response = self.client.get(
            "{}?query=%20%20{}%20%20".format(self.path, "c" * 32), format="json"
        )
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(event.group.id)

    def test_lookup_by_unknown_event_id(self) -> None:
        self.create_group()
        self.create_group()

        self.login_as(user=self.user)
        response = self.client.get("{}?query={}".format(self.path, "c" * 32), format="json")
        assert response.status_code == 200
        assert len(response.data) == 0

    def test_lookup_by_short_id(self) -> None:
        group = self.group
        short_id = group.qualified_short_id

        self.login_as(user=self.user)
        response = self.client.get(f"{self.path}?query={short_id}&shortIdLookup=1", format="json")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response["X-Sentry-Direct-Hit"] == "1"

    def test_lookup_by_multiple_short_ids(self) -> None:
        group = self.group
        group2 = self.create_group(project=self.project)

        self.login_as(user=self.user)
        query = f"{group.qualified_short_id} {group2.qualified_short_id}"
        response = self.client.get(f"{self.path}?query={query}&shortIdLookup=1", format="json")
        assert response.status_code == 200
        assert {r["id"] for r in response.data} == {str(group.id), str(group2.id)}
        assert response.get("X-Sentry-Direct-Hit") != "1"

    def test_lookup_by_short_id_no_perms(self) -> None:
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        project2 = self.create_project(organization=organization)
        team = self.create_team(organization=organization)
        project2.add_team(team)
        group = self.create_group(project=project)
        user = self.create_user()
        self.create_member(organization=organization, user=user, teams=[team])

        short_id = group.qualified_short_id

        self.login_as(user=user)

        path = f"/api/0/projects/{organization.slug}/{project2.slug}/issues/"
        response = self.client.get(f"{path}?query={short_id}&shortIdLookup=1", format="json")
        assert response.status_code == 200
        assert len(response.data) == 0

    def test_lookup_by_first_release(self) -> None:
        self.login_as(self.user)
        project = self.project
        project2 = self.create_project(name="baz", organization=project.organization)
        release = Release.objects.create(organization=project.organization, version="12345")
        release.add_project(project)
        release.add_project(project2)
        group_event = self.store_event(
            data={"release": release.version, "timestamp": before_now(seconds=1).isoformat()},
            project_id=project.id,
        )
        assert group_event.group is not None
        group = group_event.group
        self.store_event(
            data={"release": release.version, "timestamp": before_now(seconds=1).isoformat()},
            project_id=project2.id,
        )
        url = "{}?query={}".format(self.path, 'first-release:"%s"' % release.version)
        response = self.client.get(url, format="json")
        issues = json.loads(response.content)
        assert response.status_code == 200
        assert len(issues) == 1
        assert int(issues[0]["id"]) == group.id

    def test_lookup_by_release(self) -> None:
        self.login_as(self.user)
        version = "12345"
        event = self.store_event(
            data={"tags": {"sentry:release": version}}, project_id=self.project.id
        )
        group = event.group
        assert group is not None
        url = "{}?query={}".format(self.path, quote('release:"%s"' % version))
        response = self.client.get(url, format="json")
        issues = json.loads(response.content)
        assert response.status_code == 200
        assert len(issues) == 1
        assert int(issues[0]["id"]) == group.id

    def test_lookup_by_release_wildcard(self) -> None:
        self.login_as(self.user)
        version = "12345"
        event = self.store_event(
            data={"tags": {"sentry:release": version}}, project_id=self.project.id
        )
        group = event.group
        assert group is not None
        release_wildcard = version[:3] + "*"
        url = "{}?query={}".format(self.path, quote('release:"%s"' % release_wildcard))
        response = self.client.get(url, format="json")
        issues = json.loads(response.content)
        assert response.status_code == 200
        assert len(issues) == 1
        assert int(issues[0]["id"]) == group.id

    def test_pending_delete_pending_merge_excluded(self) -> None:
        self.create_group(status=GroupStatus.PENDING_DELETION)
        group = self.create_group()
        self.create_group(status=GroupStatus.DELETION_IN_PROGRESS)
        self.create_group(status=GroupStatus.PENDING_MERGE)

        self.login_as(user=self.user)

        response = self.client.get(self.path + "?query=is:unresolved", format="json")
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(group.id)

    def test_filters_based_on_retention(self) -> None:
        self.login_as(user=self.user)

        self.create_group(last_seen=timezone.now() - timedelta(days=2))

        with self.options({"system.event-retention-days": 1}):
            response = self.client.get(self.path)

        assert response.status_code == 200, response.content
        assert len(response.data) == 0

    def test_token_auth(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["event:write"])
        response = self.client.get(
            self.path, format="json", HTTP_AUTHORIZATION=f"Bearer {token.token}"
        )
        assert response.status_code == 200, response.content

    def test_filter_not_unresolved(self) -> None:
        event = self.store_event(
            data={"timestamp": before_now(seconds=500).isoformat(), "fingerprint": ["group-1"]},
            project_id=self.project.id,
        )
        assert event.group is not None
        event.group.update(status=GroupStatus.RESOLVED, substatus=None)
        self.login_as(user=self.user)
        response = self.client.get(f"{self.path}?query=!is:unresolved", format="json")
        assert response.status_code == 200
        assert [int(r["id"]) for r in response.data] == [event.group.id]

    def test_single_group_by_hash(self) -> None:
        event = self.store_event(
            data={"timestamp": before_now(seconds=500).isoformat(), "fingerprint": ["group-1"]},
            project_id=self.project.id,
        )
        assert event.group is not None

        self.login_as(user=self.user)

        response = self.client.get(f"{self.path}?hashes={event.get_primary_hash()}")
        assert response.status_code == 200
        assert len(response.data) == 1
        assert int(response.data[0]["id"]) == event.group.id

    def test_multiple_groups_by_hashes(self) -> None:
        event = self.store_event(
            data={"timestamp": before_now(seconds=500).isoformat(), "fingerprint": ["group-1"]},
            project_id=self.project.id,
        )
        assert event.group is not None

        event2 = self.store_event(
            data={"timestamp": before_now(seconds=400).isoformat(), "fingerprint": ["group-2"]},
            project_id=self.project.id,
        )
        assert event2.group is not None
        self.login_as(user=self.user)

        response = self.client.get(
            f"{self.path}?hashes={event.get_primary_hash()}&hashes={event2.get_primary_hash()}"
        )
        assert response.status_code == 200
        assert len(response.data) == 2

        response_group_ids = [int(group["id"]) for group in response.data]
        assert event.group.id in response_group_ids
        assert event2.group.id in response_group_ids


class GroupUpdateTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.min_ago = timezone.now() - timedelta(minutes=1)

    @cached_property
    def path(self) -> str:
        return f"/api/0/projects/{self.project.organization.slug}/{self.project.slug}/issues/"

    def assertNoResolution(self, group: Group) -> None:
        assert not GroupResolution.objects.filter(group=group).exists()

    def test_global_resolve(self) -> None:
        group1 = self.create_group(status=GroupStatus.RESOLVED)
        group2 = self.create_group(status=GroupStatus.UNRESOLVED)
        group3 = self.create_group(status=GroupStatus.IGNORED)
        group4 = self.create_group(
            project=self.create_project(slug="foo"),
            status=GroupStatus.UNRESOLVED,
        )

        self.login_as(user=self.user)
        response = self.client.put(
            f"{self.path}?status=unresolved&query=is:unresolved",
            data={"status": "resolved"},
            format="json",
        )
        assert response.status_code == 200, response.data
        assert response.data == {"status": "resolved", "statusDetails": {}}

        # the previously resolved entry should not be included
        new_group1 = Group.objects.get(id=group1.id)
        assert new_group1.status == GroupStatus.RESOLVED
        assert new_group1.resolved_at is None

        # this wont exist because it wasn't affected
        assert not GroupSubscription.objects.filter(user_id=self.user.id, group=new_group1).exists()

        new_group2 = Group.objects.get(id=group2.id)
        assert new_group2.status == GroupStatus.RESOLVED
        assert new_group2.resolved_at is not None

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=new_group2, is_active=True
        ).exists()

        # the ignored entry should not be included
        new_group3 = Group.objects.get(id=group3.id)
        assert new_group3.status == GroupStatus.IGNORED
        assert new_group3.resolved_at is None

        assert not GroupSubscription.objects.filter(user_id=self.user.id, group=new_group3)

        new_group4 = Group.objects.get(id=group4.id)
        assert new_group4.status == GroupStatus.UNRESOLVED
        assert new_group4.resolved_at is None

        assert not GroupSubscription.objects.filter(user_id=self.user.id, group=new_group4)

    def test_bulk_resolve(self) -> None:
        self.login_as(user=self.user)

        for i in range(200):
            self.create_group(status=GroupStatus.UNRESOLVED)

        response = self.client.get(f"{self.path}?sort_by=date&query=is:unresolved", format="json")

        assert len(response.data) == 100

        response = self.client.put(
            f"{self.path}?status=unresolved&query=is:unresolved",
            data={"status": "resolved"},
            format="json",
        )
        assert response.status_code == 200, response.data

        assert response.data == {"status": "resolved", "statusDetails": {}}
        response = self.client.get(f"{self.path}?sort_by=date&query=is:unresolved", format="json")

        assert len(response.data) == 0

    def test_search_resolve_skips_issues_that_resolve_on_their_own(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        skipped = [
            self.create_group(type=group_type.type_id)
            for group_type in (MetricIssue, MonitorIncidentType, UptimeDomainCheckFailure)
        ]

        response = self.client.put(
            f"{self.path}?query=is:unresolved", data={"status": "resolved"}, format="json"
        )
        assert response.status_code == 200, response.data

        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED
        for skipped_group in skipped:
            skipped_group.refresh_from_db()
            assert skipped_group.status == GroupStatus.UNRESOLVED

        response = self.client.put(
            f"{self.path}?query=is:unresolved", data={"status": "resolved"}, format="json"
        )
        assert response.status_code == 204, response.data

    def test_search_archive_skips_resolved_cron_issue(self) -> None:
        self.login_as(user=self.user)
        resolved_error = self.create_group(status=GroupStatus.RESOLVED, substatus=None)
        open_cron = self.create_group(type=MonitorIncidentType.type_id)
        resolved_cron = self.create_group(
            type=MonitorIncidentType.type_id, status=GroupStatus.RESOLVED, substatus=None
        )

        response = self.client.put(f"{self.path}?query=", data={"status": "ignored"}, format="json")
        assert response.status_code == 200, response.data

        for group, status in (
            (resolved_error, GroupStatus.IGNORED),
            (open_cron, GroupStatus.IGNORED),
            (resolved_cron, GroupStatus.RESOLVED),
        ):
            group.refresh_from_db()
            assert group.status == status

    def test_search_priority_skips_issues_with_fixed_priority(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group(priority=PriorityLevel.HIGH)
        metric_group = self.create_group(type=MetricIssue.type_id, priority=PriorityLevel.HIGH)

        response = self.client.put(
            f"{self.path}?query=is:unresolved", data={"priority": "low"}, format="json"
        )
        assert response.status_code == 200, response.data

        group.refresh_from_db()
        metric_group.refresh_from_db()
        assert group.priority == PriorityLevel.LOW
        assert metric_group.priority == PriorityLevel.HIGH

    def test_cannot_resolve_metric_issue_by_id(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        metric_group = self.create_group(type=MetricIssue.type_id)

        response = self.client.put(
            f"{self.path}?id={group.id}&id={metric_group.id}",
            data={"status": "resolved"},
            format="json",
        )
        assert response.status_code == 400, response.data
        assert response.data["detail"] == "Cannot manually resolve one or more issues."
        assert response.data["code"] == "issue_not_manually_resolvable"

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED

    def test_cannot_resolve_cron_or_uptime_issue(self) -> None:
        self.login_as(user=self.user)
        self.create_release(project=self.project)

        for group_type in (MonitorIncidentType, UptimeDomainCheckFailure):
            group = self.create_group(type=group_type.type_id)
            for data in (
                {"status": "resolved"},
                {"status": "resolved", "statusDetails": {"inNextRelease": True}},
                {"status": "resolvedInNextRelease"},
            ):
                response = self.client.put(f"{self.path}?id={group.id}", data=data, format="json")
                assert response.status_code == 400, response.data
                assert response.data["code"] == "issue_not_manually_resolvable"

            group.refresh_from_db()
            assert group.status == GroupStatus.UNRESOLVED

    def test_rejected_resolve_does_not_change_priority(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group(type=MonitorIncidentType.type_id, priority=PriorityLevel.HIGH)

        response = self.client.put(
            f"{self.path}?id={group.id}",
            data={"priority": "low", "status": "resolved"},
            format="json",
        )
        assert response.status_code == 400, response.data

        group.refresh_from_db()
        assert group.priority == PriorityLevel.HIGH

    def test_cannot_change_status_of_resolved_cron_or_uptime_issue(self) -> None:
        self.login_as(user=self.user)

        for group_type in (MonitorIncidentType, UptimeDomainCheckFailure):
            group = self.create_group(
                type=group_type.type_id, status=GroupStatus.RESOLVED, substatus=None
            )
            for status in ("unresolved", "ignored"):
                response = self.client.put(
                    f"{self.path}?id={group.id}", data={"status": status}, format="json"
                )
                assert response.status_code == 400, response.data
                assert response.data["code"] == "issue_resolved_status_locked"

            group.refresh_from_db()
            assert group.status == GroupStatus.RESOLVED

    def test_can_archive_and_unarchive_open_cron_issue(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group(type=MonitorIncidentType.type_id)

        response = self.client.put(
            f"{self.path}?id={group.id}", data={"status": "ignored"}, format="json"
        )
        assert response.status_code == 200, response.data
        group.refresh_from_db()
        assert group.status == GroupStatus.IGNORED

        response = self.client.put(
            f"{self.path}?id={group.id}", data={"status": "unresolved"}, format="json"
        )
        assert response.status_code == 200, response.data

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED

    def test_can_set_priority_of_cron_or_uptime_issue(self) -> None:
        self.login_as(user=self.user)

        for group_type in (MonitorIncidentType, UptimeDomainCheckFailure):
            group = self.create_group(type=group_type.type_id, priority=PriorityLevel.HIGH)
            response = self.client.put(
                f"{self.path}?id={group.id}", data={"priority": "low"}, format="json"
            )
            assert response.status_code == 200, response.data

            group.refresh_from_db()
            assert group.priority == PriorityLevel.LOW

    @patch("sentry.integrations.example.integration.ExampleIntegration.sync_status_outbound")
    def test_resolve_with_integration(self, mock_sync_status_outbound: MagicMock) -> None:
        self.login_as(user=self.user)

        org = self.organization

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(provider="example", name="Example")
            integration.add_organization(org, self.user)
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                integration_id=integration.id, organization_id=group.organization.id
            ).update(
                config={
                    "sync_comments": True,
                    "sync_status_outbound": True,
                    "sync_status_inbound": True,
                    "sync_assignee_outbound": True,
                    "sync_assignee_inbound": True,
                }
            )
        external_issue = ExternalIssue.objects.get_or_create(
            organization_id=org.id, integration_id=integration.id, key="APP-%s" % group.id
        )[0]

        GroupLink.objects.get_or_create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.issue,
            linked_id=external_issue.id,
            relationship=GroupLink.Relationship.references,
        )[0]

        response = self.client.get(f"{self.path}?sort_by=date&query=is:unresolved", format="json")

        assert len(response.data) == 1

        with self.tasks():
            with self.feature({"organizations:integrations-issue-sync": True}):
                response = self.client.put(
                    f"{self.path}?status=unresolved&query=is:unresolved",
                    data={"status": "resolved"},
                    format="json",
                )
                assert response.status_code == 200, response.data

                group = Group.objects.get(id=group.id)
                assert group.status == GroupStatus.RESOLVED

                assert response.data == {"status": "resolved", "statusDetails": {}}
                mock_sync_status_outbound.assert_called_once_with(
                    external_issue, True, group.project_id
                )

        response = self.client.get(f"{self.path}?sort_by=date&query=is:unresolved", format="json")
        assert len(response.data) == 0

    @patch("sentry.integrations.example.integration.ExampleIntegration.sync_status_outbound")
    def test_set_unresolved_with_integration(self, mock_sync_status_outbound: MagicMock) -> None:
        release = self.create_release(project=self.project, version="abc")
        group = self.create_group(status=GroupStatus.RESOLVED)
        org = self.organization
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(provider="example", name="Example")
            integration.add_organization(org, self.user)
            OrganizationIntegration.objects.filter(
                integration_id=integration.id, organization_id=group.organization.id
            ).update(
                config={
                    "sync_comments": True,
                    "sync_status_outbound": True,
                    "sync_status_inbound": True,
                    "sync_assignee_outbound": True,
                    "sync_assignee_inbound": True,
                }
            )
        GroupResolution.objects.create(group=group, release=release)
        external_issue = ExternalIssue.objects.get_or_create(
            organization_id=org.id, integration_id=integration.id, key="APP-%s" % group.id
        )[0]

        GroupLink.objects.get_or_create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.issue,
            linked_id=external_issue.id,
            relationship=GroupLink.Relationship.references,
        )[0]

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"

        with self.tasks():
            with self.feature({"organizations:integrations-issue-sync": True}):
                response = self.client.put(url, data={"status": "unresolved"}, format="json")
                assert response.status_code == 200
                assert response.data == {"status": "unresolved", "statusDetails": {}}

                group = Group.objects.get(id=group.id)
                assert group.status == GroupStatus.UNRESOLVED

                self.assertNoResolution(group)

                assert GroupSubscription.objects.filter(
                    user_id=self.user.id, group=group, is_active=True
                ).exists()
                mock_sync_status_outbound.assert_called_once_with(
                    external_issue, False, group.project_id
                )

    def test_self_assign_issue(self) -> None:
        group = self.create_group(status=GroupStatus.UNRESOLVED)
        user = self.user

        with assume_test_silo_mode(SiloMode.CONTROL):
            uo1 = UserOption.objects.create(
                key="self_assign_issue", value="1", project_id=None, user=user
            )

        self.login_as(user=user)
        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "resolved"}, format="json")

        assert response.status_code == 200, response.data
        assert response.data["assignedTo"]["id"] == str(user.id)
        assert response.data["assignedTo"]["type"] == "user"
        assert response.data["status"] == "resolved"

        assert GroupAssignee.objects.filter(group=group, user_id=user.id).exists()

        assert GroupSubscription.objects.filter(
            user_id=user.id, group=group, is_active=True
        ).exists()

        with assume_test_silo_mode(SiloMode.CONTROL):
            uo1.delete()

    def test_self_assign_issue_next_release(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="a")
        release.add_project(self.project)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        with assume_test_silo_mode(SiloMode.CONTROL):
            uo1 = UserOption.objects.create(
                key="self_assign_issue", value="1", project_id=None, user=self.user
            )

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "resolvedInNextRelease"}, format="json")
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inNextRelease"]
        assert response.data["assignedTo"]["id"] == str(self.user.id)
        assert response.data["assignedTo"]["type"] == "user"

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        assert GroupResolution.objects.filter(group=group, release=release).exists()

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(
            group=group, type=ActivityType.SET_RESOLVED_IN_RELEASE.value
        )
        assert activity.data["version"] == ""
        with assume_test_silo_mode(SiloMode.CONTROL):
            uo1.delete()

    def test_selective_status_update(self) -> None:
        group1 = self.create_group(status=GroupStatus.RESOLVED)
        group1.resolved_at = timezone.now()
        group1.save()
        group2 = self.create_group(status=GroupStatus.UNRESOLVED)
        group3 = self.create_group(status=GroupStatus.IGNORED)
        group4 = self.create_group(
            project=self.create_project(slug="foo"),
            status=GroupStatus.UNRESOLVED,
        )

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&group4={group4.id}"
        response = self.client.put(url, data={"status": "resolved"}, format="json")
        assert response.status_code == 200
        assert response.data == {"status": "resolved", "statusDetails": {}}

        new_group1 = Group.objects.get(id=group1.id)
        assert new_group1.resolved_at is not None
        assert new_group1.status == GroupStatus.RESOLVED

        new_group2 = Group.objects.get(id=group2.id)
        assert new_group2.resolved_at is not None
        assert new_group2.status == GroupStatus.RESOLVED

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=new_group2, is_active=True
        ).exists()

        new_group3 = Group.objects.get(id=group3.id)
        assert new_group3.resolved_at is None
        assert new_group3.status == GroupStatus.IGNORED

        new_group4 = Group.objects.get(id=group4.id)
        assert new_group4.resolved_at is None
        assert new_group4.status == GroupStatus.UNRESOLVED

    def test_set_resolved_in_current_release(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="a")
        release.add_project(self.project)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={"status": "resolved", "statusDetails": {"inRelease": "latest"}},
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inRelease"] == release.version
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)
        assert "activity" in response.data

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved
        assert resolution.actor_id == self.user.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(
            group=group, type=ActivityType.SET_RESOLVED_IN_RELEASE.value
        )
        assert activity.data["version"] == release.version

    def test_set_resolved_in_explicit_release(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="a")
        release.add_project(self.project)
        release2 = Release.objects.create(organization_id=self.project.organization_id, version="b")
        release2.add_project(self.project)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={"status": "resolved", "statusDetails": {"inRelease": release.version}},
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inRelease"] == release.version
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)
        assert "activity" in response.data

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved
        assert resolution.actor_id == self.user.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(
            group=group, type=ActivityType.SET_RESOLVED_IN_RELEASE.value
        )
        assert activity.data["version"] == release.version

    def test_set_resolved_in_next_release(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="a")
        release.add_project(self.project)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={"status": "resolved", "statusDetails": {"inNextRelease": True}},
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inNextRelease"]
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)
        assert "activity" in response.data

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_next_release
        assert resolution.status == GroupResolution.Status.pending
        assert resolution.actor_id == self.user.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(
            group=group, type=ActivityType.SET_RESOLVED_IN_RELEASE.value
        )
        assert activity.data["version"] == ""

    def test_set_resolved_in_next_release_legacy(self) -> None:
        release = Release.objects.create(organization_id=self.project.organization_id, version="a")
        release.add_project(self.project)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "resolvedInNextRelease"}, format="json")
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inNextRelease"]
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_next_release
        assert resolution.status == GroupResolution.Status.pending
        assert resolution.actor_id == self.user.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(
            group=group, type=ActivityType.SET_RESOLVED_IN_RELEASE.value
        )
        assert activity.data["version"] == ""

    def test_set_resolved_in_explicit_commit_unreleased(self) -> None:
        repo = self.create_repo(project=self.project, name=self.project.name)
        commit = self.create_commit(project=self.project, repo=repo)
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={
                "status": "resolved",
                "statusDetails": {"inCommit": {"commit": commit.key, "repository": repo.name}},
            },
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inCommit"]["id"] == commit.key
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        link = GroupLink.objects.get(group_id=group.id)
        assert link.linked_type == GroupLink.LinkedType.commit
        assert link.relationship == GroupLink.Relationship.resolves
        assert link.linked_id == commit.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(group=group, type=ActivityType.SET_RESOLVED_IN_COMMIT.value)
        assert activity.data["commit"] == commit.id

    def test_set_resolved_in_explicit_commit_with_duplicate_repository_name(self) -> None:
        repo = self.create_repo(project=self.project, name=self.project.name)
        commit = self.create_commit(project=self.project, repo=repo)
        self.create_repo(
            project=self.project,
            name=repo.name,
            provider="integrations:github",
            external_id="duplicate-repository",
        )
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={
                "status": "resolved",
                "statusDetails": {"inCommit": {"commit": commit.key, "repository": repo.name}},
            },
            format="json",
        )

        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inCommit"]["id"] == commit.key

        link = GroupLink.objects.get(group_id=group.id)
        assert link.linked_id == commit.id

    def test_set_resolved_in_explicit_commit_released(self) -> None:
        release = self.create_release(project=self.project)
        repo = self.create_repo(project=self.project, name=self.project.name)
        commit = self.create_commit(project=self.project, repo=repo, release=release)

        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={
                "status": "resolved",
                "statusDetails": {"inCommit": {"commit": commit.key, "repository": repo.name}},
            },
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inCommit"]["id"] == commit.key
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        link = GroupLink.objects.get(group_id=group.id)
        assert link.project_id == self.project.id
        assert link.linked_type == GroupLink.LinkedType.commit
        assert link.relationship == GroupLink.Relationship.resolves
        assert link.linked_id == commit.id

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

        activity = Activity.objects.get(group=group, type=ActivityType.SET_RESOLVED_IN_COMMIT.value)
        assert activity.data["commit"] == commit.id

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved

    def test_set_resolved_in_explicit_commit_missing(self) -> None:
        repo = self.create_repo(project=self.project, name=self.project.name)
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={
                "status": "resolved",
                "statusDetails": {"inCommit": {"commit": "a" * 40, "repository": repo.name}},
            },
            format="json",
        )
        assert response.status_code == 400
        assert (
            response.data["statusDetails"]["inCommit"]["commit"][0]
            == "Unable to find the given commit."
        )

    def test_set_resolved_in_explicit_commit_with_existing_grouplink(self) -> None:
        """
        Test that resolving via API with inCommit works when a GroupLink already exists.

        This scenario occurs when:
        1. A commit is pushed with "Fixes ISSUE-123" in the message
        2. The resolved_in_commit signal creates a GroupLink (but doesn't resolve)
        3. User then manually resolves via API with the same commit

        The API should handle the existing GroupLink gracefully (no IntegrityError).
        """
        repo = self.create_repo(project=self.project, name=self.project.name)
        commit = self.create_commit(project=self.project, repo=repo)
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        # Simulate what resolved_in_commit does when a commit is pushed:
        # It creates a GroupLink but does NOT resolve the issue
        GroupLink.objects.create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.commit,
            relationship=GroupLink.Relationship.resolves,
            linked_id=commit.id,
        )

        self.login_as(user=self.user)

        # Now resolve via API with the same commit - should not raise IntegrityError
        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url,
            data={
                "status": "resolved",
                "statusDetails": {"inCommit": {"commit": commit.key, "repository": repo.name}},
            },
            format="json",
        )
        assert response.status_code == 200
        assert response.data["status"] == "resolved"
        assert response.data["statusDetails"]["inCommit"]["id"] == commit.key

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.RESOLVED

        # Should still only have one GroupLink (no duplicates)
        assert GroupLink.objects.filter(group_id=group.id).count() == 1
        link = GroupLink.objects.get(group_id=group.id)
        assert link.linked_type == GroupLink.LinkedType.commit
        assert link.relationship == GroupLink.Relationship.resolves
        assert link.linked_id == commit.id

    def test_set_unresolved(self) -> None:
        release = self.create_release(project=self.project, version="abc")
        group = self.create_group(status=GroupStatus.RESOLVED)
        GroupResolution.objects.create(group=group, release=release)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "unresolved"}, format="json")
        assert response.status_code == 200
        assert response.data == {"status": "unresolved", "statusDetails": {}}

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.UNRESOLVED

        self.assertNoResolution(group)

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group, is_active=True
        ).exists()

    def test_set_unresolved_on_snooze(self) -> None:
        group = self.create_group(status=GroupStatus.IGNORED)

        GroupSnooze.objects.create(group=group, until=timezone.now() - timedelta(days=1))

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "unresolved"}, format="json")
        assert response.status_code == 200
        assert response.data == {"status": "unresolved", "statusDetails": {}}

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.UNRESOLVED

    def test_basic_ignore(self) -> None:
        group = self.create_group(status=GroupStatus.RESOLVED)

        snooze = GroupSnooze.objects.create(group=group, until=timezone.now())

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"status": "ignored"}, format="json")

        assert response.status_code == 200

        # existing snooze objects should be cleaned up
        assert not GroupSnooze.objects.filter(id=snooze.id).exists()

        group = Group.objects.get(id=group.id)
        assert group.status == GroupStatus.IGNORED

        assert response.data == {"status": "ignored", "statusDetails": {}}

    def test_snooze_duration(self) -> None:
        group = self.create_group(status=GroupStatus.RESOLVED)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url, data={"status": "ignored", "ignoreDuration": 30}, format="json"
        )

        assert response.status_code == 200

        snooze = GroupSnooze.objects.get(group=group)

        now = timezone.now()

        assert snooze.count is None
        assert snooze.until is not None
        assert snooze.until > now + timedelta(minutes=29)
        assert snooze.until < now + timedelta(minutes=31)
        assert snooze.user_count is None
        assert snooze.user_window is None
        assert snooze.window is None

        assert response.data["status"] == "ignored"
        assert response.data["statusDetails"]["ignoreCount"] == snooze.count
        assert response.data["statusDetails"]["ignoreWindow"] == snooze.window
        assert response.data["statusDetails"]["ignoreUserCount"] == snooze.user_count
        assert response.data["statusDetails"]["ignoreUserWindow"] == snooze.user_window
        assert response.data["statusDetails"]["ignoreUntil"] == snooze.until
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

    def test_snooze_count(self) -> None:
        group = self.create_group(status=GroupStatus.RESOLVED, times_seen=1)

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url, data={"status": "ignored", "ignoreCount": 100}, format="json"
        )

        assert response.status_code == 200

        snooze = GroupSnooze.objects.get(group=group)
        assert snooze.count == 100
        assert snooze.until is None
        assert snooze.user_count is None
        assert snooze.user_window is None
        assert snooze.window is None
        assert snooze.state is not None
        assert snooze.state["times_seen"] == 1

        assert response.data["status"] == "ignored"
        assert response.data["statusDetails"]["ignoreCount"] == snooze.count
        assert response.data["statusDetails"]["ignoreWindow"] == snooze.window
        assert response.data["statusDetails"]["ignoreUserCount"] == snooze.user_count
        assert response.data["statusDetails"]["ignoreUserWindow"] == snooze.user_window
        assert response.data["statusDetails"]["ignoreUntil"] == snooze.until
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

    def test_snooze_repeated_short_id(self) -> None:
        group = self.create_group(status=GroupStatus.RESOLVED, times_seen=1)

        self.login_as(user=self.user)

        short_id = group.qualified_short_id
        url = f"{self.path}?id={short_id}&id={short_id}"
        response = self.client.put(
            url, data={"status": "ignored", "ignoreCount": 100}, format="json"
        )

        assert response.status_code == 200
        snooze = GroupSnooze.objects.get(group=group)
        assert snooze.count == 100

    def test_snooze_user_count(self) -> None:
        for i in range(10):
            event = self.store_event(
                data={
                    "fingerprint": ["put-me-in-group-1"],
                    "user": {"id": str(i)},
                    "timestamp": (self.min_ago + timedelta(seconds=i)).isoformat(),
                },
                project_id=self.project.id,
            )
            assert event.group is not None

        assert event.group is not None
        group = Group.objects.get(id=event.group.id)
        group.status = GroupStatus.RESOLVED
        group.substatus = None
        group.save()

        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(
            url, data={"status": "ignored", "ignoreUserCount": 10}, format="json"
        )

        assert response.status_code == 200

        snooze = GroupSnooze.objects.get(group=group)
        assert snooze.count is None
        assert snooze.until is None
        assert snooze.user_count == 10
        assert snooze.user_window is None
        assert snooze.window is None
        assert snooze.state is not None
        assert snooze.state["users_seen"] == 10

        assert response.data["status"] == "ignored"
        assert response.data["statusDetails"]["ignoreCount"] == snooze.count
        assert response.data["statusDetails"]["ignoreWindow"] == snooze.window
        assert response.data["statusDetails"]["ignoreUserCount"] == snooze.user_count
        assert response.data["statusDetails"]["ignoreUserWindow"] == snooze.user_window
        assert response.data["statusDetails"]["ignoreUntil"] == snooze.until
        assert response.data["statusDetails"]["actor"]["id"] == str(self.user.id)

    def test_set_bookmarked(self) -> None:
        group1 = self.create_group(status=GroupStatus.RESOLVED)
        group2 = self.create_group(status=GroupStatus.UNRESOLVED)
        group3 = self.create_group(status=GroupStatus.IGNORED)
        group4 = self.create_group(
            project=self.create_project(slug="foo"),
            status=GroupStatus.UNRESOLVED,
        )

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&group4={group4.id}"
        response = self.client.put(url, data={"isBookmarked": "true"}, format="json")
        assert response.status_code == 200
        assert response.data == {"isBookmarked": True}

        bookmark1 = GroupBookmark.objects.filter(group=group1, user_id=self.user.id)
        assert bookmark1.exists()

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group1, is_active=True
        ).exists()

        bookmark2 = GroupBookmark.objects.filter(group=group2, user_id=self.user.id)
        assert bookmark2.exists()

        assert GroupSubscription.objects.filter(
            user_id=self.user.id, group=group2, is_active=True
        ).exists()

        bookmark3 = GroupBookmark.objects.filter(group=group3, user_id=self.user.id)
        assert not bookmark3.exists()

        bookmark4 = GroupBookmark.objects.filter(group=group4, user_id=self.user.id)
        assert not bookmark4.exists()

    def test_subscription(self) -> None:
        group1 = self.create_group()
        group2 = self.create_group()
        group3 = self.create_group()
        group4 = self.create_group(project=self.create_project(slug="foo"))

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&group4={group4.id}"
        response = self.client.put(url, data={"isSubscribed": "true"}, format="json")
        assert response.status_code == 200
        assert response.data == {"isSubscribed": True, "subscriptionDetails": {"reason": "unknown"}}

        assert GroupSubscription.objects.filter(
            group=group1, user_id=self.user.id, is_active=True
        ).exists()

        assert GroupSubscription.objects.filter(
            group=group2, user_id=self.user.id, is_active=True
        ).exists()

        assert not GroupSubscription.objects.filter(group=group3, user_id=self.user.id).exists()

        assert not GroupSubscription.objects.filter(group=group4, user_id=self.user.id).exists()

    def test_set_public(self) -> None:
        group1 = self.create_group()
        group2 = self.create_group()

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}"
        response = self.client.put(url, data={"isPublic": "true"}, format="json")
        assert response.status_code == 200
        assert response.data["isPublic"] is True
        assert "shareId" in response.data

        new_group1 = Group.objects.get(id=group1.id)
        assert bool(new_group1.get_share_id())

        new_group2 = Group.objects.get(id=group2.id)
        assert bool(new_group2.get_share_id())

    def test_set_private(self) -> None:
        group1 = self.create_group()
        group2 = self.create_group()

        # Manually mark them as shared
        for g in group1, group2:
            GroupShare.objects.create(project_id=g.project_id, group=g)
            assert bool(g.get_share_id())

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}"
        response = self.client.put(url, data={"isPublic": "false"}, format="json")
        assert response.status_code == 200
        assert response.data == {"isPublic": False, "shareId": None}

        new_group1 = Group.objects.get(id=group1.id)
        assert not bool(new_group1.get_share_id())

        new_group2 = Group.objects.get(id=group2.id)
        assert not bool(new_group2.get_share_id())

    def test_set_has_seen(self) -> None:
        group1 = self.create_group(status=GroupStatus.RESOLVED)
        group2 = self.create_group(status=GroupStatus.UNRESOLVED)
        group3 = self.create_group(status=GroupStatus.IGNORED)
        group4 = self.create_group(
            project=self.create_project(slug="foo"),
            status=GroupStatus.UNRESOLVED,
        )

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&group4={group4.id}"
        response = self.client.put(url, data={"hasSeen": "true"}, format="json")
        assert response.status_code == 200
        assert response.data == {"hasSeen": True}

        r1 = GroupSeen.objects.filter(group=group1, user_id=self.user.id)
        assert r1.exists()

        r2 = GroupSeen.objects.filter(group=group2, user_id=self.user.id)
        assert r2.exists()

        r3 = GroupSeen.objects.filter(group=group3, user_id=self.user.id)
        assert not r3.exists()

        r4 = GroupSeen.objects.filter(group=group4, user_id=self.user.id)
        assert not r4.exists()

    @patch("sentry.issues.merge.uuid4")
    @patch("sentry.issues.merge.start_merge_groups")
    @patch("sentry.eventstream.backend")
    def test_merge(
        self, mock_eventstream: MagicMock, merge_groups: MagicMock, mock_uuid4: MagicMock
    ) -> None:
        eventstream_state = object()
        mock_eventstream.start_merge = Mock(return_value=eventstream_state)

        mock_uuid4.return_value = self.get_mock_uuid()

        today = datetime.datetime.now(tz=datetime.UTC)
        yesterday = today - datetime.timedelta(days=1)
        group1 = self.create_group(first_seen=today, times_seen=1)
        group2 = self.create_group(first_seen=yesterday, times_seen=50)
        group3 = self.create_group(first_seen=today, times_seen=2)
        self.create_group()

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&id={group3.id}"
        response = self.client.put(url, data={"merge": "1"}, format="json")
        assert response.status_code == 200
        assert response.data["merge"]["parent"] == str(group2.id)
        assert sorted(response.data["merge"]["children"]) == sorted(
            [str(group1.id), str(group3.id)]
        )

        mock_eventstream.start_merge.assert_called_once_with(
            group1.project_id,
            [group3.id, group1.id],
            group2.id,
            group2.first_seen,
        )

        assert len(merge_groups.mock_calls) == 1
        merge_groups.delay.assert_any_call(
            from_object_ids=[group3.id, group1.id],
            to_object_id=group2.id,
            transaction_id="abc123",
            eventstream_state=eventstream_state,
        )

    @patch("sentry.issues.merge.uuid4")
    @patch("sentry.issues.merge.start_merge_groups")
    @patch("sentry.eventstream.backend")
    def test_merge_performance_issues(
        self, mock_eventstream: MagicMock, merge_groups: MagicMock, mock_uuid4: MagicMock
    ) -> None:
        eventstream_state = object()
        mock_eventstream.start_merge = Mock(return_value=eventstream_state)

        mock_uuid4.return_value = self.get_mock_uuid()
        group1 = self.create_group(times_seen=1, type=PerformanceSlowDBQueryGroupType.type_id)
        group2 = self.create_group(times_seen=50, type=PerformanceSlowDBQueryGroupType.type_id)
        group3 = self.create_group(times_seen=2, type=PerformanceSlowDBQueryGroupType.type_id)
        self.create_group()

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}&id={group3.id}"
        response = self.client.put(url, data={"merge": "1"}, format="json")

        assert response.status_code == 400, response.content

    def test_assign(self) -> None:
        group1 = self.create_group(is_public=True)
        group2 = self.create_group(is_public=True)
        user = self.user

        self.login_as(user=user)
        url = f"{self.path}?id={group1.id}"
        response = self.client.put(url, data={"assignedTo": user.username})

        assert response.status_code == 200
        assert response.data["assignedTo"]["id"] == str(user.id)
        assert response.data["assignedTo"]["type"] == "user"
        assert GroupAssignee.objects.filter(group=group1, user_id=user.id).exists()

        assert not GroupAssignee.objects.filter(group=group2, user_id=user.id).exists()

        assert (
            Activity.objects.filter(
                group=group1, user_id=user.id, type=ActivityType.ASSIGNED.value
            ).count()
            == 1
        )

        assert GroupSubscription.objects.filter(
            user_id=user.id, group=group1, is_active=True
        ).exists()

        response = self.client.put(url, data={"assignedTo": ""}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["assignedTo"] is None

        assert not GroupAssignee.objects.filter(group=group1, user_id=user.id).exists()

    def test_assign_non_member(self) -> None:
        group = self.create_group(is_public=True)
        member = self.user
        non_member = self.create_user("bar@example.com")

        self.login_as(user=member)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": non_member.username}, format="json")

        assert response.status_code == 400, response.content

    def test_assign_team(self) -> None:
        self.login_as(user=self.user)

        group = self.create_group()
        other_member = self.create_user("bar@example.com")
        team = self.create_team(
            organization=group.project.organization, members=[self.user, other_member]
        )

        group.project.add_team(team)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": f"team:{team.id}"})

        assert response.status_code == 200
        assert response.data["assignedTo"]["id"] == str(team.id)
        assert response.data["assignedTo"]["type"] == "team"
        assert GroupAssignee.objects.filter(group=group, team=team).exists()

        assert Activity.objects.filter(group=group, type=ActivityType.ASSIGNED.value).count() == 1

        assert GroupSubscription.objects.filter(group=group, is_active=True).count() == 2

        response = self.client.put(url, data={"assignedTo": ""}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["assignedTo"] is None

    def test_assign_team_when_user_not_on_target_team_in_closed_membership(self) -> None:
        """
        A user with project access can assign any team that also has project access,
        even one they are not a member of.
        """
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        group = self.create_group()

        member_user = self.create_user("member@example.com")
        member_team = self.create_team(organization=group.project.organization, name="member-team")
        self.create_member(
            user=member_user, organization=self.organization, role="member", teams=[member_team]
        )
        group.project.add_team(member_team)

        other_team = self.create_team(organization=group.project.organization, name="other-team")
        group.project.add_team(other_team)

        self.login_as(user=member_user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": f"team:{other_team.id}"})

        assert response.status_code == 200, response.content
        assert response.data["assignedTo"]["id"] == str(other_team.id)
        assert GroupAssignee.objects.filter(group=group, team=other_team).exists()

    def test_assign_team_without_project_access_when_open_membership_disabled(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        group = self.create_group()

        member_user = self.create_user("member@example.com")
        member_team = self.create_team(organization=group.project.organization, name="member-team")
        self.create_member(
            user=member_user, organization=self.organization, role="member", teams=[member_team]
        )
        group.project.add_team(member_team)

        other_team = self.create_team(organization=group.project.organization, name="other-team")

        self.login_as(user=member_user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": f"team:{other_team.id}"})

        assert response.status_code == 400, response.content
        assert "without access to the project" in str(response.data)
        assert not GroupAssignee.objects.filter(group=group, team=other_team).exists()

    def test_assign_team_when_open_membership_enabled(self) -> None:
        """
        Test that a user CAN assign an issue to any team when Open Team Membership
        is enabled, even if they are not a member of that team.
        """
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        group = self.create_group()

        member_user = self.create_user("member@example.com")
        member_team = self.create_team(organization=group.project.organization, name="member-team")
        self.create_member(
            user=member_user, organization=self.organization, role="member", teams=[member_team]
        )
        group.project.add_team(member_team)

        other_team = self.create_team(organization=group.project.organization, name="other-team")
        group.project.add_team(other_team)

        self.login_as(user=member_user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": f"team:{other_team.id}"})

        assert response.status_code == 200, response.content
        assert response.data["assignedTo"]["id"] == str(other_team.id)
        assert response.data["assignedTo"]["type"] == "team"
        assert GroupAssignee.objects.filter(group=group, team=other_team).exists()

    def test_unassign_in_closed_membership(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        group = self.create_group()
        GroupAssignee.objects.assign(group, self.user)
        self.login_as(user=self.user)

        url = f"{self.path}?id={group.id}"
        response = self.client.put(url, data={"assignedTo": ""})

        assert response.status_code == 200, response.content
        assert not GroupAssignee.objects.filter(group=group).exists()

    def test_discard(self) -> None:
        group1 = self.create_group(is_public=True)
        group2 = self.create_group(is_public=True)
        group_hash = GroupHash.objects.create(hash="x" * 32, project=group1.project, group=group1)
        user = self.user

        self.login_as(user=user)
        url = f"{self.path}?id={group1.id}"
        with self.tasks():
            with self.feature("projects:discard-groups"):
                response = self.client.put(url, data={"discard": True})

        assert response.status_code == 204
        assert not Group.objects.filter(id=group1.id).exists()
        assert Group.objects.filter(id=group2.id).exists()
        assert GroupHash.objects.filter(id=group_hash.id).exists()
        group_tombstone_id = GroupHash.objects.get(id=group_hash.id).group_tombstone_id
        assert group_tombstone_id is not None
        tombstone = GroupTombstone.objects.get(id=group_tombstone_id)
        assert tombstone.message == group1.message
        assert tombstone.culprit == group1.culprit
        assert tombstone.project == group1.project
        assert tombstone.data == group1.data

    @patch(
        "sentry.models.OrganizationMember.get_scopes",
        return_value=frozenset(s for s in settings.SENTRY_SCOPES if s != "event:admin"),
    )
    def test_discard_requires_events_admin(self, mock_get_scopes: MagicMock) -> None:
        group1 = self.create_group(is_public=True)
        user = self.user

        self.login_as(user=user)

        url = f"{self.path}?id={group1.id}"
        with self.tasks(), self.feature("projects:discard-groups"):
            response = self.client.put(url, data={"discard": True})

        assert response.status_code == 400
        assert Group.objects.filter(id=group1.id).exists()

    def test_update_by_qualified_short_id_rejects_cross_project(self) -> None:
        """Cannot modify issues in another project via qualified short ID."""
        other_project = self.create_project(
            organization=self.project.organization, slug="other-proj"
        )
        other_group = self.create_group(project=other_project, status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)
        url = f"{self.path}?id={other_group.qualified_short_id}"
        response = self.client.put(url, data={"status": "resolved"}, format="json")

        assert response.status_code == 204

        other_group.refresh_from_db()
        assert other_group.status == GroupStatus.UNRESOLVED

    def test_update_by_qualified_short_id_rejects_cross_org(self) -> None:
        """Cannot modify issues in a different organization via qualified short ID."""
        other_org = self.create_organization(owner=self.create_user())
        other_project = self.create_project(organization=other_org, slug="cross-org-proj")
        other_group = self.create_group(project=other_project, status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)
        url = f"{self.path}?id={other_group.qualified_short_id}"
        response = self.client.put(url, data={"status": "resolved"}, format="json")

        assert response.status_code == 204

        other_group.refresh_from_db()
        assert other_group.status == GroupStatus.UNRESOLVED

    def test_update_by_qualified_short_id_allows_same_project(self) -> None:
        """Can modify issues in the same project via qualified short ID."""
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        self.login_as(user=self.user)
        url = f"{self.path}?id={group.qualified_short_id}"
        response = self.client.put(url, data={"status": "resolved"}, format="json")

        assert response.status_code == 200

        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED


class GroupDeleteTest(APITestCase, SnubaTestCase):
    @cached_property
    def path(self) -> str:
        return f"/api/0/projects/{self.project.organization.slug}/{self.project.slug}/issues/"

    def create_groups(
        self, groups_to_create: Sequence[tuple[int, Project, int | str | None]]
    ) -> list[Group]:
        groups = []
        for status, project, type in groups_to_create:
            if type is None:
                groups.append(self.create_group(status=status, project=project))
            else:
                groups.append(self.create_group(status=status, project=project, type=type))

        for g in groups:
            hash = uuid4().hex
            GroupHash.objects.create(project=g.project, hash=hash, group=g)

        return groups

    def assert_groups_being_deleted(self, groups: Sequence[Group]) -> None:
        for g in groups:
            assert Group.objects.get(id=g.id).status == GroupStatus.PENDING_DELETION
            assert GroupHash.objects.filter(group_id=g.id).exists()

    def assert_groups_are_gone(self, groups: Sequence[Group]) -> None:
        for g in groups:
            assert not Group.objects.filter(id=g.id).exists()
            assert not GroupHash.objects.filter(group_id=g.id).exists()

    def assert_groups_not_deleted(self, groups: Sequence[Group]) -> None:
        for g in groups:
            assert Group.objects.filter(id=g.id).exists()
            assert Group.objects.get(id=g.id).status != GroupStatus.PENDING_DELETION
            assert GroupHash.objects.filter(group_id=g.id).exists()

    def assert_audit_log_entry(self, groups: Sequence[Group], mock_record_audit_log: Mock) -> None:
        calls = mock_record_audit_log.call_args_list
        assert len(calls) > 0
        for i, group in enumerate(groups):
            assert calls[i].kwargs["event"].actor_user_id == self.user.id
            assert calls[i].kwargs["event"].data["issue_id"] == group.id

    @patch("sentry.utils.audit.log_service.record_audit_log")
    def test_delete_by_id(self, mock_record_audit_log: MagicMock) -> None:
        group1, group2 = self.create_n_groups_with_hashes(2, self.project)
        groups_to_deleted = [group1, group2]
        group3 = self.create_n_groups_with_hashes(1, project=self.create_project(slug="foo"))[0]

        self.login_as(user=self.user)
        # Group 3 will not be deleted because it belongs to a different project
        url = f"{self.path}?id={group1.id}&id={group2.id}&id={group3.id}"

        with self.tasks():
            response = self.client.delete(url, format="json")
            assert response.status_code == 204

        self.assert_audit_log_entry(groups_to_deleted, mock_record_audit_log)
        self.assert_groups_are_gone(groups_to_deleted)
        self.assert_groups_not_deleted([group3])

    @patch("sentry.eventstream.backend")
    def test_delete_performance_issue_by_id(self, mock_eventstream: MagicMock) -> None:
        eventstream_state = {"event_stream_state": uuid4().hex}
        mock_eventstream.start_delete_groups = Mock(return_value=eventstream_state)

        group1, group2 = self.create_groups(
            [
                (GroupStatus.RESOLVED, self.project, PerformanceSlowDBQueryGroupType.type_id),
                (GroupStatus.UNRESOLVED, self.project, PerformanceSlowDBQueryGroupType.type_id),
            ],
        )

        self.login_as(user=self.user)
        url = f"{self.path}?id={group1.id}&id={group2.id}"

        with self.tasks():
            response = self.client.delete(url, format="json")
            assert response.status_code == 204
            self.assert_groups_are_gone([group1, group2])

    def test_bulk_delete(self) -> None:
        groups_to_create = []
        for _ in range(10, 41):
            groups_to_create.append((GroupStatus.RESOLVED, self.project, None))
        groups = self.create_groups(groups_to_create)

        self.login_as(user=self.user)

        # if query is '' it defaults to is:unresolved
        url = self.path + "?query="
        response = self.client.delete(url, format="json")

        assert response.status_code == 204
        self.assert_groups_being_deleted(groups)

        # This is necessary to pretend we never called the API endpoint
        Group.objects.filter(id__in=[g.id for g in groups]).update(status=GroupStatus.UNRESOLVED)
        with self.tasks():
            response = self.client.delete(url, format="json")

        assert response.status_code == 204
        self.assert_groups_are_gone(groups)

    def test_bulk_delete_performance_issues(self) -> None:
        groups_to_create = []
        for _ in range(10, 41):
            groups_to_create.append(
                (GroupStatus.RESOLVED, self.project, PerformanceSlowDBQueryGroupType.type_id)
            )
        groups = self.create_groups(groups_to_create)

        self.login_as(user=self.user)

        # if query is '' it defaults to is:unresolved
        url = self.path + "?query="
        with self.tasks():
            response = self.client.delete(url, format="json")
            assert response.status_code == 204
            self.assert_groups_are_gone(groups)

    def test_new_event_for_pending_deletion_group_creates_new_group(self) -> None:
        """Test that after deleting a group, new events with the same fingerprint create a new group."""
        data = {
            "fingerprint": ["test-fingerprint"],
            "timestamp": timezone.now().isoformat(),
        }
        # Store an event to create a group
        event1 = self.store_event(data=data, project_id=self.project.id)
        original_group = event1.group
        assert original_group is not None
        original_group_id = original_group.id

        # First we delete the group & hashes
        self.login_as(user=self.user)
        with self.tasks():
            response = self.client.delete(f"{self.path}?id={original_group_id}", format="json")
            assert response.status_code == 204

        self.assert_groups_are_gone([original_group])

        # Since the group hash has been deleted, a new group will be created
        event2 = self.store_event(data=data, project_id=self.project.id)
        assert event1.get_primary_hash() == event2.get_primary_hash()
        # Verify a new group is created with a different ID
        new_group = event2.group
        assert new_group is not None
        assert new_group.id != original_group_id
        groups = Group.objects.all()
        assert groups.count() == 1
        assert groups.first() == new_group
