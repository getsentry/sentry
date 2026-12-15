from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import call, patch

import pytest
from django.db import IntegrityError

from sentry.incidents.grouptype import MetricIssue
from sentry.issues.ignored import IGNORED_CONDITION_FIELDS
from sentry.issues.status_change import handle_status_update, infer_substatus
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphistory import GroupHistory, GroupHistoryStatus
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.types.activity import ActivityType
from sentry.types.group import GroupSubStatus


class InferSubstatusTest(TestCase):
    def test_ignore_until_escalating(self) -> None:
        assert (
            infer_substatus(
                new_status=GroupStatus.IGNORED,
                new_substatus=None,
                status_details={"untilEscalating": True},
                group_list=[],
            )
            == GroupSubStatus.UNTIL_ESCALATING
        )

    def test_ignore_condition_met(self) -> None:
        for condition in IGNORED_CONDITION_FIELDS:
            assert (
                infer_substatus(
                    new_status=GroupStatus.IGNORED,
                    new_substatus=None,
                    status_details={condition: 50},
                    group_list=[],
                )
                == GroupSubStatus.UNTIL_CONDITION_MET
            )

    def test_ignore_forever(self) -> None:
        assert (
            infer_substatus(
                new_status=GroupStatus.IGNORED,
                new_substatus=None,
                status_details={"status": "ignored"},
                group_list=[],
            )
            == GroupSubStatus.FOREVER
        )

    def test_unresolve_new_group(self) -> None:
        assert (
            infer_substatus(
                new_status=GroupStatus.UNRESOLVED,
                new_substatus=None,
                status_details={},
                group_list=[self.create_group(status=GroupStatus.IGNORED)],
            )
            == GroupSubStatus.NEW
        )

    def test_unresolve_ongoing_group(self) -> None:
        assert (
            infer_substatus(
                new_status=GroupStatus.UNRESOLVED,
                new_substatus=None,
                status_details={},
                group_list=[
                    self.create_group(first_seen=datetime.now(timezone.utc) - timedelta(days=10))
                ],
            )
            == GroupSubStatus.ONGOING
        )

    def test_unresolve_regressed_group(self) -> None:
        assert (
            infer_substatus(
                new_status=GroupStatus.UNRESOLVED,
                new_substatus=None,
                status_details={},
                group_list=[
                    self.create_group(
                        status=GroupStatus.RESOLVED,
                        first_seen=datetime.now(timezone.utc) - timedelta(days=10),
                    )
                ],
            )
            == GroupSubStatus.REGRESSED
        )


class HandleStatusChangeTest(TestCase):
    def create_issue(self, status: int, substatus: int | None = None) -> None:
        self.group = self.create_group(status=status, type=MetricIssue.type_id)
        self.group_list = [self.group]
        self.group_ids = [self.group]
        self.projects = [self.group.project]
        self.project_lookup = {self.project.id: self.project}

    @patch("sentry.signals.issue_unignored.send_robust")
    def test_unresolve_ignored_issue(self, issue_unignored: Any) -> None:
        self.create_issue(GroupStatus.IGNORED)
        handle_status_update(
            self.group_list,
            self.projects,
            self.project_lookup,
            acting_user=self.user,
            is_bulk=False,
            status_details={},
            new_status=GroupStatus.UNRESOLVED,
            new_substatus=GroupSubStatus.ONGOING,
            sender=self,
        )

        assert issue_unignored.called
        activity = Activity.objects.get(group=self.group, type=ActivityType.SET_UNRESOLVED.value)
        assert activity.data == {}

        assert GroupHistory.objects.filter(
            group=self.group, status=GroupHistoryStatus.UNRESOLVED
        ).exists()

    @patch("sentry.signals.issue_unresolved.send_robust")
    def test_unresolve_resolved_issue(self, issue_unresolved: Any) -> None:
        from sentry.models.groupopenperiod import GroupOpenPeriod

        self.create_issue(GroupStatus.RESOLVED)
        open_period = GroupOpenPeriod.objects.filter(group=self.group).first()
        assert open_period is not None
        assert open_period.date_ended is not None

        handle_status_update(
            self.group_list,
            self.projects,
            self.project_lookup,
            acting_user=self.user,
            new_status=GroupStatus.UNRESOLVED,
            new_substatus=GroupSubStatus.ONGOING,
            is_bulk=False,
            status_details={},
            sender=self,
        )

        assert issue_unresolved.called
        activity = Activity.objects.get(group=self.group, type=ActivityType.SET_UNRESOLVED.value)
        assert activity.data == {}

        assert GroupHistory.objects.filter(
            group=self.group, status=GroupHistoryStatus.UNRESOLVED
        ).exists()

        open_period.refresh_from_db()
        assert open_period is not None
        assert open_period.date_ended is None

    @patch("sentry.signals.issue_ignored.send_robust")
    def test_ignore_new_issue(self, issue_ignored: Any) -> None:
        self.create_issue(GroupStatus.UNRESOLVED)
        handle_status_update(
            self.group_list,
            self.projects,
            self.project_lookup,
            acting_user=self.user,
            new_status=GroupStatus.IGNORED,
            new_substatus=None,
            is_bulk=False,
            status_details={"ignoreDuration": 30},
            sender=self,
        )

        assert issue_ignored.called
        activity = Activity.objects.get(group=self.group, type=ActivityType.SET_IGNORED.value)
        assert activity.data.get("ignoreDuration") == 30

        assert GroupHistory.objects.filter(
            group=self.group, status=GroupHistoryStatus.IGNORED
        ).exists()

    @patch("sentry.signals.issue_ignored.send_robust")
    def test_ignore_until_escalating(self, issue_ignored: Any) -> None:
        self.create_issue(GroupStatus.UNRESOLVED)
        handle_status_update(
            self.group_list,
            self.projects,
            self.project_lookup,
            acting_user=self.user,
            new_status=GroupStatus.IGNORED,
            new_substatus=None,
            is_bulk=False,
            status_details={"ignoreUntilEscalating": True},
            sender=self,
        )

        assert issue_ignored.called
        activity = Activity.objects.get(group=self.group, type=ActivityType.SET_IGNORED.value)
        assert activity.data.get("ignoreUntilEscalating")

        assert GroupHistory.objects.filter(
            group=self.group, status=GroupHistoryStatus.IGNORED
        ).exists()

    @patch("sentry.signals.issue_ignored.send_robust")
    def test_integrity_error_for_existing_group_is_raised(self, issue_ignored: Any) -> None:
        self.create_issue(GroupStatus.UNRESOLVED)

        with (
            patch(
                "sentry.issues.status_change.Activity.objects.create", side_effect=IntegrityError
            ),
            pytest.raises(IntegrityError),
        ):
            handle_status_update(
                self.group_list,
                self.projects,
                self.project_lookup,
                acting_user=self.user,
                new_status=GroupStatus.IGNORED,
                new_substatus=GroupSubStatus.UNTIL_ESCALATING,
                is_bulk=True,
                status_details={"ignoreUntilEscalating": True},
                sender=self,
                skip_missing_groups=True,
            )

        assert not GroupHistory.objects.filter(group=self.group).exists()


class HandleStatusChangeDeletedGroupTest(TransactionTestCase):
    # `TestCase` never commits, so it would never check the deferred foreign key.

    def delete_group(self) -> Group:
        group = self.create_group(status=GroupStatus.IGNORED)
        # The caller's status transaction has committed, so the group can be deleted before
        # its Activity is written. The instance keeps its id after the delete.
        Group.objects.filter(id=group.id).delete()
        return group

    @patch("sentry.issues.status_change.metrics.incr")
    @patch("sentry.issues.status_change.kick_off_status_syncs.apply_async")
    @patch("sentry.signals.issue_unignored.send_robust")
    def test_unresolve_skips_deleted_group_when_enabled(
        self, issue_unignored: Any, kick_off_status_syncs: Any, mock_incr: Any
    ) -> None:
        group = self.delete_group()

        handle_status_update(
            [group],
            [group.project],
            {group.project_id: group.project},
            acting_user=self.user,
            new_status=GroupStatus.UNRESOLVED,
            new_substatus=GroupSubStatus.ONGOING,
            is_bulk=True,
            status_details={},
            sender=self,
            skip_missing_groups=True,
        )

        assert issue_unignored.called
        mock_incr.assert_any_call("issues.status_change.group_missing", sample_rate=1.0)
        assert not Activity.objects.filter(group_id=group.id).exists()
        assert not GroupHistory.objects.filter(group_id=group.id).exists()
        assert not kick_off_status_syncs.called

    @patch("sentry.issues.status_change.metrics.incr")
    @patch("sentry.issues.status_change.kick_off_status_syncs.apply_async")
    @patch("sentry.signals.issue_unignored.send_robust")
    def test_unresolve_fails_for_deleted_group_by_default(
        self, issue_unignored: Any, kick_off_status_syncs: Any, mock_incr: Any
    ) -> None:
        group = self.delete_group()

        with pytest.raises(IntegrityError):
            handle_status_update(
                [group],
                [group.project],
                {group.project_id: group.project},
                acting_user=self.user,
                new_status=GroupStatus.UNRESOLVED,
                new_substatus=GroupSubStatus.ONGOING,
                is_bulk=False,
                status_details={},
                sender=self,
            )

        assert (
            call("issues.status_change.group_missing", sample_rate=1.0)
            not in mock_incr.call_args_list
        )
        assert not GroupHistory.objects.filter(group_id=group.id).exists()
        assert not kick_off_status_syncs.called
