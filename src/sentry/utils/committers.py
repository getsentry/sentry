from __future__ import annotations

import operator
from collections import defaultdict
from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from datetime import datetime
from enum import Enum
from functools import reduce
from typing import Annotated, Any, TypedDict

from django.core.cache import cache
from django.db.models import Q

from sentry.api.serializers import serialize
from sentry.api.serializers.models.commit import (
    CommitSerializer,
    CommitSerializerResponse,
    get_users_for_commits,
)
from sentry.api.serializers.release_details_types import Author, NonMappableUser
from sentry.apidocs.descriptions import ApiDescription
from sentry.models.commit import Commit
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.group import Group
from sentry.models.groupowner import GroupOwner, GroupOwnerType, SuspectCommitStrategy
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releasecommit import ReleaseCommit
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.users.services.user.service import user_service
from sentry.utils.event_frames import find_stack_frames, munged_filename_and_frames
from sentry.utils.hashlib import hash_values
from sentry.utils.iterators import chunked
from sentry.utils.query import RangeQuerySetWrapper

PATH_SEPARATORS = frozenset(["/", "\\"])
# Limit the number of commits to batch in a single query to avoid query timeouts
# from large IN clauses combined with complex LIKE conditions
COMMIT_BATCH_SIZE = 50
# Page size for keyset-paginating commit reads so a single release with a huge
# commit history (e.g. a project's first release) doesn't load everything in one query.
COMMIT_QUERY_PAGE_SIZE = 1000


def tokenize_path(path: str) -> Iterator[str]:
    for sep in PATH_SEPARATORS:
        if sep in path:
            # Exclude empty path segments as some repository integrations
            # start their paths with `/` which we want to ignore.
            return reversed([x for x in path.split(sep) if x != ""])
    else:
        return iter([path])


def score_path_match_length(path_a: str, path_b: str) -> int:
    score = 0
    for a, b in zip(tokenize_path(path_a), tokenize_path(path_b)):
        if a.lower() != b.lower():
            break
        score += 1
    return score


def get_frame_paths(event: Event | GroupEvent) -> Sequence[Mapping[str, Any]]:
    return find_stack_frames(event.data)


def release_cache_key(release: Release) -> str:
    return f"release_commits:{release.id}"


def _get_commits(releases: Sequence[Release]) -> Sequence[Commit]:
    commits: list[Commit] = []
    # Releases share commits, dedupe by id since comparing model instances
    # against the whole list gets slow for releases with thousands of commits.
    seen_commit_ids: set[int] = set()

    def add_commit(commit: Commit) -> None:
        if commit.id not in seen_commit_ids:
            seen_commit_ids.add(commit.id)
            commits.append(commit)

    fetched = cache.get_many([release_cache_key(release) for release in releases])
    if fetched:
        missed = []
        for release in releases:
            cached_commits = fetched.get(release_cache_key(release))
            if cached_commits is None:
                missed.append(release)
            else:
                for commit in cached_commits:
                    add_commit(commit)
    else:
        missed = list(releases)

    if missed:
        release_commits = RangeQuerySetWrapper(
            ReleaseCommit.objects.filter(release__in=missed).select_related(
                "commit", "release", "commit__author"
            ),
            step=COMMIT_QUERY_PAGE_SIZE,
        )
        to_cache = defaultdict(list)
        for rc in release_commits:
            to_cache[release_cache_key(rc.release)].append(rc.commit)
            add_commit(rc.commit)
        cache.set_many(to_cache)

    return commits


def _get_commit_file_changes(
    commits: Sequence[Commit], path_name_set: set[str]
) -> Sequence[CommitFileChange]:
    # Get distinct file names and bail if there are no files.
    filenames = {next(tokenize_path(path), None) for path in path_name_set}
    filenames = {path for path in filenames if path is not None}
    if not len(filenames):
        return []

    # build a single query to get all of the commit file that might match the first n frames
    path_query = reduce(operator.or_, (Q(filename__iendswith=path) for path in filenames))

    # Batch commits to avoid query timeouts from large IN clauses
    # combined with complex LIKE conditions
    all_file_changes: list[CommitFileChange] = []
    commit_ids = [c.id for c in commits]

    for batch_commit_ids in chunked(commit_ids, COMMIT_BATCH_SIZE):
        commit_file_change_matches = CommitFileChange.objects.filter(
            path_query, commit_id__in=batch_commit_ids
        )
        all_file_changes.extend(list(commit_file_change_matches))

    return all_file_changes


def _match_commits_paths(
    commit_file_changes: Sequence[CommitFileChange], path_set: set[str]
) -> Mapping[str, Sequence[tuple[Commit, int]]]:
    """
    Match commits to multiple paths at once, batching the commit fetch.
    Returns a mapping of path -> list of (commit, score) tuples.
    """
    path_matches: MutableMapping[str, MutableMapping[int, int]] = {}

    for path in path_set:
        matching_commit_ids: MutableMapping[int, int] = {}
        best_score = 1

        for file_change in commit_file_changes:
            score = score_path_match_length(file_change.filename, path)
            if score > best_score:
                # reset matches for better match.
                best_score = score
                matching_commit_ids = {}
            if score == best_score:
                # skip 1-score matches when file change is longer than 1 token
                if score == 1 and len(list(tokenize_path(file_change.filename))) > 1:
                    continue
                #  we want a list of unique commits that tie for longest match
                matching_commit_ids[file_change.commit_id] = score

        if matching_commit_ids:
            path_matches[path] = matching_commit_ids

    all_commit_ids: set[int] = set()
    for commit_ids in path_matches.values():
        all_commit_ids.update(commit_ids.keys())

    commits_by_id: Mapping[int, Commit] = {}
    if all_commit_ids:
        commits_by_id = {
            c.id: c for c in Commit.objects.filter(id__in=all_commit_ids).select_related("author")
        }

    result: MutableMapping[str, Sequence[tuple[Commit, int]]] = {}
    for path in path_set:
        if path in path_matches:
            result[path] = [
                (commits_by_id[commit_id], score)
                for commit_id, score in path_matches[path].items()
                if commit_id in commits_by_id
            ]
        else:
            result[path] = []

    return result


class AuthorCommits(TypedDict):
    author: Author | None
    commits: Sequence[tuple[Commit, int]]


class AuthorCommitsSerialized(TypedDict):
    group_owner_id: Annotated[int, ApiDescription("ID of the suspect commit record of the issue")]
    author: Annotated[
        Author | None,
        ApiDescription(
            "Author of the commits: a Sentry user when the email matches one, otherwise the name and email from the commit"
        ),
    ]
    commits: Annotated[
        Sequence[CommitSerializerResponse],
        ApiDescription("The author's suspect commits, without their author"),
    ]


class AnnotatedFrame(TypedDict):
    frame: str
    commits: Sequence[tuple[Commit, int]]


class SuspectCommitType(Enum):
    """Used to distinguish old suspect commits from the newer commits obtained via the commit_context."""

    RELEASE_COMMIT = "via commit in release"
    INTEGRATION_COMMIT = "via SCM integration"


def _get_serialized_committers_from_group_owners(
    project: Project, group_id: int
) -> Sequence[AuthorCommitsSerialized] | None:
    """
    Shared helper to fetch and serialize committers from GroupOwner commit context.

    Returns:
        - None if there are no GroupOwner rows (callers may choose to fallback)
        - [] if there are GroupOwner rows but no valid commit/author mapping
        - Non-empty Sequence when a valid owner/commit is found
    """
    group_owners = GroupOwner.objects.filter(
        group_id=group_id,
        project=project,
        organization_id=project.organization_id,
        type=GroupOwnerType.SUSPECT_COMMIT.value,
        context__isnull=False,
    ).order_by("-date_added")

    if len(group_owners) == 0:
        return None

    owner = next(filter(lambda go: go.context.get("commitId"), group_owners), None)
    if not owner:
        return []

    try:
        commit = Commit.objects.get(id=owner.context["commitId"])
    except Commit.DoesNotExist:
        return []
    commit_author = commit.author

    if not commit_author:
        return []

    author: NonMappableUser = {"email": commit_author.email, "name": commit_author.name}
    if owner.user_id is not None:
        serialized_owners = user_service.serialize_many(filter={"user_ids": [owner.user_id]})
        # No guarantee that just because the user_id is set that the value exists, so we still have to check
        if serialized_owners:
            author = serialized_owners[0]

    # Map the suspect commit strategy to the appropriate type
    strategy = owner.context.get("suspectCommitStrategy")
    if strategy == SuspectCommitStrategy.RELEASE_BASED:
        suspect_commit_type = SuspectCommitType.RELEASE_COMMIT.value
    else:
        # Default to SCM integration for SCM_BASED or any other/unknown strategy
        suspect_commit_type = SuspectCommitType.INTEGRATION_COMMIT.value

    return [
        {
            "group_owner_id": owner.id,
            "author": author,
            "commits": [
                serialize(
                    commit,
                    serializer=CommitSerializer(
                        exclude=["author"],
                        type=suspect_commit_type,
                    ),
                )
            ],
        }
    ]


def _get_committers(
    annotated_frames: Sequence[AnnotatedFrame],
    commits: Sequence[tuple[Commit, int]],
) -> Sequence[AuthorCommits]:
    # extract the unique committers and return their serialized sentry accounts
    committers: MutableMapping[int, int] = defaultdict(int)

    # organize them by this heuristic (first frame is worth 5 points, second is worth 4, etc.)
    limit = 5
    for annotated_frame in annotated_frames:
        if limit == 0:
            break
        for commit, score in annotated_frame["commits"]:
            if not commit.author_id:
                continue
            committers[commit.author_id] += limit
            limit -= 1
            if limit == 0:
                break

    author_users: Mapping[str, Author] = get_users_for_commits([c for c, _ in commits])
    return [
        {
            "author": author_users.get(str(author_id)),
            "commits": [
                (commit, score) for (commit, score) in commits if commit.author_id == author_id
            ],
        }
        for author_id, _ in sorted(committers.items(), key=operator.itemgetter(1))
    ]


def get_previous_releases(
    project: Project, start_version: str, limit: int = 5
) -> Any | Sequence[Release]:
    # given a release version + project, return the previous
    # `limit` releases (includes the release specified by `version`)
    key = "get_previous_releases:1:%s" % hash_values([project.id, start_version, limit])
    rv = cache.get(key)
    if rv is None:
        try:
            first_release = Release.objects.filter(
                organization_id=project.organization_id, version=start_version, projects=project
            ).get()
        except Release.DoesNotExist:
            rv = []
        else:
            start_date = first_release.date_released or first_release.date_added

            # XXX: This query could be very inefficient for projects with a large
            # number of releases. To work around this, we only check 100 releases
            # ordered by highest release id, which is generally correlated with
            # most recent releases for a project. This isn't guaranteed to be correct,
            # since `date_released` could end up out of order, but should be close
            # enough for what we need this for with suspect commits.
            # To make this better, we should denormalize the coalesce of date_released
            # and date_added onto `ReleaseProject`, which would have benefits for other
            # similar queries.
            rv = list(
                Release.objects.raw(
                    """
                        SELECT sr.*
                        FROM sentry_release as sr
                        INNER JOIN (
                            SELECT release_id
                            FROM sentry_release_project
                            WHERE project_id = %s
                            AND sentry_release_project.release_id <= %s
                            ORDER BY release_id desc
                            LIMIT 100
                        ) AS srp ON (sr.id = srp.release_id)
                        WHERE sr.organization_id = %s
                        AND coalesce(sr.date_released, sr.date_added) <= %s
                        ORDER BY coalesce(sr.date_released, sr.date_added) DESC
                        LIMIT %s;
                    """,
                    [project.id, first_release.id, project.organization_id, start_date, limit],
                )
            )
        cache.set(key, rv, 60)
    return rv


def _get_group_releases(project: Project, group_id: int) -> Sequence[Release]:
    """Return the group's first-seen release and the few releases before it.

    Raises:
        Release.DoesNotExist: when the group has no first release or no previous releases.
    """
    group = Group.objects.get_from_cache(id=group_id)

    first_release_version = group.get_first_release()
    if not first_release_version:
        raise Release.DoesNotExist

    releases = get_previous_releases(project, first_release_version)
    if not releases:
        raise Release.DoesNotExist

    return releases


def _get_group_release_commits(project: Project, group_id: int) -> Sequence[Commit]:
    """Fetch commits from the group's first-seen release and the few releases before it.

    Raises:
        Release.DoesNotExist: when the group has no first release or no previous releases.
        Commit.DoesNotExist: when the releases contain no commits.
    """
    commits = _get_commits(_get_group_releases(project, group_id))
    if not commits:
        raise Commit.DoesNotExist

    return commits


def get_event_file_committers(
    project: Project,
    group_id: int,
    event_frames: Sequence[Mapping[str, Any]],
    event_platform: str | None,
    frame_limit: int = 25,
    sdk_name: str | None = None,
) -> Sequence[AuthorCommits]:
    commits = _get_group_release_commits(project, group_id)

    frames = event_frames or []
    munged = munged_filename_and_frames(event_platform, frames, "munged_filename", sdk_name)
    if munged:
        frames = munged[1]
    app_frames = [frame for frame in frames if frame and frame.get("in_app")][-frame_limit:]
    if not app_frames:
        app_frames = [frame for frame in frames][-frame_limit:]

    # TODO(maxbittker) return this set instead of annotated frames
    # XXX(dcramer): frames may not define a filepath. For example, in Java its common
    # to only have a module name/path
    path_set = {
        str(f) for f in (get_stacktrace_path_from_event_frame(frame) for frame in app_frames) if f
    }

    file_changes: Sequence[CommitFileChange] = (
        _get_commit_file_changes(commits, path_set) if path_set else []
    )

    commit_path_matches: Mapping[str, Sequence[tuple[Commit, int]]] = (
        _match_commits_paths(file_changes, path_set) if file_changes else {}
    )

    annotated_frames: Sequence[AnnotatedFrame] = [
        {
            "frame": str(frame),
            "commits": commit_path_matches.get(
                str(get_stacktrace_path_from_event_frame(frame)),
                [],
            ),
        }
        for frame in app_frames
    ]

    relevant_commits: Sequence[tuple[Commit, int]] = [
        match for matches in commit_path_matches.values() for match in matches
    ]

    return _get_committers(annotated_frames, relevant_commits)


def get_release_commit_candidates(
    project: Project,
    group_id: int,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 500,
) -> Sequence[Commit]:
    """Candidate commits shipped around when the group first appeared.

    Returns the commits from the group's first-seen release and the few releases
    before it (the same pool the release-based suspect-commit scoring runs over),
    newest-first, optionally restricted to a ``[since, until]`` window. Unlike the
    suspect commit, these are NOT filtered to the stacktrace frames, so they surface
    regressions in code that does not appear in the trace.

    The ``[since, until]`` window, ordering, and ``limit`` are all applied at the
    query level so the database bounds the result set rather than materializing every
    commit in the releases. ``limit`` defaults to a wide guardrail (500) so it acts as
    a backstop against a pathological release blowing up the payload, not as a precision
    filter that risks dropping the commit to blame. Returns ``[]`` when the group has
    no associated releases.
    """
    try:
        releases = _get_group_releases(project, group_id)
    except Release.DoesNotExist:
        return []

    commit_qs = Commit.objects.filter(releasecommit__release__in=releases).select_related("author")
    if since is not None:
        commit_qs = commit_qs.filter(date_added__gte=since)
    if until is not None:
        commit_qs = commit_qs.filter(date_added__lte=until)

    return list(commit_qs.distinct().order_by("-date_added")[:limit])


def get_serialized_committers(project: Project, group_id: int) -> Sequence[AuthorCommitsSerialized]:
    result = _get_serialized_committers_from_group_owners(project, group_id)
    if result is None:
        return []
    return result


def get_serialized_event_file_committers(
    project: Project,
    event: Event | GroupEvent,
) -> Sequence[AuthorCommitsSerialized]:
    if event.group_id is None:
        return []
    result = _get_serialized_committers_from_group_owners(project, event.group_id)
    if result is not None:
        return result
    else:
        return []


def dedupe_commits(
    commits: Sequence[MutableMapping[str, Any]],
) -> Sequence[MutableMapping[str, Any]]:
    return list({c["id"]: c for c in commits}.values())


def get_stacktrace_path_from_event_frame(frame: Mapping[str, Any]) -> str | None:
    """
    Returns the filepath from a stacktrace's frame.
    frame: Event frame
    """
    return frame.get("munged_filename") or frame.get("filename") or frame.get("abs_path")
