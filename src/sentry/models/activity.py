from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar

from django.conf import settings
from django.db import models, router, transaction
from django.db.models import F, QuerySet
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedPositiveIntegerField,
    FlexibleForeignKey,
    Model,
    cell_silo_model,
    sane_repr,
)
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.db.models.fields.jsonfield import LegacyTextJSONField
from sentry.db.models.manager.base import BaseManager
from sentry.integrations.types import IntegrationProviderSlug
from sentry.issues.action_log import publish_action_from_context, publish_actions_from_context_bulk
from sentry.issues.grouptype import get_group_type_by_type_id
from sentry.tasks import activity
from sentry.types.activity import (
    CHOICES,
    HIDDEN_ACTIVITY_TYPES,
    STATUS_CHANGE_ACTIVITY_TYPES,
    ActivityType,
)
from sentry.types.group import PriorityLevel
from sentry.utils.action_log.activity_translator import (
    activity_action_idempotency_key,
    activity_to_action,
)
from sentry.utils.env import in_test_environment
from sentry.utils.safe import safe_execute
from sentry.workflow_engine.handlers.registry import invoke_workflow_activity_handlers
from sentry.workflow_engine.types import DetectorId

if TYPE_CHECKING:
    from sentry.models.group import Group
    from sentry.users.models.user import User
    from sentry.users.services.user import RpcUser


_default_logger = logging.getLogger(__name__)


class ActivityManager(BaseManager["Activity"]):
    def get_recent_unresolved_activities(
        self, project_id: int, cutoff: datetime
    ) -> QuerySet[Activity]:
        """Any SET_UNRESOLVED grants another auto-resolution interval, including snooze expiry."""
        return self.filter(
            project_id=project_id,
            datetime__gt=cutoff,
            type=ActivityType.SET_UNRESOLVED.value,
        )

    def get_activities_for_group(self, group: Group, num: int) -> Sequence[Activity]:
        activities = []
        # Internal-signal activities (e.g. SMART_ASSIGNMENT_COMPLETED) exist only to drive
        # workflow handlers; they have no frontend rendering and must be kept out of the feed.
        activity_qs = (
            self.filter(group=group)
            .exclude(type__in=[t.value for t in HIDDEN_ACTIVITY_TYPES])
            .order_by("-datetime")
        )

        initial_priority_value = group.get_event_metadata().get("initial_priority")
        initial_priority = (
            PriorityLevel(initial_priority_value).to_str() if initial_priority_value else None
        )

        prev_sig = None
        sig = None
        # we select excess so we can filter dupes
        for item in activity_qs[: num * 2]:
            prev_sig = sig
            sig = (item.type, item.ident, item.user_id, item.data)

            if item.type == ActivityType.NOTE.value:
                activities.append(item)
                continue

            if sig != prev_sig:
                activities.append(item)

        activities.append(
            Activity(
                id=0,
                project=group.project,
                group=group,
                type=ActivityType.FIRST_SEEN.value,
                data={"priority": initial_priority},
                datetime=group.first_seen,
            )
        )

        return activities[:num]

    def create_group_activity(
        self,
        group: Group,
        type: ActivityType,
        user: User | RpcUser | None = None,
        user_id: int | None = None,
        data: Mapping[str, Any] | None = None,
        send_notification: bool = True,
        datetime: datetime | None = None,
        detector_id: DetectorId | None = None,
        ident: str | int | None = None,
    ) -> Activity:
        if user:
            user_id = user.id
        activity_args = {
            "project_id": group.project_id,
            "group": group,
            "type": type.value,
            "data": data,
        }
        if user_id is not None:
            activity_args["user_id"] = user_id
        if datetime is not None:
            activity_args["datetime"] = datetime
        if ident is not None:
            activity_args["ident"] = ident
        activity = self.create(**activity_args)

        if send_notification:
            activity.send_notification()

        invoke_workflow_activity_handlers(group, activity, detector_id)

        return activity

    def create_without_group_action(self, **kwargs: Any) -> Activity:
        return super().create(**kwargs)

    def create(self, **kwargs: Any) -> Activity:
        activity: Activity = super().create(**kwargs)

        group_id = kwargs.get("group_id")
        if group_id is None:
            group = kwargs.get("group")
            if group is not None:
                group_id = group.id

        if group_id is not None:
            # These callers commit the activity and its audit record together.
            # Propagate publishing errors so the enclosing transaction rolls back.
            require_action = activity.type in (
                ActivityType.NOTE.value,
                ActivityType.SET_RESOLVED_BY_AGE.value,
            )
            try:
                group_action = activity_to_action(activity)
                if group_action is None and require_action:
                    raise ValueError("Could not translate activity to an audit event")
                if group_action is not None:
                    publish_action_from_context(
                        group_action,
                        group_id=group_id,
                        project=activity.project,
                        idempotency_key=activity_action_idempotency_key(activity),
                    )
            except Exception:
                _default_logger.info("Failed to translate activity %d to GALE", activity.id)
                if require_action or in_test_environment():
                    raise

        return activity

    def bulk_create(self, *args: Any) -> list[Activity]:
        activities: list[Activity] = super().bulk_create(*args)

        try:
            actions_with_activities = [
                (activity_to_action(activity), activity) for activity in activities
            ]
            group_actions = [
                # This loads the group just to fetch the ID, which isn't ideal... but we need the
                # group ID for each activity, which can be different. No real way around it.
                # Thankfully, this function is rarely-used (and isn't in any perf-sensitive paths)
                (aa[0], aa[1].project, aa[1].group.id, activity_action_idempotency_key(aa[1]))
                for aa in actions_with_activities
                if aa[0] is not None and aa[1].group is not None
            ]
            publish_actions_from_context_bulk(
                group_actions,
            )

        except Exception:
            _default_logger.info(
                "Failed to translate activities %s to GALE",
                ", ".join([str(a.id) for a in activities]),
            )
            if in_test_environment():
                raise

        return activities


@cell_silo_model
class Activity(Model):
    __relocation_scope__ = RelocationScope.Excluded

    project = FlexibleForeignKey("sentry.Project")
    group = FlexibleForeignKey("sentry.Group", null=True)
    # index on (type, ident)
    type: models.Field[int | ActivityType, int] = BoundedPositiveIntegerField(choices=CHOICES)
    ident = models.CharField(max_length=64, null=True)
    # if the user is not set, it's assumed to be the system
    user_id = HybridCloudForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete="SET_NULL")
    datetime = models.DateTimeField(default=timezone.now)
    data = LegacyTextJSONField(default=dict, null=True)

    objects: ClassVar[ActivityManager] = ActivityManager()

    class Meta:
        app_label = "sentry"
        db_table = "sentry_activity"
        indexes = (
            models.Index(fields=("project", "datetime")),
            models.Index(fields=("project", "type")),
        )

    __repr__ = sane_repr("project_id", "group_id", "event_id", "user_id", "type", "ident")

    @staticmethod
    def get_version_ident(version: str | None) -> str:
        return (version or "")[:64]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        from sentry.models.release import Release

        # XXX(dcramer): fix for bad data
        if self.type in (ActivityType.RELEASE.value, ActivityType.DEPLOY.value) and isinstance(
            self.data["version"], Release
        ):
            self.data["version"] = self.data["version"].version
        if self.type == ActivityType.ASSIGNED.value:
            self.data["assignee"] = str(self.data["assignee"])

    def save(self, *args: Any, **kwargs: Any) -> None:
        created = bool(not self.id)

        super().save(*args, **kwargs)

        # The receiver for the post_save signal was not working in production, so just execute directly and safely
        try:
            from sentry.integrations.slack.tasks.send_notifications_on_activity import (
                activity_created_receiver,
            )

            activity_created_receiver(self, created)
        except Exception as err:
            _default_logger.info(
                "there was an error trying to kick off activity receiver",
                exc_info=err,
                extra={
                    "activity_id": self.id,
                },
            )
            pass

        if not created:
            return

        # HACK: support Group.num_comments
        if self.type == ActivityType.NOTE.value and self.group is not None:
            self.group.update(num_comments=F("num_comments") + 1)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        result = super().delete(*args, **kwargs)

        # HACK: support Group.num_comments
        if self.type == ActivityType.NOTE.value and self.group is not None:
            self.group.update(num_comments=F("num_comments") - 1)

        return result

    def send_notification(self) -> None:
        if self.group:
            group_type = get_group_type_by_type_id(self.group.type)
            has_status_change_notifications = group_type.enable_status_change_workflow_notifications
            has_workflow_notifications = group_type.enable_workflow_notifications
            is_status_change = self.type in {
                activity.value for activity in STATUS_CHANGE_ACTIVITY_TYPES
            }

            # Skip sending the activity notification if the group type does not
            # support status change workflow notifications
            if (
                is_status_change
                and not has_status_change_notifications
                or not has_workflow_notifications
            ):
                return

        if self.type == ActivityType.NOTE.value:
            transaction.on_commit(
                partial(safe_execute, activity.send_activity_notifications.delay, self.id),
                using=router.db_for_write(Activity),
            )
        else:
            activity.send_activity_notifications.delay(self.id)


class ActivityIntegration(StrEnum):
    """Used in the Activity data column to define an acting integration"""

    CODEOWNERS = "codeowners"
    PROJECT_OWNERSHIP = "projectOwnership"
    SLACK = IntegrationProviderSlug.SLACK.value
    MSTEAMS = IntegrationProviderSlug.MSTEAMS.value
    DISCORD = IntegrationProviderSlug.DISCORD.value
    SUSPECT_COMMITTER = "suspectCommitter"
    SEER_SUGGESTED = "seerSuggested"
