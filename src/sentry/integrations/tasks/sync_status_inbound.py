import logging
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

import sentry_sdk
from django.db.models import Q
from django.utils import timezone as django_timezone
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry import analytics, features, options
from sentry.analytics.events.issue_resolved import IssueResolvedEvent
from sentry.api.helpers.group_index.update import get_current_release_version_of_group
from sentry.constants import ObjectStatus
from sentry.integrations.errors import OrganizationIntegrationNotFound
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.project_management.metrics import (
    InboundStatusSyncFailureReason,
    InboundStatusSyncHaltReason,
    ProjectManagementActionType,
    ProjectManagementEvent,
)
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import EventLifecycleOutcome
from sentry.integrations.utils.status_sync import (
    INTEGRATION_PROVIDER_KEY,
    is_stale_status_event,
    parse_provider_event_time,
)
from sentry.issues.action_log import SYSTEM_ACTOR, action_context_scope
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.groupresolution import GroupResolution
from sentry.models.organization import Organization
from sentry.models.release import Release, ReleaseStatus, follows_semver_versioning_scheme
from sentry.signals import issue_resolved, issue_unresolved
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task, track_group_async_operation
from sentry.taskworker.namespaces import integrations_tasks
from sentry.types.activity import ActivityType
from sentry.types.group import GroupSubStatus
from sentry.utils import metrics

logger = logging.getLogger(__name__)


ResolutionParams = dict[str, Any]
SYNC_STATUS_INBOUND_RETRY_TIMES = 5


class MissingProviderContext(ValueError):
    """The task payload carries no integration provider, so it has no matching `started`."""


def _is_final_attempt() -> bool:
    current = current_task()
    return current is None or not current.retries_remaining


def get_resolutions_and_activity_data_for_groups(
    affected_groups: Iterable[Group],
    resolution_strategy: str | None,
    activity_data: dict[str, object],
    organization_id: int,
) -> tuple[dict[int, ResolutionParams], ActivityType, dict[str, object]]:
    activity_data = activity_data.copy()
    resolutions_by_group_id: dict[int, ResolutionParams] = {}
    activity_type = ActivityType.SET_RESOLVED
    # If the resolution strategy is set to resolve in the next release or current release
    if resolution_strategy in [
        "resolve_next_release",
        "resolve_current_release",
    ]:
        all_project_ids = list({group.project_id for group in affected_groups})
        has_releases_for_each_project = all(
            Release.objects.filter(
                projects=project_id, organization_id=organization_id, status=ReleaseStatus.OPEN
            ).exists()
            for project_id in all_project_ids
        )
        logging_params = {
            "has_releases_for_each_project": has_releases_for_each_project,
            "resolution_strategy": resolution_strategy,
            "organization_id": organization_id,
        }
        logger.info(
            "get_resolutions_and_activity_data_for_groups.has_releases_for_each_project",
            extra=logging_params,
        )
        if has_releases_for_each_project:
            # found a release, we can proceed with non-dfeault resolutions
            if resolution_strategy == "resolve_next_release":
                activity_type = ActivityType.SET_RESOLVED_IN_RELEASE
                activity_data["inNextRelease"] = True
            elif resolution_strategy == "resolve_current_release":
                activity_type = ActivityType.SET_RESOLVED_IN_RELEASE

            for group in affected_groups:
                local_logging_params = logging_params.copy()
                # update the resolutions
                # probably should be done within a single transaction with the status but this is fine for now
                # note this logic is ported from src/sentry/api/helpers/group_index/update.py
                # find the latest release by date for the project
                last_release_by_date = (
                    Release.objects.filter(
                        projects=group.project,
                        organization_id=organization_id,
                        status=ReleaseStatus.OPEN,
                    )
                    .extra(select={"sort": "COALESCE(date_released, date_added)"})
                    .order_by("-sort")
                    .first()
                )
                # Check if semver versioning scheme is followed
                follows_semver = follows_semver_versioning_scheme(
                    org_id=organization_id,
                    project_id=group.project.id,
                    release_version=last_release_by_date.version if last_release_by_date else None,
                )

                local_logging_params.update(
                    {
                        "group_id": group.id,
                        "last_release_by_date": (
                            last_release_by_date.version if last_release_by_date else None
                        ),
                        "follows_semver": follows_semver,
                    }
                )
                logger.info(
                    "get_resolutions_and_activity_data_for_groups.last_release_by_date",
                    extra=local_logging_params,
                )

                resolution_params = {
                    "status": GroupResolution.Status.resolved,
                    "release": last_release_by_date,  # Is this the right release?
                    "type": (
                        GroupResolution.Type.in_next_release
                        if resolution_strategy == "resolve_next_release"
                        else GroupResolution.Type.in_release
                    ),
                }

                if resolution_strategy == "resolve_next_release":
                    # get the current release version of the group if we are resolving in the next release
                    current_release_version = get_current_release_version_of_group(
                        group=group, follows_semver=follows_semver
                    )

                    resolution_params["current_release_version"] = current_release_version
                    # if semver, set current_release_version in activity_data
                    if follows_semver:
                        activity_data.update({"current_release_version": current_release_version})
                    else:
                        try:
                            current_release_obj = Release.objects.get(
                                version=current_release_version,
                                organization_id=organization_id,
                            )

                            # If we already know the `next` release in date based ordering
                            # when clicking on `resolvedInNextRelease` because it is already
                            # been released, there is no point in setting GroupResolution to
                            # be of type in_next_release but rather in_release would suffice

                            resolved_in_release = Release.objects.get_next_release(
                                group.project,
                                current_release_obj,
                                use_finalized_order=features.has(
                                    "organizations:release-resolution-finalized-order",
                                    group.project.organization,
                                ),
                            )
                            resolution_params.update({"release": resolved_in_release})
                            activity_data.update({"version": resolved_in_release.version})
                            local_logging_params.update(
                                {"resolved_in_release": resolved_in_release.version}
                            )
                            logger.info(
                                "get_resolutions_and_activity_data_for_groups.resolved_in_release",
                                extra=local_logging_params,
                            )
                        except Release.DoesNotExist:
                            # If it gets here, it means we don't know the upcoming
                            # release yet because it does not exist, and so we should
                            # fall back to our current model. It stays pending until
                            # `clear_expired_resolutions` runs for that release.
                            resolution_params["status"] = GroupResolution.Status.pending
                            logger.info(
                                "get_resolutions_and_activity_data_for_groups.next_release_not_found",
                                extra=local_logging_params,
                            )

                resolutions_by_group_id[group.id] = resolution_params

    return resolutions_by_group_id, activity_type, activity_data


def _record_provider_event_time(
    external_issue: ExternalIssue | None, event_time: datetime | None
) -> None:
    """
    Advance the issue's watermark, so anything the provider generated earlier is stale.

    Conditional rather than a plain write: concurrent deliveries both read the pre-existing
    watermark, and letting the older one land last would move it backwards.
    """
    if external_issue is None or event_time is None:
        return

    ExternalIssue.objects.filter(id=external_issue.id).filter(
        Q(provider_status_updated_at__isnull=True) | Q(provider_status_updated_at__lt=event_time)
    ).update(provider_status_updated_at=event_time)


def group_was_recently_resolved(group: Group) -> bool:
    """
    Check if the group was resolved in the last 3 minutes
    """
    if group.status != GroupStatus.RESOLVED:
        return False

    try:
        group_resolution = GroupResolution.objects.get(group=group)
        return group_resolution.datetime > django_timezone.now() - timedelta(minutes=3)
    except GroupResolution.DoesNotExist:
        return False


class _InboundStatusSyncLifecycle:
    def __init__(
        self,
        event: ProjectManagementEvent,
        *,
        integration_id: int,
        organization_id: int,
        issue_key: str,
    ) -> None:
        self.event = event
        self.failure_reason = InboundStatusSyncFailureReason.PROCESSING_FAILED
        self.log_context = {
            "integration_id": integration_id,
            "organization_id": organization_id,
            "issue_key": issue_key,
        }

    def record_halt(self, reason: InboundStatusSyncHaltReason) -> None:
        self.event.record_outcome(
            EventLifecycleOutcome.HALTED,
            outcome_reason=reason,
            extra=self.log_context,
        )

    def record_success(self) -> None:
        self.event.record_outcome(
            EventLifecycleOutcome.SUCCESS,
            extra=self.log_context,
        )

    def record_final_failure(self, error: BaseException) -> None:
        if _is_final_attempt():
            self.event.record_outcome(
                EventLifecycleOutcome.FAILURE,
                outcome_reason=self.failure_reason,
                extra={**self.log_context, "exception_summary": repr(error)},
            )


def _sync_status_inbound(
    integration_id: int,
    organization_id: int,
    issue_key: str,
    data: Mapping[str, Any],
    lifecycle: _InboundStatusSyncLifecycle,
) -> None:
    from sentry.integrations.mixins import ResolveSyncAction

    integration = integration_service.get_integration(
        integration_id=integration_id,
        using_replica=options.get("integration_service.get_integration.using_replica"),
    )
    if integration is None:
        lifecycle.record_halt(InboundStatusSyncHaltReason.INTEGRATION_MISSING)
        return

    if integration.status != ObjectStatus.ACTIVE:
        lifecycle.record_halt(InboundStatusSyncHaltReason.INTEGRATION_INACTIVE)
        return

    try:
        organization = Organization.objects.get(id=organization_id)
    except Organization.DoesNotExist:
        lifecycle.record_halt(InboundStatusSyncHaltReason.ORGANIZATION_MISSING)
        return

    installation = integration.get_installation(organization_id=organization_id)
    if not hasattr(installation, "get_resolve_sync_action"):
        lifecycle.record_halt(InboundStatusSyncHaltReason.UNSUPPORTED_INSTALLATION)
        return
    try:
        org_integration = installation.org_integration
    except OrganizationIntegrationNotFound:
        # The organization uninstalled the integration after this sync was queued.
        logger.info(
            "sync_status_inbound.organization_integration_missing",
            extra={"integration_id": integration_id, "organization_id": organization_id},
        )
        lifecycle.record_halt(InboundStatusSyncHaltReason.ORGANIZATION_INTEGRATION_MISSING)
        return

    affected_groups = list(
        Group.objects.get_groups_by_external_issue(
            integration=integration, organizations=[organization], external_issue_key=issue_key
        )
    )
    if not affected_groups:
        lifecycle.record_halt(InboundStatusSyncHaltReason.NO_LINKED_GROUPS)
        return

    # Webhook delivery is not ordered, and every provider hands us a delta ("closed",
    # "reopened", a from/to state pair) rather than a snapshot, so a delivery that lands
    # late writes an old status over a newer one.
    external_issue = ExternalIssue.objects.get_or_none(
        organization_id=organization_id, integration_id=integration_id, key=issue_key
    )
    event_time = parse_provider_event_time(data)
    if external_issue is not None and is_stale_status_event(
        external_issue.provider_status_updated_at, event_time
    ):
        metrics.incr(
            "integrations.sync_status_inbound.stale_event",
            tags={"provider": integration.provider},
        )
        logger.info(
            "sync_status_inbound.stale_event",
            extra={
                "integration_id": integration_id,
                "organization_id": organization_id,
                "issue_key": issue_key,
                "event_time": event_time,
                "last_event_time": external_issue.provider_status_updated_at,
            },
        )
        lifecycle.record_halt(InboundStatusSyncHaltReason.STALE_EVENT)
        return

    config = org_integration.config
    lifecycle.failure_reason = InboundStatusSyncFailureReason.ACTION_LOOKUP_FAILED
    try:
        # This makes an API call.
        action = installation.get_resolve_sync_action(data)
    except Exception:
        logger.warning(
            "sync_status_inbound.get_resolve_sync_action_failed",
            exc_info=True,
            extra={"integration_id": integration_id, "organization_id": organization_id},
        )
        raise
    lifecycle.failure_reason = InboundStatusSyncFailureReason.PROCESSING_FAILED

    provider = installation.model.get_provider()
    activity_data = {
        "provider": provider.name,
        "provider_key": provider.key,
        "integration_id": integration_id,
    }

    if action == ResolveSyncAction.RESOLVE:
        # Check if the group was recently resolved and we should skip the request
        # Avoid resolving the group in-app and then re-resolving via the integration webhook
        # which would override the in-app resolution
        resolvable_groups = []
        for group in affected_groups:
            if (
                group.issue_type.enable_user_resolution
                and group.status == GroupStatus.UNRESOLVED
                and not group_was_recently_resolved(group)
            ):
                resolvable_groups.append(group)

        if resolvable_groups:
            (
                resolutions_by_group_id,
                activity_type,
                activity_data,
            ) = get_resolutions_and_activity_data_for_groups(
                resolvable_groups, config.get("resolution_strategy"), activity_data, organization_id
            )
            with action_context_scope(source=provider.key, actor=SYSTEM_ACTOR):
                Group.objects.update_group_status(
                    groups=resolvable_groups,
                    status=GroupStatus.RESOLVED,
                    substatus=None,
                    activity_type=activity_type,
                    activity_data=activity_data,
                )
            # after we update the group, update the resolutions
            for group in resolvable_groups:
                resolution_params = resolutions_by_group_id.get(group.id)
                if resolution_params:
                    resolution, created = GroupResolution.objects.get_or_create(
                        group=group, defaults=resolution_params
                    )
                    if not created:
                        resolution.update(datetime=django_timezone.now(), **resolution_params)

                    # Link the activity to the resolution so regressions and
                    # `clear_expired_resolutions` can find it. The resolution may be reused, since
                    # an inbound unresolve keeps it.
                    latest_resolution_activity = (
                        Activity.objects.filter(group=group, type=activity_type.value)
                        .order_by("-datetime")
                        .first()
                    )
                    if latest_resolution_activity and not latest_resolution_activity.ident:
                        latest_resolution_activity.update(ident=resolution.id)

                issue_resolved.send_robust(
                    organization_id=organization_id,
                    user=None,
                    group=group,
                    project=group.project,
                    resolution_type=provider.key,
                    commit_id=None,
                    sender=f"resolved_with_{provider.key}",
                )
                try:
                    analytics.record(
                        IssueResolvedEvent(
                            project_id=group.project.id,
                            default_user_id="Sentry Jira",
                            organization_id=organization_id,
                            group_id=group.id,
                            resolution_type="with_third_party_app",
                            provider=provider.key,
                            issue_type=group.issue_type.slug,
                            issue_category=group.issue_category.name.lower(),
                        )
                    )
                except Exception as e:
                    sentry_sdk.capture_exception(e)

    elif action == ResolveSyncAction.UNRESOLVE:
        # Narrow to the groups this event actually changes, so the signal below does not
        # announce an unresolve that never happened.
        unresolvable_groups = [
            group
            for group in affected_groups
            if not (
                group.status == GroupStatus.UNRESOLVED and group.substatus == GroupSubStatus.ONGOING
            )
            and (group.status != GroupStatus.RESOLVED or group.issue_type.enable_user_resolution)
        ]

        if unresolvable_groups:
            with action_context_scope(source=provider.key, actor=SYSTEM_ACTOR):
                Group.objects.update_group_status(
                    groups=unresolvable_groups,
                    status=GroupStatus.UNRESOLVED,
                    substatus=GroupSubStatus.ONGOING,
                    activity_type=ActivityType.SET_UNRESOLVED,
                    activity_data=activity_data,
                )

            for group in unresolvable_groups:
                issue_unresolved.send_robust(
                    project=group.project,
                    user=None,
                    group=group,
                    transition_type=provider.key,
                    sender=f"unresolved_with_{provider.key}",
                )

    # Reached only once the event has processed to completion, so a retry after a transient
    # failure isn't blocked by a watermark its own failed attempt wrote.
    #
    # A NOOP counts as processed. It changed no status, but it still proves what the
    # provider's state was at `event_time`, and an older delta cannot describe a newer
    # world. The cost is a resolve stranded behind a NOOP whose from-state already
    # reflected it, which stays unapplied; the alternative is letting that stale delta
    # reopen an issue a human resolved in Sentry, and destroying an intent is worse than
    # missing a sync.
    _record_provider_event_time(external_issue, event_time)
    lifecycle.record_success()


@instrumented_task(
    name="sentry.integrations.tasks.sync_status_inbound",
    namespace=integrations_tasks,
    processing_deadline_duration=150,
    retry=Retry(
        times=SYNC_STATUS_INBOUND_RETRY_TIMES,
        delay=60 * 5,
        on=(Exception, ProcessingDeadlineExceeded),
        # A malformed payload will not fix itself on retry.
        ignore=(MissingProviderContext,),
    ),
    silo_mode=SiloMode.CELL,
)
@track_group_async_operation
def sync_status_inbound(
    integration_id: int,
    organization_id: int,
    issue_key: str,
    data: Mapping[str, Any],
) -> None:
    integration_provider = data.get(INTEGRATION_PROVIDER_KEY)
    if not isinstance(integration_provider, str):
        # Every producer records `started` and attaches the provider before enqueueing.
        # A payload without it has no matching `started`, so it cannot be tracked.
        raise MissingProviderContext(
            "sync_status_inbound payload is missing the integration provider"
        )
    provider_data = {key: value for key, value in data.items() if key != INTEGRATION_PROVIDER_KEY}
    event = ProjectManagementEvent(
        action_type=ProjectManagementActionType.INBOUND_STATUS_SYNC,
        provider_key=integration_provider,
        event_integration_id=integration_id,
    )
    lifecycle = _InboundStatusSyncLifecycle(
        event,
        integration_id=integration_id,
        organization_id=organization_id,
        issue_key=issue_key,
    )
    try:
        _sync_status_inbound(
            integration_id=integration_id,
            organization_id=organization_id,
            issue_key=issue_key,
            data=provider_data,
            lifecycle=lifecycle,
        )
    except (Exception, ProcessingDeadlineExceeded) as error:
        lifecycle.record_final_failure(error)
        raise
