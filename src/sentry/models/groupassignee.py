from __future__ import annotations

import contextvars
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple, TypedDict

from django.conf import settings
from django.db import models, router, transaction
from django.utils import timezone

from sentry import features
from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, Model, cell_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.db.models.manager.base import BaseManager
from sentry.inbox.types import SYSTEM_ACTOR, InboxActor
from sentry.integrations.services.assignment_source import AssignmentSource
from sentry.issues.derived.features import FIRST_ASSIGNMENT_ACTION_ID
from sentry.issues.derived.framework import DerivedDataError
from sentry.issues.derived.processing import PIPELINE
from sentry.issues.derived.replay import FeatureHistoryLimitExceeded, replay_feature_from_log
from sentry.issues.derived.reporting import report_derived_data_error
from sentry.issues.derived.store import GroupDerivedDataStore
from sentry.issues.models.groupderiveddata import GroupDerivedData
from sentry.models.grouphistory import GroupHistoryStatus, record_group_history
from sentry.models.groupowner import GroupOwner
from sentry.models.groupsubscription import GroupSubscription
from sentry.notifications.types import GroupSubscriptionReason
from sentry.signals import issue_assigned, issue_unassigned
from sentry.types.activity import ActivityType
from sentry.types.actor import Actor, ActorType
from sentry.utils import metrics
from sentry.utils.safe import safe_execute

if TYPE_CHECKING:
    from sentry.models.activity import Activity
    from sentry.models.group import Group
    from sentry.models.team import Team
    from sentry.users.models.user import User
    from sentry.users.services.user import RpcUser

logger = logging.getLogger(__name__)


class NewAssignee(NamedTuple):
    id: int
    type: str


class GroupAssignmentState(TypedDict):
    """The outcome of an assignment attempt."""

    new_assignment: bool
    updated_assignment: bool


class GroupAssigneeManager(BaseManager["GroupAssignee"]):
    def get_assigned_to_data(
        self,
        assigned_to: Team | RpcUser | User,
        assignee_type: str,
        extra: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        data = {
            "assignee": str(assigned_to.id),
            "assigneeEmail": getattr(assigned_to, "email", None),
            "assigneeName": getattr(assigned_to, "name", None),
            "assigneeType": assignee_type,
        }
        if extra:
            data.update(extra)

        return data

    def get_assignee_data(self, assigned_to: Team | RpcUser | User) -> tuple[str, str, str]:
        from sentry.models.team import Team
        from sentry.users.models.user import User
        from sentry.users.services.user import RpcUser

        if isinstance(assigned_to, (User, RpcUser)):
            assignee_type = "user"
            assignee_type_attr = "user_id"
            other_type = "team"
        elif isinstance(assigned_to, Team):
            assignee_type = "team"
            assignee_type_attr = "team_id"
            other_type = "user_id"
        else:
            raise AssertionError(f"Invalid type to assign to: {type(assigned_to)}")

        return (assignee_type, assignee_type_attr, other_type)

    def remove_old_assignees(
        self,
        group: Group,
        previous_assignee: GroupAssignee | None,
        *,
        new_assignee: NewAssignee | None = None,
    ) -> None:
        from sentry.models.team import Team

        if not previous_assignee:
            return

        if previous_assignee.team:
            unassigned_user_ids = self._get_member_user_ids(previous_assignee.team)
            if new_assignee is not None and new_assignee.type == "user":
                unassigned_user_ids.discard(new_assignee.id)
            elif new_assignee is not None and new_assignee.type == "team":
                # Members of both teams are still assigned through the new team.
                new_team = Team.objects.get(id=new_assignee.id)
                unassigned_user_ids -= self._get_member_user_ids(new_team)

            GroupSubscription.objects.filter(
                group=group,
                project=group.project,
                user_id__in=unassigned_user_ids,
                reason=GroupSubscriptionReason.assigned,
            ).delete()
            logger.info(
                "groupassignee.remove",
                extra={"group_id": group.id, "team_id": previous_assignee.team.id},
            )
        else:
            # if the new assignee is a team that the old assignee (a user) is in, don't remove them
            if new_assignee is not None and new_assignee.type == "team":
                team = Team.objects.get(id=new_assignee.id)
                if previous_assignee.user_id in self._get_member_user_ids(team):
                    return

            GroupSubscription.objects.filter(
                group=group,
                project=group.project,
                user_id=previous_assignee.user_id,
                reason=GroupSubscriptionReason.assigned,
            ).delete()
            logger.info(
                "groupassignee.remove",
                extra={"group_id": group.id, "user_id": previous_assignee.user_id},
            )

    def _get_member_user_ids(self, team: Team) -> set[int]:
        return {
            user_id
            for user_id in team.member_set.values_list("user_id", flat=True)
            if user_id is not None
        }

    def _get_assigned_user_ids(self, data: Mapping[str, Any]) -> set[int]:
        from sentry.models.team import Team

        assignee_id = int(data["assignee"])
        if data.get("assigneeType") != "team":
            return {assignee_id}
        team = Team.objects.get_or_none(id=assignee_id)
        return self._get_member_user_ids(team) if team is not None else set()

    def get_already_assigned_user_ids(self, activity: Activity) -> set[int]:
        """
        For an assignment to a team, the members of the team who were already assigned the issue
        through its previous assignee, and so were already notified about it.
        """
        from sentry.models.activity import Activity

        data = activity.data or {}
        if activity.type != ActivityType.ASSIGNED.value or data.get("assigneeType") != "team":
            return set()

        # By the time the notifications go out the GroupAssignee row holds the new assignee, so
        # the previous assignee comes from the issue's assignment history.
        previous = (
            Activity.objects.filter(
                group_id=activity.group_id,
                type__in=[ActivityType.ASSIGNED.value, ActivityType.UNASSIGNED.value],
                id__lt=activity.id,
            )
            .order_by("-id")
            .first()
        )
        if previous is None or previous.type != ActivityType.ASSIGNED.value:
            return set()
        return self._get_assigned_user_ids(previous.data) & self._get_assigned_user_ids(data)

    def assign(
        self,
        group: Group,
        assigned_to: Team | RpcUser | User,
        acting_user: RpcUser | User | None = None,
        create_only: bool = False,
        extra: dict[str, str] | None = None,
        force_autoassign: bool = False,
        assignment_source: AssignmentSource | None = None,
    ) -> GroupAssignmentState:
        from sentry.inbox.issue import ISSUE_TEAM_ASSIGNED, ISSUE_USER_ASSIGNED, IssueAssignedData
        from sentry.integrations.utils.sync import sync_group_assignee_outbound
        from sentry.models.activity import Activity, ActivityIntegration
        from sentry.models.groupsubscription import GroupSubscription
        from sentry.notifications.platform.inbox import create_inbox_items
        from sentry.users.models.user import User as UserModel
        from sentry.users.services.user import RpcUser

        if isinstance(assigned_to, (UserModel, RpcUser)) and assigned_to.is_active is False:
            return {"new_assignment": False, "updated_assignment": False}

        is_first_assignment = False
        if features.has(
            "organizations:issue-summary-on-first-assignment", group.project.organization
        ):
            derived = GroupDerivedData.objects.get_or_none(group_id=group.id)
            try:
                if derived is None or derived.pipeline_hash != PIPELINE.pipeline_hash:
                    is_first_assignment = (
                        replay_feature_from_log(group.id, PIPELINE, FIRST_ASSIGNMENT_ACTION_ID)
                        is None
                    )
                else:
                    state = GroupDerivedDataStore.load(PIPELINE, derived)
                    is_first_assignment = state[FIRST_ASSIGNMENT_ACTION_ID] is None
            except FeatureHistoryLimitExceeded:
                is_first_assignment = False
            except DerivedDataError as error:
                report_derived_data_error(
                    error,
                    derived=derived,
                    group_id=group.id,
                    operation="assign",
                    pipeline_hash=PIPELINE.pipeline_hash,
                )
                # An optional summary must not prevent assignment or be sent twice.
                is_first_assignment = False

        GroupSubscription.objects.subscribe_actor(
            group=group, actor=assigned_to, reason=GroupSubscriptionReason.assigned
        )

        assigned_to_id = assigned_to.id
        assignee_type, assignee_type_attr, other_type = self.get_assignee_data(assigned_to)

        now = timezone.now()
        assignee, created = self.get_or_create(
            group=group,
            defaults={
                "project": group.project,
                assignee_type_attr: assigned_to_id,
                "date_added": now,
            },
        )
        if not created:
            affected = not create_only and (
                self.filter(group=group)
                .exclude(**{assignee_type_attr: assigned_to_id})
                .update(**{assignee_type_attr: assigned_to_id, other_type: None, "date_added": now})
                or force_autoassign
            )
        else:
            affected = True

        if affected:
            assignment_context = contextvars.copy_context()
            transaction.on_commit(
                lambda: assignment_context.run(
                    issue_assigned.send_robust,
                    project=group.project,
                    group=group,
                    user=acting_user,
                    is_first_assignment=is_first_assignment,
                    sender=self.__class__,
                ),
                router.db_for_write(GroupAssignee),
            )
            data = self.get_assigned_to_data(assigned_to, assignee_type, extra)

            activity = Activity.objects.create_group_activity(
                group,
                ActivityType.ASSIGNED,
                user=acting_user,
                data=data,
            )
            integration = extra.get("integration") if extra is not None else None
            try:
                inbox_assignment_source = (
                    ActivityIntegration(integration) if integration is not None else None
                )
            except ValueError:
                logger.exception("groupassignee.inbox.invalid_integration")
            else:
                is_team = assignee_type == "team"
                safe_execute(
                    create_inbox_items,
                    event_type=ISSUE_TEAM_ASSIGNED if is_team else ISSUE_USER_ASSIGNED,
                    subject=group,
                    data=IssueAssignedData(
                        assignment_source=inbox_assignment_source,
                        activity_id=activity.id,
                    ),
                    user_ids=[] if is_team else [assigned_to.id],
                    team_ids=[assigned_to.id] if is_team else [],
                    exclude_user_ids=self.get_already_assigned_user_ids(activity),
                    actor=InboxActor.user(acting_user.id)
                    if acting_user is not None
                    else SYSTEM_ACTOR,
                )
            record_group_history(group, GroupHistoryStatus.ASSIGNED, actor=acting_user)

            GroupOwner.invalidate_assignee_exists_cache(group.id)

            metrics.incr("group.assignee.change", instance="assigned", skip_internal=True)
            # sync Sentry assignee to external issues
            if assignee_type == "user" and features.has(
                "organizations:integrations-issue-sync", group.organization, actor=acting_user
            ):
                sync_group_assignee_outbound(
                    group, assigned_to.id, assign=True, assignment_source=assignment_source
                )

            if not created:  # aka re-assignment
                self.remove_old_assignees(
                    group, assignee, new_assignee=NewAssignee(id=assigned_to_id, type=assignee_type)
                )

        return {"new_assignment": created, "updated_assignment": bool(not created and affected)}

    def deassign(
        self,
        group: Group,
        # XXX: Some callers do not pass an acting user but we should make it mandatory
        acting_user: User | RpcUser | None = None,
        assignment_source: AssignmentSource | None = None,
    ) -> None:
        from sentry.integrations.utils.sync import sync_group_assignee_outbound
        from sentry.models.activity import Activity
        from sentry.models.projectownership import ProjectOwnership

        try:
            previous_groupassignee = self.get(group=group)
        except GroupAssignee.DoesNotExist:
            previous_groupassignee = None

        affected = self.filter(group=group)[:1].count()
        self.filter(group=group).delete()

        if affected > 0:
            Activity.objects.create_group_activity(group, ActivityType.UNASSIGNED, user=acting_user)

            record_group_history(group, GroupHistoryStatus.UNASSIGNED, actor=acting_user)

            # Clear ownership cache for the deassigned group
            ownership = ProjectOwnership.get_ownership_cached(group.project.id)
            if not ownership:
                ownership = ProjectOwnership(project_id=group.project.id)
            GroupOwner.invalidate_assignee_exists_cache(group.id)
            GroupOwner.invalidate_debounce_issue_owners_evaluation_cache(group.id)

            metrics.incr("group.assignee.change", instance="deassigned", skip_internal=True)
            # sync Sentry assignee to external issues
            if features.has(
                "organizations:integrations-issue-sync", group.organization, actor=acting_user
            ):
                sync_group_assignee_outbound(
                    group, None, assign=False, assignment_source=assignment_source
                )

            # Deferred for the same reasons `assign` defers `issue_assigned`: the receiver
            # publishes a snapshot, which must not happen for a transaction that may still
            # roll back, nor while a caller holds row locks.
            transaction.on_commit(
                lambda: issue_unassigned.send_robust(
                    project=group.project, group=group, user=acting_user, sender=self.__class__
                ),
                router.db_for_write(GroupAssignee),
            )
            self.remove_old_assignees(group, previous_groupassignee)


@cell_silo_model
class GroupAssignee(Model):
    """
    Identifies an assignment relationship between a user/team and an
    aggregated event (Group).
    """

    __relocation_scope__ = RelocationScope.Excluded

    objects: ClassVar[GroupAssigneeManager] = GroupAssigneeManager()

    project = FlexibleForeignKey("sentry.Project", related_name="assignee_set")
    group = FlexibleForeignKey("sentry.Group", related_name="assignee_set", unique=True)
    user_id = HybridCloudForeignKey(settings.AUTH_USER_MODEL, on_delete="CASCADE", null=True)
    team = FlexibleForeignKey("sentry.Team", related_name="sentry_assignee_set", null=True)
    date_added = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_groupasignee"
        unique_together = [("project", "group")]

    __repr__ = sane_repr("group_id", "user_id", "team_id")

    def save(self, *args: Any, **kwargs: Any) -> None:
        assert not (self.user_id is not None and self.team_id is not None) and not (
            self.user_id is None and self.team_id is None
        ), "Must have Team or User, not both"
        super().save(*args, **kwargs)

    def assigned_actor(self) -> Actor:
        if self.user_id is not None:
            return Actor(
                id=self.user_id,
                actor_type=ActorType.USER,
            )
        if self.team_id is not None:
            return Actor(id=self.team_id, actor_type=ActorType.TEAM)

        raise NotImplementedError("Unknown Assignee")
