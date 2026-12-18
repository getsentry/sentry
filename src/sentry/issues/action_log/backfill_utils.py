from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from django.db.backends.base.base import BaseDatabaseWrapper
from django.utils import timezone

from sentry.issues.action_log.types import (
    SYSTEM_ACTOR,
    FirstSeenAction,
    GroupAction,
    GroupActionActor,
    first_seen_idempotency_key,
)
from sentry.utils import json
from sentry.utils.action_log.activity_translator import (
    activity_action_idempotency_key,
    activity_to_action,
)

if TYPE_CHECKING:
    from sentry.models.activity import Activity

BACKFILL_ACTIVITY_SOURCE = "backfill:activity"
BACKFILL_FIRST_SEEN_SOURCE = "backfill:first-seen"

type ActionLogRow = list[int | str | datetime]


@dataclass(frozen=True)
class BackfillEntry:
    action: GroupAction
    actor: GroupActionActor
    source: str
    date_added: datetime
    idempotency_key: str

    def as_row(
        self, group_id: int, project_id: int, *, date_updated: datetime | None = None
    ) -> ActionLogRow:
        return [
            group_id,
            project_id,
            self.action.get_type().value,
            self.actor.actor_type.value,
            self.actor.actor_id,
            self.source,
            json.dumps(self.action.json_dict()),
            self.date_added,
            date_updated or timezone.now(),
            self.idempotency_key,
        ]


def activity_entry(activity: Activity) -> BackfillEntry | None:
    action = activity_to_action(activity)
    if action is None:
        return None
    user_id = activity.user_id
    return BackfillEntry(
        action=action,
        actor=GroupActionActor.user(user_id) if user_id is not None else SYSTEM_ACTOR,
        source=BACKFILL_ACTIVITY_SOURCE,
        date_added=activity.datetime,
        idempotency_key=activity_action_idempotency_key(activity),
    )


def first_seen_entry(group_id: int, first_seen: datetime) -> BackfillEntry:
    return BackfillEntry(
        action=FirstSeenAction(first_seen=first_seen),
        actor=SYSTEM_ACTOR,
        source=BACKFILL_FIRST_SEEN_SOURCE,
        date_added=first_seen,
        idempotency_key=first_seen_idempotency_key(group_id),
    )


def insert_action_log_rows(
    connection: BaseDatabaseWrapper, rows: Sequence[ActionLogRow]
) -> list[int]:
    """Return one group ID per inserted row, excluding idempotency conflicts."""
    if not rows:
        return []
    sql = """
        INSERT INTO sentry_groupactionlogentry
            (group_id, project_id, type, actor_type, actor_id, source, data,
             date_added, date_updated, idempotency_key)
        VALUES %s
        ON CONFLICT (group_id, idempotency_key) WHERE idempotency_key IS NOT NULL
        DO NOTHING RETURNING group_id
    """
    values = ", ".join(["(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"] * len(rows))
    params = [value for row in rows for value in row]
    with connection.cursor() as cursor:
        cursor.execute(sql % values, params)
        return [group_id for (group_id,) in cursor.fetchall()]
