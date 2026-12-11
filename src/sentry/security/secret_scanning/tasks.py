from collections.abc import Sequence

from django.utils import timezone

from sentry.security.secret_scanning import findings
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import auth_control_tasks
from sentry.utils.iterators import chunked


def queue_findings(finding_ids: Sequence[int]) -> None:
    for batch in chunked(finding_ids, findings.TASK_BATCH_SIZE):
        process_partner_findings.delay(finding_ids=batch)


@instrumented_task(
    name="sentry.security.secret_scanning.tasks.process_partner_findings",
    namespace=auth_control_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CONTROL,
)
def process_partner_findings(finding_ids: list[int], **kwargs: object) -> None:
    findings.process_findings(finding_ids)


@instrumented_task(
    name="sentry.security.secret_scanning.tasks.requeue_stale_partner_findings",
    namespace=auth_control_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CONTROL,
)
def requeue_stale_partner_findings(**kwargs: object) -> None:
    now = timezone.now()
    stale = findings.stale_finding_ids(now)
    # A dry run checks each finding once, when it's delivered. The findings it
    # leaves pending are revoked here once the dry run ends.
    if not findings.is_dry_run():
        queue_findings(stale)
    findings.send_pending_notices(now)


@instrumented_task(
    name="sentry.security.secret_scanning.tasks.report_overdue_partner_findings",
    namespace=auth_control_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CONTROL,
)
def report_overdue_partner_findings(**kwargs: object) -> None:
    now = timezone.now()
    if not findings.is_dry_run():
        queue_findings(findings.recheck_not_found_findings(now))
    findings.report_overdue_findings(now)


@instrumented_task(
    name="sentry.security.secret_scanning.tasks.cleanup_partner_findings",
    namespace=auth_control_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CONTROL,
)
def cleanup_partner_findings(**kwargs: object) -> None:
    findings.delete_old_findings(timezone.now())
