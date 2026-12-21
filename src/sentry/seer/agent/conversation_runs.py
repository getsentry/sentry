import hashlib

from django.db import connections, router, transaction
from django.db.models import QuerySet
from django.utils import timezone

from sentry.models.organization import Organization
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.viewer_context import get_viewer_context

RUN_TYPE_BY_AGENT = {
    "chat": SeerRunType.EXPLORER,
    "assisted_query": SeerRunType.ASSISTED_QUERY,
}


def legacy_runs(organization: Organization) -> QuerySet[SeerRun]:
    # Pending and failed harness creates have no conversation ID yet.
    return SeerRun.objects.filter(organization=organization, conversation_id__isnull=True).exclude(
        extras__has_key="harness_create_key"
    )


def reserve_conversation_run(
    *, organization: Organization, user_id: int | None, agent: str, idempotency_key: str
) -> SeerRun | None:
    run_type = RUN_TYPE_BY_AGENT.get(agent)
    viewer = get_viewer_context()
    if run_type is None or viewer is None:
        return None

    # Match Seer's create retry scope. Keep the caller's raw key out of the mirror.
    actor = viewer.actor
    scope = f"seer:conversation:{organization.id}:{agent}:{actor.type.value}:{actor.actor_id}"
    key = hashlib.blake2b(f"{scope}:{idempotency_key}".encode(), digest_size=16).digest()
    marker = {"harness_create_key": key.hex()}

    using = router.db_for_write(SeerRun)
    with transaction.atomic(using=using):
        # There is no row to lock on the first attempt. Serialize matching creates only
        # through the lookup and insert, releasing the lock before the HTTP request.
        with connections[using].cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s)", [int.from_bytes(key[:8], "big", signed=True)]
            )

        run, _ = SeerRun.objects.get_or_create(
            organization=organization,
            user_id=user_id,
            type=run_type,
            extras__contains=marker,
            defaults={
                "extras": marker,
                "last_triggered_at": timezone.now,
            },
        )
        if run.mirror_status == SeerRunMirrorStatus.FAILED:
            SeerRun.objects.filter(
                organization=organization, id=run.id, mirror_status=SeerRunMirrorStatus.FAILED
            ).update(mirror_status=SeerRunMirrorStatus.PENDING)
            run.refresh_from_db()
        return run


def finish_conversation_run(run: SeerRun, conversation_id: str | None) -> None:
    # A late error from a concurrent request must never overwrite a successful create.
    if run.conversation_id is not None:
        return
    pending = SeerRun.objects.filter(
        organization_id=run.organization_id, id=run.id, conversation_id__isnull=True
    )
    if conversation_id is None:
        pending.update(mirror_status=SeerRunMirrorStatus.FAILED)
    else:
        pending.update(conversation_id=conversation_id, mirror_status=SeerRunMirrorStatus.LIVE)
