import logging
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import IntegrityError, router, transaction
from django.db.models import F
from django.db.models.signals import post_save, pre_save

from sentry import analytics, features
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.integrations.analytics import IntegrationResolveCommitEvent, IntegrationResolvePREvent
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
    SCMResolutionHaltReason,
)
from sentry.integrations.utils.scm_actors import (
    find_user_for_commit_author,
    find_user_for_scm_actor,
)
from sentry.issues.action_log import (
    SYSTEM_ACTOR,
    ActionSource,
    GroupActionActor,
    action_context_scope,
    get_action_context,
)
from sentry.issues.action_log.types import GroupActorType
from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.group import Group
from sentry.models.groupassignee import GroupAssignee
from sentry.models.grouphistory import (
    GroupHistoryStatus,
    record_group_history,
)
from sentry.models.grouplink import GroupLink
from sentry.models.groupsubscription import GroupSubscription
from sentry.models.project import Project
from sentry.models.pullrequest import (
    PullRequest,
    PullRequestLifecycleState,
    is_open_pull_request_state,
)
from sentry.models.release import Release
from sentry.models.releases.release_project import ReleaseProject
from sentry.models.repository import Repository
from sentry.notifications.types import GroupSubscriptionReason
from sentry.signals import buffer_incr_complete
from sentry.tasks.clear_expired_resolutions import clear_expired_resolutions
from sentry.types.activity import ActivityType
from sentry.users.services.user import RpcUser
from sentry.users.services.user_option import get_option_from_list, user_option_service
from sentry.utils.cache import cache
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)


@dataclass
class _PullRequestLinkOutcome:
    succeeded: bool = False


@contextmanager
def _capture_pull_request_link(
    event: SCMIntegrationInteractionEvent | None,
    *,
    group_id: int,
    pull_request_id: int,
) -> Iterator[_PullRequestLinkOutcome]:
    outcome = _PullRequestLinkOutcome()
    lifecycle_context = event.capture(assume_success=False) if event is not None else nullcontext()

    with lifecycle_context as lifecycle:
        try:
            yield outcome
        except IntegrityError as error:
            link_exists = GroupLink.objects.filter(
                group_id=group_id,
                linked_type=GroupLink.LinkedType.pull_request,
                linked_id=pull_request_id,
            ).exists()
            if lifecycle is not None:
                if link_exists:
                    lifecycle.record_halt(SCMResolutionHaltReason.GROUP_LINK_ALREADY_EXISTS)
                else:
                    lifecycle.record_failure(error)
        else:
            if lifecycle is not None:
                lifecycle.record_success()
            outcome.succeeded = True


def validate_release_empty_version(instance: Release, **kwargs: object) -> None:
    if not Release.is_valid_version(instance.version):
        raise ValidationError(
            f"release_id({instance.id}) failed to save because of invalid version"
        )


def invalidate_release_cache(
    instance: Release,
    created: bool,
    update_fields: Iterable[str] | None = None,
    **kwargs: object,
) -> None:
    if created:
        return
    # save() without update_fields may also change either timestamp, so
    # conservatively invalidate the ingestion cache for those saves as well.
    if update_fields is not None and not {"date_released", "date_added"}.intersection(
        update_fields
    ):
        return

    cache_key = Release.get_cache_key(instance.organization_id, instance.version)
    release_id = instance.id
    organization_id = instance.organization_id

    # Ingestion caches whole release objects. Invalidate after commit so a
    # concurrent lookup can read the updated dates. A cache failure must not
    # fail an already-committed save or prevent other commit callbacks running.
    def on_commit() -> None:
        try:
            cache.delete(cache_key)
        except Exception:
            logger.exception(
                "release.cache_invalidation_failed",
                extra={"release_id": release_id, "organization_id": organization_id},
            )

    transaction.on_commit(on_commit, router.db_for_write(Release))


def resolve_group_resolutions(
    instance: Release,
    created: bool,
    update_fields: Iterable[str] | None = None,
    **kwargs: object,
) -> None:
    # save() without update_fields may change either timestamp. Reevaluation
    # is idempotent, so conservatively handle those saves too.
    if (
        not created
        and update_fields is not None
        and not {"date_released", "date_added"}.intersection(update_fields)
    ):
        return

    release_id = instance.id

    def on_commit() -> None:
        if created or features.has(
            "organizations:release-resolution-finalized-order", instance.organization
        ):
            clear_expired_resolutions.delay(release_id=release_id)

    transaction.on_commit(on_commit, router.db_for_write(Release))


def remove_resolved_link(link: GroupLink) -> None:
    with transaction.atomic(router.db_for_write(GroupLink)):
        link.delete()


def remove_resolved_pull_request_link(link: GroupLink, pull_request: PullRequest) -> None:
    group_id = link.group_id
    with transaction.atomic(router.db_for_write(GroupLink)):
        link.delete()
        transaction.on_commit(
            lambda: _create_pull_request_activities(
                [group_id],
                pull_request_id=pull_request.id,
                activity_type=ActivityType.PULL_REQUEST_UNLINKED,
            ),
            router.db_for_write(GroupLink),
        )


def _find_pull_request_author_user(
    author: CommitAuthor, organization_id: int, integration_id: int | None
) -> RpcUser | None:
    if author.organization_id != organization_id:
        return None

    users = list(author.find_users())
    if users:
        return users[0]

    # Commit resolution usually has a real author email, so find_users() can
    # match an organization member by verified email. PR webhooks may instead
    # create an author with a placeholder email, so fall back to the shared SCM
    # actor lookup also used to attribute PR lifecycle activity.
    username = author.get_username_from_external_id()
    if username is None or integration_id is None:
        return None

    return find_user_for_scm_actor(
        organization_id=organization_id,
        integration_id=integration_id,
        username=username,
    )


def resolved_in_commit(instance: Commit, created: bool, **kwargs: object) -> None:
    """
    Creates GroupLinks and referenced activity for commits that reference issues.

    Resolution happens when a release is created that includes these commits, via
    update_group_resolutions() in src/sentry/models/releases/set_commits.py. This
    prevents issues from being resolved prematurely when commits are pushed to
    feature branches.
    """
    groups = instance.find_referenced_groups()

    # Delete GroupLinks where message may have changed
    group_ids = {g.id for g in groups}
    group_links = GroupLink.objects.filter(
        linked_type=GroupLink.LinkedType.commit,
        relationship=GroupLink.Relationship.resolves,
        linked_id=instance.id,
    )
    for link in group_links:
        if link.group_id not in group_ids:
            remove_resolved_link(link)

    if len(groups) == 0:
        return

    try:
        repo = Repository.objects.get(id=instance.repository_id)
    except Repository.DoesNotExist:
        repo = None

    if instance.author:
        with in_test_hide_transaction_boundary():
            acting_user = find_user_for_commit_author(
                instance.author,
                organization_id=instance.organization_id,
                integration_id=repo.integration_id if repo is not None else None,
            )
            # Subscribe every verified-email match as before, plus the
            # mapping-resolved author when they are not among them.
            user_list = list(instance.author.find_users())
            if acting_user is not None and acting_user.id not in {u.id for u in user_list}:
                user_list.append(acting_user)
    else:
        acting_user = None
        user_list = []

    self_assign_issue = "0"
    if acting_user is not None:
        with in_test_hide_transaction_boundary():
            self_assign_issue = get_option_from_list(
                user_option_service.get_many(
                    filter={"user_ids": [acting_user.id], "keys": ["self_assign_issue"]}
                ),
                key="self_assign_issue",
                default="0",
            )

    for group in groups:
        try:
            # XXX(dcramer): This code is somewhat duplicated from the
            # project_group_index mutation api
            with transaction.atomic(router.db_for_write(GroupLink)):
                GroupLink.objects.create(
                    group_id=group.id,
                    project_id=group.project_id,
                    linked_type=GroupLink.LinkedType.commit,
                    relationship=GroupLink.Relationship.resolves,
                    linked_id=instance.id,
                )

                if acting_user:
                    if self_assign_issue == "1" and not group.assignee_set.exists():
                        with (
                            viewer_context_scope(
                                ViewerContext(
                                    actor=Actor(type=ActorType.USER, actor_id=acting_user.id),
                                    organization_id=group.project.organization_id,
                                    project_id=group.project_id,
                                )
                            ),
                            action_context_scope(
                                source=ActionSource.SYSTEM,
                                actor=GroupActionActor.user(acting_user.id),
                            ),
                        ):
                            GroupAssignee.objects.assign(
                                group=group, assigned_to=acting_user, acting_user=acting_user
                            )

                    # while we only create activity and assignment for one user we want to
                    # subscribe every user
                    for user in user_list:
                        GroupSubscription.objects.subscribe(
                            subscriber=user,
                            group=group,
                            reason=GroupSubscriptionReason.status_change,
                        )

                activity_kwargs = {
                    "project_id": group.project_id,
                    "group": group,
                    "type": ActivityType.REFERENCED_IN_COMMIT.value,
                    "ident": instance.id,
                    "data": {"commit": instance.id},
                }
                if acting_user is not None:
                    activity_kwargs["user_id"] = acting_user.id

                action_context = get_action_context()
                if action_context is not None:
                    source = action_context.source
                    actor = action_context.actor
                else:
                    source = ActionSource.SYSTEM
                    actor = (
                        GroupActionActor.user(acting_user.id)
                        if acting_user is not None
                        else SYSTEM_ACTOR
                    )

                with action_context_scope(source=source, actor=actor):
                    Activity.objects.create(**activity_kwargs)

        except IntegrityError:
            pass
        else:
            if repo is not None and repo.integration_id is not None:
                analytics.record(
                    IntegrationResolveCommitEvent(
                        provider=repo.provider,
                        id=repo.integration_id,
                        organization_id=repo.organization_id,
                    )
                )


def resolved_in_pull_request(instance: PullRequest, created: bool, **kwargs: object) -> None:
    groups = instance.find_referenced_groups()

    # Delete GroupLinks where message may have changed
    group_ids = {g.id for g in groups}
    group_links = list(
        GroupLink.objects.filter(
            linked_type=GroupLink.LinkedType.pull_request,
            relationship=GroupLink.Relationship.resolves,
            linked_id=instance.id,
        )
    )
    existing_group_ids = {link.group_id for link in group_links}
    for link in group_links:
        if link.group_id not in group_ids:
            remove_resolved_pull_request_link(link, instance)

    if len(groups) == 0:
        return

    try:
        repo = Repository.objects.get(id=instance.repository_id)
    except Repository.DoesNotExist:
        repo = None
    acting_user = (
        _find_pull_request_author_user(
            instance.author,
            instance.organization_id,
            repo.integration_id if repo is not None else None,
        )
        if instance.author
        else None
    )

    for group in groups:
        if group.id in existing_group_ids:
            continue

        event = (
            SCMIntegrationInteractionEvent(
                interaction_type=SCMIntegrationInteractionType.LINK_ISSUE_TO_PR,
                provider_key=repo.provider.removeprefix("integrations:"),
                organization_id=repo.organization_id,
                integration_id=repo.integration_id,
            )
            if repo is not None and repo.provider is not None
            else None
        )
        with (
            _capture_pull_request_link(
                event,
                group_id=group.id,
                pull_request_id=instance.id,
            ) as outcome,
            transaction.atomic(router.db_for_write(GroupLink)),
        ):
            GroupLink.objects.create(
                group_id=group.id,
                project_id=group.project_id,
                linked_type=GroupLink.LinkedType.pull_request,
                relationship=GroupLink.Relationship.resolves,
                linked_id=instance.id,
            )
            if acting_user:
                with (
                    viewer_context_scope(
                        ViewerContext(
                            actor=Actor(type=ActorType.USER, actor_id=acting_user.id),
                            organization_id=group.project.organization_id,
                            project_id=group.project_id,
                        )
                    ),
                    action_context_scope(
                        source=ActionSource.SYSTEM,
                        actor=GroupActionActor.user(acting_user.id),
                    ),
                ):
                    GroupAssignee.objects.assign(
                        group=group, assigned_to=acting_user, acting_user=acting_user
                    )

            pr_action_context = get_action_context()
            if pr_action_context is not None:
                pr_source = pr_action_context.source
                pr_actor = pr_action_context.actor
            else:
                pr_source = ActionSource.SYSTEM
                pr_actor = GroupActionActor.user(acting_user.id) if acting_user else SYSTEM_ACTOR

            with action_context_scope(source=pr_source, actor=pr_actor):
                Activity.objects.create(
                    project_id=group.project_id,
                    group=group,
                    type=ActivityType.SET_RESOLVED_IN_PULL_REQUEST.value,
                    ident=instance.id,
                    user_id=acting_user.id if acting_user else None,
                    data={"pull_request": instance.id},
                )
            record_group_history(
                group, GroupHistoryStatus.SET_RESOLVED_IN_PULL_REQUEST, actor=acting_user
            )
        if outcome.succeeded:
            if repo is not None and repo.integration_id is not None:
                analytics.record(
                    IntegrationResolvePREvent(
                        provider=repo.provider,
                        id=repo.integration_id,
                        organization_id=repo.organization_id,
                    )
                )


def _groups_with_other_open_prs(group_ids: Sequence[int], *, pull_request_id: int) -> set[int]:
    """
    Return the subset of `group_ids` that still have at least one linked PR
    (other than `pull_request_id`) in an open state.

    A PR counts as open when its state is OPEN/LOCKED or NULL. NULL rows are
    legacy/unsynced PRs whose real state is unknown, so we conservatively count
    them as open.
    """
    sibling_links = list(
        GroupLink.objects.filter(
            linked_type=GroupLink.LinkedType.pull_request,
            group_id__in=group_ids,
        )
        .exclude(linked_id=pull_request_id)
        .values_list("group_id", "linked_id")
    )
    if not sibling_links:
        return set()

    sibling_pr_ids = {linked_id for _, linked_id in sibling_links}
    open_pr_ids = {
        pr_id
        for pr_id, state in PullRequest.objects.filter(id__in=sibling_pr_ids).values_list(
            "id", "state"
        )
        if is_open_pull_request_state(state)
    }
    return {group_id for group_id, linked_id in sibling_links if linked_id in open_pr_ids}


def _create_pull_request_activities(
    group_ids: Sequence[int],
    *,
    pull_request_id: int,
    activity_type: ActivityType,
    user_id: int | None = None,
) -> None:
    try:
        groups = list(
            Group.objects.filter(id__in=group_ids).select_related("project__organization")
        )
        if not groups:
            return

        has_other_open_prs_by_group: set[int] | None = None
        if activity_type != ActivityType.PULL_REQUEST_REOPENED:
            has_other_open_prs_by_group = _groups_with_other_open_prs(
                [group.id for group in groups], pull_request_id=pull_request_id
            )

        for group in groups:
            data: dict[str, int | bool] = {"pull_request": pull_request_id}
            if has_other_open_prs_by_group is not None:
                data["has_other_open_prs"] = group.id in has_other_open_prs_by_group

            Activity.objects.create(
                project_id=group.project_id,
                group=group,
                type=activity_type.value,
                ident=str(pull_request_id),
                user_id=user_id,
                data=data,
            )
    except Exception:
        logger.exception(
            "Failed to create pull request lifecycle activity",
            extra={"activity_type": activity_type.name.lower()},
        )


def _get_pull_request_activity_type_from_state(
    state: str | None,
) -> ActivityType | None:
    if is_open_pull_request_state(state):
        return ActivityType.PULL_REQUEST_REOPENED

    match state:
        case PullRequestLifecycleState.CLOSED | PullRequestLifecycleState.SUPERSEDED:
            return ActivityType.PULL_REQUEST_CLOSED
        case PullRequestLifecycleState.MERGED:
            return ActivityType.PULL_REQUEST_MERGED
        case _:
            return None


def pull_request_state_changing(instance: PullRequest, **kwargs: object) -> None:
    """Emit group activities when a linked PR moves between open and non-open states."""
    try:
        if instance.pk is None:
            return

        old_state = (
            PullRequest.objects.filter(pk=instance.pk).values_list("state", flat=True).get_or_none()
        )
        previous_is_open = is_open_pull_request_state(old_state)
        is_open = is_open_pull_request_state(instance.state)
        if previous_is_open == is_open:
            return

        activity_type = _get_pull_request_activity_type_from_state(instance.state)
        if activity_type is None:
            return

        group_ids: list[int] = list(
            GroupLink.objects.filter(
                linked_type=GroupLink.LinkedType.pull_request,
                linked_id=instance.id,
            ).values_list("group_id", flat=True)
        )
        if not group_ids:
            return

        action_context = get_action_context()
        user_id = (
            action_context.actor.actor_id
            if action_context is not None and action_context.actor.actor_type == GroupActorType.USER
            else None
        )
        transaction.on_commit(
            lambda: _create_pull_request_activities(
                group_ids,
                pull_request_id=instance.id,
                activity_type=activity_type,
                user_id=user_id,
            ),
            router.db_for_write(PullRequest),
        )
    except Exception:
        # If something fails we don't want to block the model from saving.
        logger.exception("Failed to create pull request lifecycle activity")


pre_save.connect(
    validate_release_empty_version,
    sender=Release,
    dispatch_uid="validate_release_empty_version",
    weak=False,
)

post_save.connect(
    invalidate_release_cache, sender=Release, dispatch_uid="invalidate_release_cache", weak=False
)

post_save.connect(
    resolve_group_resolutions, sender=Release, dispatch_uid="resolve_group_resolutions", weak=False
)

post_save.connect(resolved_in_commit, sender=Commit, dispatch_uid="resolved_in_commit", weak=False)


pre_save.connect(
    pull_request_state_changing,
    sender=PullRequest,
    dispatch_uid="pull_request_state_changing",
    weak=False,
)

post_save.connect(
    resolved_in_pull_request,
    sender=PullRequest,
    dispatch_uid="resolved_in_pull_request",
    weak=False,
)


@buffer_incr_complete.connect(
    sender=ReleaseProject, dispatch_uid="project_has_releases_receiver", weak=False
)
def project_has_releases_receiver(filters: dict[str, object], **_: object) -> None:
    try:
        project = ReleaseProject.objects.select_related("project").get(**filters).project
    except ReleaseProject.DoesNotExist:
        return

    if not project.flags.has_releases:
        project.flags.has_releases = True
        project.update(flags=F("flags").bitor(Project.flags.has_releases))
