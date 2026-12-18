from __future__ import annotations

import logging
import re
from collections import defaultdict
from collections.abc import Mapping, MutableMapping, Sequence
from http import HTTPStatus
from typing import Any, NotRequired, TypedDict
from urllib.parse import urlparse
from uuid import uuid4

import rest_framework
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, router, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone as django_timezone
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics, features
from sentry.analytics.events.manual_issue_assignment import ManualIssueAssignment
from sentry.api.exceptions import UserRequired
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.serializers import serialize
from sentry.api.serializers.models.actor import ActorSerializer, ActorSerializerResponse
from sentry.api.serializers.models.groupactionlogentry import get_serialized_activity_items
from sentry.api.serializers.rest_framework.error_codes import validation_error_with_code
from sentry.auth.principal import has_user
from sentry.deletions.tasks.groups import discard_group
from sentry.exceptions import InvalidSearchQuery
from sentry.hybridcloud.rpc import coerce_id_from
from sentry.integrations.tasks.kick_off_status_syncs import kick_off_status_syncs
from sentry.issues.action_log import (
    action_context_scope,
    get_action_context,
    publish_action,
)
from sentry.issues.action_log.read_metrics import activity_read_endpoint
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.issues.action_log.types import MergeIntoOtherAction
from sentry.issues.grouptype import GroupCategory
from sentry.issues.ignored import (
    IGNORED_CONDITION_FIELDS,
    handle_archived_until_escalating,
    handle_ignored,
    prepare_ignored,
)
from sentry.issues.merge import handle_merge
from sentry.issues.priority import update_priority
from sentry.issues.status_change import handle_status_update, infer_substatus
from sentry.models.activity import Activity, ActivityIntegration
from sentry.models.commit import Commit
from sentry.models.group import STATUS_UPDATE_CHOICES, Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupbookmark import GroupBookmark
from sentry.models.grouphistory import record_group_history_from_activity_type
from sentry.models.grouplink import GroupLink
from sentry.models.groupopenperiod import update_group_open_period
from sentry.models.grouprelease import GroupRelease
from sentry.models.groupresolution import GroupResolution
from sentry.models.groupseen import GroupSeen
from sentry.models.groupshare import GroupShare
from sentry.models.groupsubscription import GroupSubscription
from sentry.models.grouptombstone import TOMBSTONE_FIELDS_FROM_GROUP, GroupTombstone
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.release import Release, ReleaseStatus, follows_semver_versioning_scheme
from sentry.notifications.types import SUBSCRIPTION_REASON_MAP, GroupSubscriptionReason
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.signals import issue_resolved
from sentry.types.activity import ActivityType
from sentry.types.actor import Actor, ActorType
from sentry.types.group import SUBSTATUS_UPDATE_CHOICES, GroupSubStatus, PriorityLevel
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.users.services.user.serial import serialize_generic_user
from sentry.users.services.user.service import user_service
from sentry.users.services.user_option import user_option_service
from sentry.utils import metrics

from . import ACTIVITIES_COUNT, BULK_MUTATION_LIMIT, SearchFunction
from .delete import create_audit_entries, project_viewer_context
from .lookup import get_group_list
from .validators import GroupValidator, ValidationError
from .validators.error_codes import (
    NOT_MANUALLY_RESOLVABLE,
    RESOLVED_STATUS_LOCKED,
    STATUS_DETAILS_ERROR_CODES,
)

logger = logging.getLogger(__name__)

# Clients can also send archive conditions as top-level fields.
STATUS_ONLY_FIELDS = frozenset({"status", "substatus", "statusDetails", *IGNORED_CONDITION_FIELDS})


class MultipleProjectsError(Exception):
    pass


class ResolutionParams(TypedDict):
    release: Release
    type: int | None
    status: int | None
    actor_id: int | None
    current_release_version: NotRequired[str | None]


def handle_discard(
    request: Request,
    group_list: Sequence[Group],
    projects: Sequence[Project],
    acting_user: RpcUser | User | None,
) -> Response:
    for project in projects:
        if not features.has("projects:discard-groups", project, actor=acting_user):
            return Response({"detail": ["You do not have that feature enabled"]}, status=400)

    if any(group.issue_category != GroupCategory.ERROR for group in group_list):
        raise rest_framework.exceptions.ValidationError(
            detail="Only error issues can be discarded."
        )
    transaction_id = uuid4().hex
    discards: list[tuple[Group, GroupTombstone]] = []
    # grouped by project_id
    newly_discarded = defaultdict(list)

    for group in group_list:
        try:
            with transaction.atomic(router.db_for_write(GroupTombstone)):
                tombstone = GroupTombstone.objects.create(
                    previous_group_id=group.id,
                    actor_id=coerce_id_from(acting_user),
                    **{name: getattr(group, name) for name in TOMBSTONE_FIELDS_FROM_GROUP},
                )
        except IntegrityError:
            # An earlier request already discarded this group, and its task may have stopped
            # before it finished. Run the task again; it continues where it left off.
            try:
                tombstone = GroupTombstone.objects.get(previous_group_id=group.id)
            except GroupTombstone.DoesNotExist:
                # An undiscard removed that tombstone after the conflict, so leave the group be.
                continue
        else:
            newly_discarded[group.project_id].append(group)
        discards.append((group, tombstone))

    projects_by_id = {project.id: project for project in projects}
    for project_id, groups in newly_discarded.items():
        create_audit_entries(request, projects_by_id[project_id], groups, "discard", transaction_id)

    for group, tombstone in discards:
        with project_viewer_context(projects_by_id[group.project_id]):
            discard_group.apply_async(
                kwargs={
                    "group_id": group.id,
                    "project_id": group.project_id,
                    "tombstone_id": tombstone.id,
                    "transaction_id": transaction_id,
                }
            )

    return Response(status=204)


def self_subscribe_and_assign_issue(
    acting_user: RpcUser | User | None, group: Group, self_assign_issue: str
) -> Actor | None:
    """
    Used during issue resolution to assign to acting user
    returns None if the user didn't elect to self assign on resolution
    or the group is assigned already, otherwise returns Actor
    representation of current user
    """
    if acting_user:
        GroupSubscription.objects.subscribe(
            subscriber=acting_user, group=group, reason=GroupSubscriptionReason.status_change
        )

        if self_assign_issue == "1" and not group.assignee_set.exists():
            return Actor(id=acting_user.id, actor_type=ActorType.USER)
    return None


def get_current_release_version_of_group(group: Group, follows_semver: bool = False) -> str | None:
    """
    Function that returns the latest release version associated with a Group, and by latest we
    mean either most recent (date) or latest in semver versioning scheme
    Inputs:
        * group: Group of the issue
        * follows_semver: flag that determines whether the project of the group follows semantic
                          versioning or not.
    Returns:
        current_release_version
    """
    current_release_version = None
    if follows_semver:
        release = greatest_semver_release(group.project)
        if release is not None:
            current_release_version = release.version
    else:
        # Preserve the last-release cache refresh for issue details. Its history
        # includes archived releases, so refresh it separately from anchor selection.
        group.get_last_release(use_cache=False)
        # Keep the issue's last-seen ordering, but exclude archived releases before
        # choosing its resolution anchor. General release history remains unfiltered.
        eligible_releases = Release.objects.filter(
            organization_id=group.project.organization_id,
        ).filter(Q(status=ReleaseStatus.OPEN) | Q(status__isnull=True))
        latest_observation = (
            GroupRelease.objects.filter(
                group_id=group.id,
                project_id=group.project_id,
                release_id__in=eligible_releases.values("id"),
            )
            .order_by("-last_seen")
            .values("release_id")[:1]
        )
        current_release_version = (
            Release.objects.filter(id__in=latest_observation)
            .values_list("version", flat=True)
            .first()  # noqa: S035
        )
    return current_release_version


def _can_update_group(group: Group, result: Mapping[str, Any]) -> bool:
    issue_type = group.issue_type
    status = result.get("status")
    if status and not issue_type.enable_user_resolution:
        if status in ("resolved", "resolvedInNextRelease") or group.status == GroupStatus.RESOLVED:
            return False
    return "priority" not in result or issue_type.enable_user_priority_changes


def update_groups(
    request: Request,
    groups: Sequence[Group],
    user: RpcUser | User | AnonymousUser | ServiceAccountPrincipal | None = None,
    data: Mapping[str, Any] | None = None,
    skip_ineligible: bool = False,
) -> Response:
    """
    Apply the update in `data` to all of `groups`. If a group's issue type doesn't allow the
    update, reject the whole request, or leave that group out when `skip_ineligible` is set.
    """
    # If `user` and `data` are passed as parameters then they should override
    # the values in `request`.
    user = user or request.user
    acting_user = user if user and has_user(user) else None
    data = data or request.data

    # so we won't have to requery for each group
    project_lookup = {g.project_id: g.project for g in groups}
    projects = list(project_lookup.values())

    # Assert all projects belong to the same organization
    if len({p.organization_id for p in projects}) > 1:
        return Response({"detail": "All groups must belong to same organization."}, status=400)

    organization = projects[0].organization if projects else None

    if not groups:
        return Response(status=204)

    serializer = validate_request(request, projects, data, user)

    if serializer is None:
        logger.error("Error validating request. Investigate.")
        return Response(status=500)

    result = dict(serializer.validated_data)

    if skip_ineligible:
        groups = [group for group in groups if _can_update_group(group, result)]
        if not groups:
            return Response(status=204)
        project_lookup = {g.project_id: g.project for g in groups}
        projects = list(project_lookup.values())

    # Single-issue callers may reload the group. Sharing and merging need the full list.
    skip_missing_groups = len(groups) > 1 and result.keys() <= STATUS_ONLY_FIELDS

    # Bookmarks and subscriptions belong to a user; checked before any group changes.
    if acting_user is None and ("isBookmarked" in result or "isSubscribed" in result):
        raise UserRequired()

    discard = result.get("discard")
    if discard:
        return handle_discard(request, groups, projects, acting_user)

    # Defer to an outer context if one is already set (e.g. an inbound Slack/Discord/
    # MS Teams action handler that wrapped this call), so the integration source is not
    # overwritten by the request-derived source. Only the outermost boundary attributes.
    existing_ctx = get_action_context()
    if existing_ctx is not None:
        source = existing_ctx.source
        actor = existing_ctx.actor
    else:
        source = resolve_action_source(request)
        actor = resolve_action_actor(request)

    with action_context_scope(source=source, actor=actor):
        status_details = result.pop("statusDetails", result)
        status = result.get("status")
        res_type = None

        # Run every check before changing anything, so a rejected request changes nothing.
        if status in ("resolved", "resolvedInNextRelease"):
            if any(not group.issue_type.enable_user_resolution for group in groups):
                return Response(
                    {
                        "detail": "Cannot manually resolve one or more issues.",
                        "code": NOT_MANUALLY_RESOLVABLE,
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )

        if status and any(
            group.status == GroupStatus.RESOLVED and not group.issue_type.enable_user_resolution
            for group in groups
        ):
            return Response(
                {
                    "detail": "Cannot manually change the status of one or more resolved issues.",
                    "code": RESOLVED_STATUS_LOCKED,
                },
                status=HTTPStatus.BAD_REQUEST,
            )

        if "priority" in result:
            if any(not group.issue_type.enable_user_priority_changes for group in groups):
                return Response(
                    {"detail": "Cannot manually set priority of one or more issues."},
                    status=HTTPStatus.BAD_REQUEST,
                )

            handle_priority(
                priority=result["priority"],
                group_list=groups,
                acting_user=acting_user,
                project_lookup=project_lookup,
            )
        if status in ("resolved", "resolvedInNextRelease"):
            try:
                result, res_type = handle_resolve_in_release(
                    status,
                    status_details,
                    groups,
                    projects,
                    project_lookup,
                    acting_user,
                    result,
                )
            except MultipleProjectsError:
                return Response(
                    {"detail": "Cannot set resolved for multiple projects."}, status=400
                )
        elif status:
            result = handle_other_status_updates(
                result,
                groups,
                projects,
                project_lookup,
                status_details,
                acting_user,
                skip_missing_groups=skip_missing_groups,
            )

        return prepare_response(
            request,
            result,
            groups,
            project_lookup,
            projects,
            acting_user,
            data,
            res_type,
            request.META.get("HTTP_REFERER", ""),
            organization,
        )


def update_groups_with_search_fn(
    request: Request,
    group_ids: Sequence[int | str] | None,
    projects: Sequence[Project],
    organization_id: int,
    search_fn: SearchFunction,
) -> Response:
    group_list = []
    if group_ids:
        group_list = get_group_list(organization_id, projects, group_ids)
    else:
        try:
            # It can raise ValidationError
            cursor_result, _ = search_fn(
                {
                    "limit": BULK_MUTATION_LIMIT,
                    "paginator_options": {"max_limit": BULK_MUTATION_LIMIT},
                }
            )
        except ValidationError as e:
            # Raised for invalid client input (e.g. an unparseable search query);
            # this is a client error, so don't report it to Sentry.
            logger.info(
                "group_index.update.invalid_query",
                extra={"organization_id": organization_id, "error": str(e)},
            )
            return Response(
                {"detail": f"Invalid query. Error getting group ids and group list: {e}"},
                status=400,
            )
        except InvalidSearchQuery:
            # Raised while building the Snuba query (e.g. `issue:` with an
            # invalid short ID). This is a client error; don't report it.
            return Response({"detail": "Invalid search query."}, status=400)

        group_list = list(cursor_result)

    if not group_list:
        return Response(status=204)

    # People can't see every issue a search matches, so don't fail on the ones we can't update.
    return update_groups(request, group_list, skip_ineligible=not group_ids)


def validate_request(
    request: Request,
    projects: Sequence[Project],
    data: Mapping[str, Any],
    user: RpcUser | User | AnonymousUser | ServiceAccountPrincipal | None = None,
) -> GroupValidator | None:
    serializer = None
    # TODO(jess): We may want to look into refactoring GroupValidator
    # to support multiple projects, but this is pretty complicated
    # because of the assignee validation. Punting on this for now.
    for project in projects:
        serializer = GroupValidator(
            data=data,
            partial=True,
            context={
                "project": project,
                "organization": project.organization,
                "access": getattr(request, "access", None),
                "request": request,
                # Pass user explicitly for cases like Slack webhooks where
                # request.user may be anonymous but the actual user is known
                "user": user or getattr(request, "user", None),
            },
        )
        if not serializer.is_valid():
            raise validation_error_with_code(serializer.errors, STATUS_DETAILS_ERROR_CODES)
    return serializer


def handle_resolve_in_release(
    status: str,
    status_details: Mapping[str, Any],
    group_list: Sequence[Group],
    projects: Sequence[Project],
    project_lookup: Mapping[int, Project],
    acting_user: RpcUser | User | None,
    result: MutableMapping[str, Any],
) -> tuple[dict[str, Any], int | None]:
    res_type = None
    release = None
    commit = None
    self_assign_issue = "0"
    new_status_details = {}
    if acting_user:
        user_options = user_option_service.get_many(
            filter={"user_ids": [acting_user.id], "keys": ["self_assign_issue"]}
        )
        if user_options:
            self_assign_issue = user_options[0].value
        serialized_user = user_service.serialize_many(
            filter=dict(user_ids=[acting_user.id]), as_user=serialize_generic_user(acting_user)
        )
        if serialized_user:
            new_status_details["actor"] = serialized_user[0]

    res_status = None
    if status == "resolvedInNextRelease" or status_details.get("inNextRelease"):
        # TODO(jess): We may want to support this for multi project, but punting on it for now
        if len(projects) > 1:
            raise MultipleProjectsError()
        # may not be a release yet
        release = status_details.get("inNextRelease") or get_release_to_resolve_by(projects[0])

        activity_type = ActivityType.SET_RESOLVED_IN_RELEASE.value
        activity_data = {
            # no version yet
            "version": ""
        }

        new_status_details["inNextRelease"] = True
        res_type = GroupResolution.Type.in_next_release
        res_type_str = "in_next_release"
        res_status = GroupResolution.Status.pending
    elif status_details.get("inRelease"):
        # TODO(jess): We could update validation to check if release
        # applies to multiple projects, but I think we agreed to punt
        # on this for now
        if len(projects) > 1:
            raise MultipleProjectsError()
        release = status_details["inRelease"]
        activity_type = ActivityType.SET_RESOLVED_IN_RELEASE.value
        activity_data = {
            # no version yet
            "version": release.version
        }

        new_status_details["inRelease"] = release.version
        res_type = GroupResolution.Type.in_release
        res_type_str = "in_release"
        res_status = GroupResolution.Status.resolved
    elif status_details.get("inCommit"):
        # TODO(jess): Same here, this is probably something we could do, but
        # punting for now.
        if len(projects) > 1:
            raise MultipleProjectsError()
        commit = status_details["inCommit"]
        activity_type = ActivityType.SET_RESOLVED_IN_COMMIT.value
        activity_data = {"commit": commit.id}
        new_status_details["inCommit"] = serialize(commit, acting_user)

        res_type_str = "in_commit"
    else:
        res_type_str = "now"
        activity_type = ActivityType.SET_RESOLVED.value
        activity_data = {}
        new_status_details = {}

    metrics.incr("group.resolved", instance=res_type_str, skip_internal=True)

    # if we've specified a commit, let's see if its already been released
    # this will allow us to associate the resolution to a release as if we
    # were simply using 'inRelease' above
    # Note: this is different than the way commit resolution works on deploy
    # creation, as a given deploy is connected to an explicit release, and
    # in this case we're simply choosing the most recent release which contains
    # the commit.
    if commit and not release:
        # TODO(jess): If we support multiple projects for release / commit resolution,
        # we need to update this to find the release for each project (we shouldn't assume
        # it's the same)
        try:
            release = most_recent_release_matching_commit(projects, commit)
            res_type = GroupResolution.Type.in_release
            res_status = GroupResolution.Status.resolved
        except IndexError:
            release = None
    for group in group_list:
        # If the group is already resolved, we don't need to do anything
        if group.status == GroupStatus.RESOLVED:
            continue

        with transaction.atomic(router.db_for_write(Group)):
            process_group_resolution(
                group,
                group_list,
                release,
                commit,
                res_type,
                res_status,
                acting_user,
                self_assign_issue,
                activity_type,
                activity_data,
                result,
            )

        issue_resolved.send_robust(
            organization_id=projects[0].organization_id,
            user=acting_user,
            group=group,
            project=project_lookup[group.project_id],
            resolution_type=res_type_str,
            commit_id=commit.id if commit else None,
            sender=update_groups,
        )

        kick_off_status_syncs.apply_async(
            kwargs={"project_id": group.project_id, "group_id": group.id}
        )

    result.update({"status": "resolved", "statusDetails": new_status_details})

    return dict(result), res_type


def process_group_resolution(
    group: Group,
    group_list: Sequence[Group],
    release: Release | None,
    commit: Commit | None,
    res_type: int | None,
    res_status: int | None,
    acting_user: RpcUser | User | None,
    self_assign_issue: str,
    activity_type: int,
    activity_data: MutableMapping[str, Any],
    result: MutableMapping[str, Any],
) -> None:
    now = django_timezone.now()
    resolution = None
    if release:
        # These are the parameters that are set for creating a GroupResolution
        resolution_params: ResolutionParams = {
            "release": release,
            "type": res_type,
            "status": res_status,
            "actor_id": acting_user.id if acting_user else None,
        }

        # We only set `current_release_version` if GroupResolution type is
        # in_next_release, because we need to store information about the latest/most
        # recent release that was associated with a group and that is required for
        # release comparisons (i.e. handling regressions)
        if res_type == GroupResolution.Type.in_next_release:
            # Check if semver versioning scheme is followed
            follows_semver = follows_semver_versioning_scheme(
                org_id=group.project.organization_id,
                project_id=group.project_id,
                release_version=release.version,
            )

            current_release_version = get_current_release_version_of_group(group, follows_semver)
            # Clear a previous anchor if no eligible observed release remains.
            resolution_params["current_release_version"] = current_release_version

            if current_release_version:
                # Sets `current_release_version` for activity, since there is no point
                # waiting for when a new release is created i.e.
                # clear_expired_resolutions task to be run.
                # Activity should look like "... resolved in version
                # >current_release_version" in the UI
                if follows_semver:
                    activity_data.update({"current_release_version": current_release_version})

                    # In semver projects, and thereby semver releases, we determine
                    # resolutions by comparing against an expression rather than a
                    # specific release (i.e. >current_release_version). Consequently,
                    # at this point we can consider this GroupResolution as resolved
                    # in release
                    resolution_params.update(
                        {
                            "release": Release.objects.filter(
                                organization_id=release.organization_id,
                                version=current_release_version,
                            ).get(),
                            "type": GroupResolution.Type.in_release,
                            "status": GroupResolution.Status.resolved,
                        }
                    )
                else:
                    # If we already know the `next` release in date based ordering
                    # when clicking on `resolvedInNextRelease` because it is already
                    # been released, there is no point in setting GroupResolution to
                    # be of type in_next_release but rather in_release would suffice

                    try:
                        # Get current release object from current_release_version
                        current_release_obj = Release.objects.get(
                            version=current_release_version,
                            organization_id=group.project.organization_id,
                        )

                        resolved_in_release = Release.objects.get_next_release(
                            group.project,
                            current_release_obj,
                            use_finalized_order=features.has(
                                "organizations:release-resolution-finalized-order",
                                group.project.organization,
                            ),
                        )

                        # If we get here, we assume it exists and so we update
                        # GroupResolution and Activity
                        resolution_params.update(
                            {
                                "release": resolved_in_release,
                                "type": GroupResolution.Type.in_release,
                                "status": GroupResolution.Status.resolved,
                            }
                        )
                        activity_data.update({"version": resolved_in_release.version})
                    except Release.DoesNotExist:
                        # If it gets here, it means we don't know the upcoming
                        # release yet because it does not exist, and so we should
                        # fall back to our current model
                        ...

        resolution, resolution_created = GroupResolution.objects.get_or_create(
            group=group, defaults=resolution_params
        )
        if not resolution_created:
            resolution.update(datetime=django_timezone.now(), **resolution_params)

    if commit:
        # Use get_or_create since a GroupLink may already exist from
        # resolved_in_commit() signal handler when the commit was pushed
        GroupLink.objects.get_or_create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.commit,
            linked_id=commit.id,
            defaults={"relationship": GroupLink.Relationship.resolves},
        )

    affected = Group.objects.filter(id=group.id).update(
        status=GroupStatus.RESOLVED, resolved_at=now, substatus=None
    )

    group.status = GroupStatus.RESOLVED
    group.substatus = None
    group.resolved_at = now

    assigned_to = self_subscribe_and_assign_issue(acting_user, group, self_assign_issue)
    if assigned_to is not None:
        result["assignedTo"] = assigned_to

    if bool(affected):
        is_bulk = len(group_list) > 1
        data = dict(activity_data)
        if is_bulk:
            data["bulk"] = True
        # If the group is resolved, then create an activities, actions, etc.
        activity = Activity.objects.create_group_activity(
            group,
            ActivityType(activity_type),
            user_id=acting_user.id if acting_user else None,
            data=data,
            ident=resolution.id if resolution else None,
            send_notification=False,  # deferred via on_commit below, will also trigger the handlers
        )

        record_group_history_from_activity_type(group, activity_type, actor=acting_user)

        # TODO(dcramer): we need a solution for activity rollups
        # before sending notifications on bulk changes
        if not is_bulk:
            # TODO - This will trigger it every time a user clicks resolved
            # should this only trigger through workflow engine or the activity handler?
            transaction.on_commit(
                lambda: activity.send_notification(),
                router.db_for_write(Group),
            )

        update_group_open_period(
            group=group,
            new_status=GroupStatus.RESOLVED,
            resolution_time=now,
        )


def record_merge_metric(group: Group, referer: str) -> None:
    issue_stream_regex = r"^(\/organizations\/[^/]+)?\/issues\/$"
    similar_issues_tab_regex = r"^(\/organizations\/[^/]+)?\/issues\/\d+\/similar\/$"

    metrics.incr(
        "grouping.merge_issues",
        sample_rate=1.0,
        tags={
            # We assume that if someone's merging groups, they're from the same platform
            "platform": group.platform or "unknown",
            "sdk": group.sdk or "unknown",
            # TODO: It's probably cleaner to just send this value from the front end
            "referer": (
                "issue stream"
                if re.search(issue_stream_regex, referer)
                else (
                    "similar issues tab"
                    if re.search(similar_issues_tab_regex, referer)
                    else "unknown"
                )
            ),
        },
    )


def handle_other_status_updates(
    result: dict[str, Any],
    group_list: Sequence[Group],
    projects: Sequence[Project],
    project_lookup: Mapping[int, Project],
    status_details: dict[str, Any],
    acting_user: RpcUser | User | None,
    skip_missing_groups: bool = False,
) -> dict[str, Any]:
    group_ids = [group.id for group in group_list]
    queryset = Group.objects.filter(id__in=group_ids)
    new_status = STATUS_UPDATE_CHOICES[result["status"]]
    new_substatus = None
    if result.get("substatus"):
        new_substatus = SUBSTATUS_UPDATE_CHOICES[result["substatus"]]
    new_substatus = infer_substatus(new_status, new_substatus, status_details, group_list)
    is_archive_until_escalating = new_substatus == GroupSubStatus.UNTIL_ESCALATING
    prepared_ignore = None
    if new_status == GroupStatus.IGNORED and not is_archive_until_escalating:
        prepared_ignore = prepare_ignored(group_list, status_details, acting_user)

    with transaction.atomic(router.db_for_write(Group)):
        status_updated = queryset.exclude(status=new_status).update_with_returning(
            ["id"], status=new_status, substatus=new_substatus
        )
        changed_group_ids = {row[0] for row in status_updated}
        GroupResolution.objects.filter(group__in=group_ids).delete()
        # Also delete commit/PR resolution links when unresolving to prevent
        # showing old "resolved by commit" after manual re-resolution
        if new_status in (GroupStatus.UNRESOLVED, GroupStatus.IGNORED):
            GroupLink.objects.filter(
                group_id__in=group_ids,
                linked_type=GroupLink.LinkedType.commit,
                relationship=GroupLink.Relationship.resolves,
            ).delete()
        if new_status == GroupStatus.IGNORED:
            if is_archive_until_escalating or prepared_ignore is None:
                result["statusDetails"] = handle_archived_until_escalating(
                    group_list, acting_user, projects, sender=update_groups
                )
            else:
                result["statusDetails"] = handle_ignored(prepared_ignore)
        else:
            result["statusDetails"] = {}

    changed_group_list = [group for group in group_list if group.id in changed_group_ids]
    if changed_group_list:
        handle_status_update(
            group_list=changed_group_list,
            projects=projects,
            project_lookup=project_lookup,
            new_status=new_status,
            new_substatus=new_substatus,
            is_bulk=len(group_ids) > 1,
            acting_user=acting_user,
            status_details=result.get("statusDetails", {}),
            sender=update_groups,
            skip_missing_groups=skip_missing_groups,
        )
    return result


def prepare_response(
    request: Request,
    result: dict[str, Any],
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    projects: Sequence[Project],
    acting_user: RpcUser | User | None,
    data: Mapping[str, Any],
    res_type: int | None,
    referer: str,
    organization: Organization | None = None,
) -> Response:
    # XXX (ahmed): hack to get the activities to work properly on issues page. Not sure of
    # what performance impact this might have & this possibly should be moved else where
    try:
        if len(group_list) == 1:
            if res_type in (GroupResolution.Type.in_next_release, GroupResolution.Type.in_release):
                group = group_list[0]
                activity_items = get_serialized_activity_items(
                    group,
                    acting_user,
                    endpoint=activity_read_endpoint(request),
                    # Slack and Discord actions have no request access.
                    access=getattr(request, "access", None),
                    limit=ACTIVITIES_COUNT - 1,
                )
                if activity_items is not None:
                    result["activity"] = activity_items
                else:
                    result["activity"] = serialize(
                        Activity.objects.get_activities_for_group(
                            group=group, num=ACTIVITIES_COUNT
                        ),
                        acting_user,
                    )
    except UnboundLocalError:
        pass

    if "assignedTo" in result:
        result["assignedTo"] = handle_assigned_to(
            result["assignedTo"],
            data.get("assignedBy"),
            data.get("integration"),
            group_list,
            project_lookup,
            acting_user,
        )

    handle_has_seen(result.get("hasSeen"), group_list, project_lookup, projects, acting_user)

    if "isBookmarked" in result:
        handle_is_bookmarked(result["isBookmarked"], group_list, project_lookup, acting_user)

    if result.get("isSubscribed") in (True, False):
        result["subscriptionDetails"] = handle_is_subscribed(
            result["isSubscribed"], group_list, project_lookup, acting_user
        )

    if "isPublic" in result:
        result["shareId"] = handle_is_public(
            result["isPublic"], group_list, project_lookup, acting_user
        )

    # TODO: Create new endpoint for this
    if result.get("merge") and len(group_list) > 1:
        # don't allow merging cross project
        if len(project_lookup) > 1:
            return Response(
                {"detail": "Merging across multiple projects is not supported"}, status=400
            )
        record_merge_metric(group_list[0], urlparse(referer).path)
        result["merge"] = handle_merge(group_list, project_lookup, get_creator_reference(request))
        ctx = get_action_context()
        if ctx is not None and isinstance(result["merge"], dict):
            merged = result["merge"]
            primary_id = int(merged["parent"])
            child_ids = [int(c) for c in merged["children"]]
            group_by_id = {g.id: g for g in group_list}
            for child_id in child_ids:
                child = group_by_id[child_id]
                publish_action(
                    MergeIntoOtherAction(counterpart_group_id=primary_id),
                    source=ctx.source,
                    group_id=child_id,
                    project=child.project,
                    actor=ctx.actor,
                )

    # TODO(issues): This type is very fragile since it's fields are updated in quite a few places.
    # Since this is a public API, we are using assuming a shape of MutateIssueResponse, but this
    # cannot be enforced currently. If changing fields, please update that type.
    return Response(result)


def get_release_to_resolve_by(project: Project) -> Release | None:
    follows_semver = follows_semver_versioning_scheme(
        org_id=project.organization_id, project_id=project.id
    )
    return greatest_semver_release(project) if follows_semver else most_recent_release(project)


def most_recent_release(project: Project) -> Release | None:
    return (
        Release.objects.filter(projects=project, organization_id=project.organization_id)
        .filter(Q(status=ReleaseStatus.OPEN) | Q(status=None))
        .extra(select={"sort": "COALESCE(date_released, date_added)"})
        .order_by("-sort")
        .first()
    )


def most_recent_release_matching_commit(
    projects: Sequence[Project], commit: Commit
) -> Release | None:
    return (
        Release.objects.filter(projects__in=projects, releasecommit__commit=commit)
        .extra(select={"sort": "COALESCE(date_released, date_added)"})
        .order_by("-sort")[0]
    )


def greatest_semver_release(project: Project) -> Release | None:
    return get_semver_releases(project).first()


def get_semver_releases(project: Project) -> QuerySet[Release]:
    semver_cols = Release.SEMVER_COLS_WITH_BUILD_CODE

    qs = (
        Release.objects.filter(projects=project, organization_id=project.organization_id)
        .filter(Q(status=ReleaseStatus.OPEN) | Q(status=None))
        .filter_to_semver()  # type: ignore[attr-defined]
        .annotate_prerelease_column()
        .annotate_build_code_column()
    )
    return qs.order_by(*[f"-{col}" for col in semver_cols])


def handle_is_subscribed(
    is_subscribed: bool,
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    acting_user: RpcUser | User | None,
) -> dict[str, str]:
    # TODO(dcramer): we could make these more efficient by first
    # querying for which `GroupSubscription` rows are present (if N > 2),
    # flipping the flag on those rows, and then creating the missing rows
    for group in group_list:
        # NOTE: Subscribing without an initiating event (assignment,
        # commenting, etc.) clears out the previous subscription reason
        # to avoid showing confusing messaging as a result of this
        # action. It'd be jarring to go directly from "you are not
        # subscribed" to "you were subscribed since you were
        # assigned" just by clicking the "subscribe" button (and you
        # may no longer be assigned to the issue anyway).
        GroupSubscription.objects.update_or_create(
            user_id=acting_user.id if acting_user else None,
            group=group,
            project=project_lookup[group.project_id],
            defaults={"is_active": is_subscribed, "reason": GroupSubscriptionReason.unknown},
        )

    return {"reason": SUBSCRIPTION_REASON_MAP.get(GroupSubscriptionReason.unknown, "unknown")}


def handle_is_bookmarked(
    is_bookmarked: bool,
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    acting_user: RpcUser | User | None,
) -> None:
    """
    Creates bookmarks and subscriptions for a user, or deletes the existing bookmarks and subscriptions.
    """
    group_ids = [group.id for group in group_list]
    if is_bookmarked:
        for group in group_list:
            GroupBookmark.objects.get_or_create(
                project=project_lookup[group.project_id],
                group=group,
                user_id=acting_user.id if acting_user else None,
            )
            if acting_user:
                GroupSubscription.objects.subscribe(
                    subscriber=acting_user,
                    group=group,
                    reason=GroupSubscriptionReason.bookmark,
                )
    elif is_bookmarked is False and acting_user is not None:
        GroupBookmark.objects.filter(
            group__in=group_ids,
            user_id=acting_user.id,
        ).delete()
        if group_list:
            GroupSubscription.objects.filter(
                user_id=acting_user.id,
                group__in=group_ids,
            ).delete()


def handle_has_seen(
    has_seen: bool | None,
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    projects: Sequence[Project],
    acting_user: RpcUser | User | None,
) -> None:
    is_member_map = {
        project.id: (
            project.member_set.filter(user_id=acting_user.id).exists() if acting_user else False
        )
        for project in projects
    }
    user_id = acting_user.id if acting_user else None
    if has_seen:
        for group in group_list:
            if is_member_map.get(group.project_id):
                GroupSeen.objects.update_or_create(
                    group=group,
                    user_id=user_id,
                    project=project_lookup[group.project_id],
                    defaults={"last_seen": django_timezone.now()},
                )
    elif has_seen is False and user_id is not None:
        GroupSeen.objects.filter(
            group__in=[group.id for group in group_list], user_id=user_id
        ).delete()


def handle_priority(
    priority: str,
    group_list: Sequence[Group],
    acting_user: RpcUser | User | None,
    project_lookup: Mapping[int, Project],
) -> None:
    for group in group_list:
        priority_value = PriorityLevel.from_str(priority) if priority else None

        update_priority(
            group=group,
            priority=priority_value,
            sender="manual_update_priority",
            actor=acting_user,
            project=project_lookup[group.project_id],
        )
        group.update(priority_locked_at=django_timezone.now())


def handle_is_public(
    is_public: bool,
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    acting_user: RpcUser | User | None,
) -> str | None:
    """
    Handle the isPublic flag on a group update.

    This deletes the existing share ID and creates a new share ID if isPublic is True.
    We always want to delete an existing share, because triggering an isPublic=True
    when it's already public should trigger regenerating.
    """
    user_id = acting_user.id if acting_user else None
    share_id = None
    for group in group_list:
        if GroupShare.objects.filter(group=group).delete()[0] > 0:
            share_id = None
            Activity.objects.create(
                project=project_lookup[group.project_id],
                group=group,
                type=ActivityType.SET_PRIVATE.value,
                user_id=user_id,
            )

    if is_public:
        for group in group_list:
            share, created = GroupShare.objects.get_or_create(
                project=project_lookup[group.project_id], group=group, user_id=user_id
            )
            if created:
                share_id = share.uuid
                Activity.objects.create(
                    project=project_lookup[group.project_id],
                    group=group,
                    type=ActivityType.SET_PUBLIC.value,
                    user_id=user_id,
                )

    return share_id


def handle_assigned_to(
    assigned_actor: Actor | None,
    assigned_by: str | None,
    integration: str | None,
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    acting_user: RpcUser | User | None,
) -> ActorSerializerResponse | None:
    """
    Handle the assignedTo field on a group update.

    This sets a new assignee or removes existing assignees, and logs the
    manual.issue_assignment analytic.
    """
    assigned_by = (
        assigned_by if assigned_by in ["assignee_selector", "suggested_assignee"] else None
    )
    extra = (
        {"integration": integration}
        if integration in [ActivityIntegration.SLACK.value, ActivityIntegration.MSTEAMS.value]
        else dict()
    )
    if assigned_actor is not None:
        resolved_actor = assigned_actor.resolve()
        for group in group_list:
            assignment = GroupAssignee.objects.assign(
                group, resolved_actor, acting_user, extra=extra
            )
            analytics.record(
                ManualIssueAssignment(
                    organization_id=project_lookup[group.project_id].organization_id,
                    project_id=group.project_id,
                    group_id=group.id,
                    assigned_by=assigned_by,
                    had_to_deassign=assignment["updated_assignment"],
                )
            )
        return serialize(resolved_actor, acting_user, ActorSerializer())
    else:
        for group in group_list:
            GroupAssignee.objects.deassign(group, acting_user)
            analytics.record(
                ManualIssueAssignment(
                    organization_id=project_lookup[group.project_id].organization_id,
                    project_id=group.project_id,
                    group_id=group.id,
                    assigned_by=assigned_by,
                    had_to_deassign=True,
                )
            )
        return None
