from __future__ import annotations

import itertools
import logging
import re
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import datetime
from typing import Any, TypedDict

from django.db import IntegrityError, router
from django.db.models import Q

from sentry import features, options
from sentry.constants import ObjectStatus
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
    SCMResolutionHaltReason,
)
from sentry.issues import grouptype
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource, action_context_scope
from sentry.locks import locks
from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.commitauthor import COMMIT_AUTHOR_EMAIL_LENGTH, CommitAuthor
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.grouphistory import GroupHistoryStatus, record_group_history
from sentry.models.release import Release
from sentry.models.releases.exceptions import ReleaseCommitError
from sentry.signals import issue_resolved
from sentry.types.activity import ActivityType
from sentry.users.services.user import RpcUser
from sentry.utils import metrics
from sentry.utils.db import atomic_transaction
from sentry.utils.retries import TimedRetryPolicy
from sentry.utils.strings import truncatechars

logger = logging.getLogger(__name__)
from sentry.integrations.tasks.kick_off_status_syncs import kick_off_status_syncs
from sentry.models.group import Group, GroupStatus
from sentry.models.grouplink import GroupLink
from sentry.models.groupresolution import GroupResolution
from sentry.models.pullrequest import PullRequest
from sentry.models.releasecommit import ReleaseCommit
from sentry.models.releaseheadcommit import ReleaseHeadCommit
from sentry.models.repository import Repository
from sentry.plugins.providers.integration_repository import (
    CommitPatchFile,
    IntegrationRepositoryProvider,
)


class _CommitDataKwargs(TypedDict, total=False):
    author: CommitAuthor
    message: str
    date_added: datetime


class _CommitData(TypedDict, total=False):
    id: str
    repository: str
    author_email: str | None
    author_name: str
    message: str
    timestamp: datetime
    patch_set: Sequence[CommitPatchFile]
    _normalized_email: str
    repo_model: Repository
    author_model: CommitAuthor | None


def set_commits(release: Release, commit_list: list[_CommitData]) -> None:
    commit_list.sort(key=lambda commit: commit.get("timestamp", 0), reverse=True)

    commit_list = [
        c
        for c in commit_list
        if not IntegrationRepositoryProvider.should_ignore_commit(c.get("message", ""))
    ]
    commit_list = _keep_newest_commits(release, commit_list)

    lock_key = Release.get_lock_key(release.organization_id, release.id)
    # Acquire the lock for a maximum of 10 minutes
    lock = locks.get(lock_key, duration=10 * 60, name="release_set_commits")
    if lock.locked():
        # Signal failure to the consumer rapidly. This aims to prevent the number
        # of timeouts and prevent web worker exhaustion when customers create
        # the same release rapidly for different projects.
        raise ReleaseCommitError

    with TimedRetryPolicy(10)(lock.acquire):
        create_repositories(commit_list, release)
        create_commit_authors(commit_list, release)
        # upserts stay outside the swap transaction: inside it, each one would open savepoints
        commits = [upsert_commit(data, release) for data in commit_list]

        with atomic_transaction(using=router.db_for_write(type(release))):
            head_commit_by_repo, commit_author_by_commit = set_commits_on_release(
                release, commit_list, commits
            )

    fill_in_missing_release_head_commits(release, head_commit_by_repo)

    with action_context_scope(source=ActionSource.SYSTEM, actor=SYSTEM_ACTOR):
        update_group_resolutions(release, commit_author_by_commit)


def _keep_newest_commits(release: Release, commit_list: list[_CommitData]) -> list[_CommitData]:
    """
    Each commit costs several queries, all issued while holding the release lock
    and usually inside a web request, so the list has to be bounded. Expects
    `commit_list` sorted newest first.
    """
    max_commits = options.get("releases.set-commits.max-commits")
    if len(commit_list) <= max_commits:
        return commit_list

    logger.info(
        "set_commits.truncated",
        extra={
            "organization_id": release.organization_id,
            "release_id": release.id,
            "original_count": len(commit_list),
            "truncated_count": max_commits,
        },
    )
    metrics.incr("set_commits.truncated")
    return commit_list[:max_commits]


@metrics.wraps("set_commits_on_release")
def set_commits_on_release(
    release: Release, commit_list: list[_CommitData], commits: list[Commit]
) -> tuple[dict[int, int], dict[int, CommitAuthor | None]]:
    # TODO(dcramer): would be good to optimize the logic to avoid these
    # deletes but not overly important
    ReleaseCommit.objects.filter(release=release).delete()

    commit_author_by_commit = {}
    head_commit_by_repo: dict[int, int] = {}
    release_commits = []

    latest_commit = None
    for idx, (data, commit) in enumerate(zip(commit_list, commits, strict=True)):
        if idx == 0:
            latest_commit = commit

        commit_author_by_commit[commit.id] = commit.author
        head_commit_by_repo.setdefault(data["repo_model"].id, commit.id)
        release_commits.append(
            ReleaseCommit(
                organization_id=release.organization_id,
                release=release,
                commit=commit,
                order=idx,
            )
        )

    ReleaseCommit.objects.bulk_create(release_commits, ignore_conflicts=True, batch_size=100)

    if latest_commit is None:
        last_commit_id = None
    else:
        last_commit_id = latest_commit.id

    author_ids = list(
        ReleaseCommit.objects.filter(release=release, commit__author_id__isnull=False)
        .values_list("commit__author_id", flat=True)
        .distinct()
    )
    if features.has("organizations:release-commit-coauthors", release.organization):
        author_ids = list(
            dict.fromkeys([*author_ids, *_get_coauthor_ids(release.organization_id, commits)])
        )

    release.update(
        commit_count=len(commit_list),
        authors=[str(a_id) for a_id in author_ids],
        last_commit_id=last_commit_id,
    )
    return head_commit_by_repo, commit_author_by_commit


_TRAILER_LINE_RE = re.compile(r"^[A-Za-z0-9-]+[ \t]*:.+|^\(cherry picked from commit [0-9a-f]+\)$")
_COAUTHOR_TRAILER_RE = re.compile(
    r"^co-authored-by:[ \t]*([^<]*?)[ \t]*<([^<>\s]+@[^<>\s]+)>[ \t]*$", re.IGNORECASE
)
_GITHUB_NOREPLY_RE = re.compile(r"^(?:\d+\+)?([^@+]+)@users\.noreply\.github\.com$", re.IGNORECASE)
_MAX_COAUTHORS_PER_COMMIT = 10


def _coauthors(message: str) -> list[tuple[str, str]]:
    """
    Read `Co-authored-by` names and emails from the trailer block only, as Git
    and GitHub do.

    The trailer block is the last paragraph, and every line in it is a trailer.
    A trailer quoted higher up, such as in a revert message, credits nobody. The
    subject paragraph is never a trailer block.
    """
    trailers = []
    lines = message.rstrip().splitlines()
    for line in reversed(lines):
        if not _TRAILER_LINE_RE.match(line):
            break
        trailers.append(line)
    if len(trailers) == len(lines):
        return []
    trailers.reverse()
    return [
        (match.group(1), match.group(2))
        for line in trailers
        if (match := _COAUTHOR_TRAILER_RE.match(line.rstrip()))
    ]


def _get_coauthor_ids(organization_id: int, commits: Sequence[Commit]) -> list[int]:
    """
    Return the commit authors named in the commits' `Co-authored-by` trailers,
    creating the ones Sentry does not know yet.

    Bots open pull requests for people and credit them only in trailers, so the
    commit author alone misses the people who made the change. When every pull
    request in a repository comes from a bot, its people never author a commit
    either, so the trailer is the only place Sentry can learn about them. A
    commit message can list any number of addresses, so only the first
    `_MAX_COAUTHORS_PER_COMMIT` trailers of each commit count.

    A GitHub noreply address also matches by login. GitHub gives one account
    both `login@` and `<id>+login@` noreply addresses, so a trailer in either
    form matches the stored `login@` form too. The push webhook files authors
    whose GitHub identity it resolves under their real email with a
    `github:<login>` external id. Only that email resolves to a Sentry user, so it
    replaces any noreply author the same login left from before. GitHub logins
    ignore case, and a trailer can spell one differently from the stored id.
    """
    names_by_email: dict[str, str] = {}
    logins: set[str] = set()
    for commit in commits:
        for name, email in _coauthors(commit.message or "")[:_MAX_COAUTHORS_PER_COMMIT]:
            if len(email) > COMMIT_AUTHOR_EMAIL_LENGTH:
                continue
            names_by_email.setdefault(email.lower(), name[:128])
            if noreply := _GITHUB_NOREPLY_RE.match(email):
                logins.add(noreply.group(1).lower())

    if not names_by_email:
        return []

    emails = set(names_by_email)
    emails.update(f"{login}@users.noreply.github.com" for login in logins)
    matches = Q(email__in=emails)
    for login in logins:
        matches |= Q(external_id__iexact=f"github:{login}")
    authors = list(
        CommitAuthor.objects.filter(matches, organization_id=organization_id)
        .order_by("id")
        .values_list("id", "email", "external_id")
    )

    known_emails = {email.lower() for _, email, _ in authors}
    known_logins = {
        external_id.removeprefix("github:").lower()
        for _, _, external_id in authors
        if external_id and external_id.startswith("github:")
    } | {
        noreply.group(1).lower()
        for _, email, _ in authors
        if (noreply := _GITHUB_NOREPLY_RE.match(email))
    }
    new_emails = [
        email
        for email in names_by_email
        if email not in known_emails
        and not (
            (noreply := _GITHUB_NOREPLY_RE.match(email))
            and noreply.group(1).lower() in known_logins
        )
    ]
    if new_emails:
        CommitAuthor.objects.bulk_create(
            [
                CommitAuthor(
                    organization_id=organization_id,
                    email=email,
                    name=names_by_email[email] or None,
                )
                for email in new_emails
            ],
            ignore_conflicts=True,
        )
        authors += (
            CommitAuthor.objects.filter(organization_id=organization_id, email__in=new_emails)
            .order_by("id")
            .values_list("id", "email", "external_id")
        )

    resolved_logins = {
        external_id.removeprefix("github:").lower()
        for _, email, external_id in authors
        if external_id and external_id.startswith("github:") and not _GITHUB_NOREPLY_RE.match(email)
    }
    return [
        author_id
        for author_id, email, _ in authors
        if not (
            (noreply := _GITHUB_NOREPLY_RE.match(email))
            and noreply.group(1).lower() in resolved_logins
        )
    ]


def upsert_commit(data: _CommitData, release: Release) -> Commit:
    repo = data["repo_model"]
    author = data["author_model"]

    commit_data: _CommitDataKwargs = {}

    # Update/set message and author if they are provided.
    if author is not None:
        commit_data["author"] = author
    if "message" in data:
        commit_data["message"] = data["message"]
    if "timestamp" in data:
        commit_data["date_added"] = data["timestamp"]

    # the commit and the receiver's issue links commit together; a retry skips an unchanged message
    with atomic_transaction(using=router.db_for_write(Commit)):
        commit, created = Commit.objects.get_or_create(
            organization_id=release.organization_id,
            repository_id=repo.id,
            key=data["id"],
            defaults=commit_data,
        )
        if not created and any(getattr(commit, key) != value for key, value in commit_data.items()):
            commit.update(**commit_data)

    patch_set = data.get("patch_set")
    if patch_set is None:
        patch_set = []
    if patch_set:
        CommitFileChange.objects.bulk_create(
            [
                CommitFileChange(
                    organization_id=release.organization.id,
                    commit_id=commit.id,
                    filename=patched_file["path"],
                    type=patched_file["type"],
                )
                for patched_file in patch_set
            ],
            ignore_conflicts=True,
            batch_size=100,
        )

    return commit


def fill_in_missing_release_head_commits(
    release: Release, head_commit_by_repo: dict[int, int]
) -> None:
    # fill any missing ReleaseHeadCommit entries
    for repo_id, commit_id in head_commit_by_repo.items():
        try:
            with atomic_transaction(using=router.db_for_write(ReleaseHeadCommit)):
                ReleaseHeadCommit.objects.create(
                    organization_id=release.organization_id,
                    release_id=release.id,
                    repository_id=repo_id,
                    commit_id=commit_id,
                )
        except IntegrityError:
            pass


def update_group_resolutions(
    release: Release, commit_author_by_commit: dict[int, CommitAuthor | None]
) -> None:
    release_commits = list(
        ReleaseCommit.objects.filter(release=release)
        .select_related("commit")
        .values("commit_id", "commit__key", "commit__repository_id")
    )
    release_project_ids = list(release.projects.values_list("id", flat=True))

    commit_resolutions = list(
        GroupLink.objects.filter(
            project_id__in=release_project_ids,
            linked_type=GroupLink.LinkedType.commit,
            linked_id__in=[rc["commit_id"] for rc in release_commits],
        ).values_list("group_id", "linked_id")
    )

    # repository_id is fetched here so we don't need a second PullRequest query
    # below to resolve providers (pull_request_resolutions is always a subset).
    pr_repo_ids = dict(
        PullRequest.objects.filter(
            merge_commit_sha__in=[rc["commit__key"] for rc in release_commits],
            organization_id=release.organization_id,
        ).values_list("id", "repository_id")
    )
    pr_ids_by_merge_commit = list(pr_repo_ids.keys())

    pull_request_resolutions = list(
        GroupLink.objects.filter(
            project_id__in=release_project_ids,
            relationship=GroupLink.Relationship.resolves,
            linked_type=GroupLink.LinkedType.pull_request,
            linked_id__in=pr_ids_by_merge_commit,
        ).values_list("group_id", "linked_id")
    )

    pr_authors = list(
        PullRequest.objects.filter(
            id__in=[prr[1] for prr in pull_request_resolutions]
        ).select_related("author")
    )

    pr_authors_dict = {pra.id: pra.author for pra in pr_authors}

    # Map each resolved group to the (normalized) provider of the commit/PR that
    # resolved it, so the issue_resolved analytics event records e.g. "github".
    # commit -> repository_id comes for free from the select_related above;
    # pr -> repository_id was already collected in pr_repo_ids above.
    commit_repo_ids = {rc["commit_id"]: rc["commit__repository_id"] for rc in release_commits}
    repo_details = {
        repo_id: (provider, integration_id)
        for repo_id, provider, integration_id in Repository.objects.filter(
            id__in=set(commit_repo_ids.values()) | set(pr_repo_ids.values())
        ).values_list("id", "provider", "integration_id")
    }
    repo_providers = {
        repo_id: provider for repo_id, (provider, _integration_id) in repo_details.items()
    }
    # Iterate PRs first, commits second, so a commit-derived provider wins when a
    # group is resolved by both. The repo_id guards prevent a repo-less link from
    # overwriting a valid provider with None.
    provider_by_group: dict[int, str | None] = {}
    for group_id, pr_id in pull_request_resolutions:
        if (repo_id := pr_repo_ids.get(pr_id)) is not None:
            provider_by_group[group_id] = normalize_provider_key(repo_providers.get(repo_id))
    for group_id, commit_id in commit_resolutions:
        if (repo_id := commit_repo_ids.get(commit_id)) is not None:
            provider_by_group[group_id] = normalize_provider_key(repo_providers.get(repo_id))

    # Map each resolved group to the commit that resolved it, so the
    # issue_resolved analytics event records the commit id. Commit resolutions
    # carry the commit id directly; PR resolutions are mapped through the PR's
    # merge_commit_sha to the matching release commit (no extra query needed,
    # since PRs were already filtered by merge_commit_sha above). PRs are
    # iterated first so a direct commit resolution wins when a group has both.
    commit_id_by_group: dict[int, int] = {}
    commit_id_by_commit_key = {rc["commit__key"]: rc["commit_id"] for rc in release_commits}
    pr_merge_sha = {pra.id: pra.merge_commit_sha for pra in pr_authors}
    for group_id, pr_id in pull_request_resolutions:
        merge_sha = pr_merge_sha.get(pr_id)
        pr_commit_id = commit_id_by_commit_key.get(merge_sha) if merge_sha is not None else None
        if pr_commit_id is not None:
            commit_id_by_group[group_id] = pr_commit_id
    for group_id, commit_id in commit_resolutions:
        commit_id_by_group[group_id] = commit_id

    user_by_author: dict[CommitAuthor | None, RpcUser | None] = {None: None}

    resolution_attempts = list(
        itertools.chain(
            (
                (
                    group_id,
                    commit_author_by_commit.get(commit_id),
                    SCMIntegrationInteractionType.RESOLVE_ISSUE_VIA_COMMIT,
                    commit_repo_ids.get(commit_id),
                )
                for group_id, commit_id in commit_resolutions
            ),
            (
                (
                    group_id,
                    pr_authors_dict.get(pr_id),
                    SCMIntegrationInteractionType.RESOLVE_ISSUE_VIA_PR,
                    pr_repo_ids.get(pr_id),
                )
                for group_id, pr_id in pull_request_resolutions
            ),
        )
    )
    group_project_lookup = dict(
        Group.objects.filter(
            id__in=[
                group_id for group_id, _author, _interaction_type, _repo_id in resolution_attempts
            ]
        )
        .exclude(
            type__in=[
                group_type.type_id
                for group_type in grouptype.registry.all()
                if not group_type.enable_user_resolution
            ]
        )
        .values_list("id", "project_id")
    )

    for group_id, author, interaction_type, repo_id in resolution_attempts:
        if group_id not in group_project_lookup:
            continue

        if author is not None and author not in user_by_author:
            try:
                user_by_author[author] = author.find_users()[0]
            except IndexError:
                user_by_author[author] = None
        actor = user_by_author[author]

        provider, integration_id = (
            repo_details.get(repo_id, (None, None)) if repo_id is not None else (None, None)
        )
        normalized_provider = normalize_provider_key(provider)
        event = (
            SCMIntegrationInteractionEvent(
                interaction_type=interaction_type,
                provider_key=normalized_provider,
                organization_id=release.organization_id,
                integration_id=integration_id,
            )
            if interaction_type is not None and normalized_provider is not None
            else None
        )
        lifecycle_context = (
            event.capture(assume_success=False) if event is not None else nullcontext()
        )
        with lifecycle_context as lifecycle:
            with atomic_transaction(
                using=(
                    router.db_for_write(GroupResolution),
                    router.db_for_write(Group),
                    router.db_for_write(Activity),
                )
            ):
                resolution, created = GroupResolution.objects.update_or_create(
                    group_id=group_id,
                    defaults={
                        "release": release,
                        "type": GroupResolution.Type.in_release,
                        "status": GroupResolution.Status.resolved,
                        "actor_id": actor.id if actor is not None else None,
                    },
                )
                group = Group.objects.get(id=group_id)
                was_already_resolved = group.status == GroupStatus.RESOLVED
                # Every resolution needs a matching activity keyed on its id. Gate on that
                # invariant, not on the status transition: an already-resolved group whose
                # resolution gets re-pointed at a new release (e.g. its commit ships in a
                # later release) still needs a fresh activity for the new release.
                should_create_resolution_activity = (
                    created
                    or not Activity.objects.filter(
                        group=group,
                        type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
                        ident=resolution.id,
                    ).exists()
                )
                group.update(status=GroupStatus.RESOLVED, substatus=None)
                if should_create_resolution_activity:
                    activity_data: dict[str, Any] = {"version": release.version}
                    resolution_commit_id = commit_id_by_group.get(group_id)
                    if resolution_commit_id is not None:
                        activity_data["commit"] = resolution_commit_id
                    Activity.objects.create(
                        project_id=group.project_id,
                        group=group,
                        type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
                        user_id=actor.id if actor is not None else None,
                        ident=resolution.id,
                        data=activity_data,
                    )
                record_group_history(group, GroupHistoryStatus.RESOLVED, actor=actor)

                metrics.incr("group.resolved", instance="in_commit", skip_internal=True)

            if lifecycle is not None:
                if was_already_resolved:
                    lifecycle.record_halt(SCMResolutionHaltReason.ISSUE_ALREADY_RESOLVED)
                else:
                    lifecycle.record_success()

        issue_resolved.send_robust(
            organization_id=release.organization_id,
            user=actor,
            group=group,
            project=group.project,
            resolution_type="with_commit",
            provider=provider_by_group.get(group_id),
            commit_id=commit_id_by_group.get(group_id),
            sender=type(release),
        )

        kick_off_status_syncs.apply_async(
            kwargs={"project_id": group_project_lookup[group_id], "group_id": group_id}
        )


def normalize_provider_key(provider: str | None) -> str | None:
    """Strip the ``integrations:`` prefix so a repository provider like
    ``integrations:github`` becomes the short key ``github``."""
    return provider.removeprefix("integrations:") if provider else None


def create_commit_authors(commit_list: list[_CommitData], release: Release) -> None:
    # Collect unique emails and their author data
    author_data_by_email = {}
    for data in commit_list:
        author_email = data.get("author_email")
        if author_email is None and data.get("author_name"):
            author_email = (
                re.sub(r"[^a-zA-Z0-9\-_\.]*", "", data["author_name"]).lower() + "@localhost"
            )

        author_email = truncatechars(author_email, COMMIT_AUTHOR_EMAIL_LENGTH)
        if author_email:
            # Lowercase to match CommitAuthorManager.get_or_create behavior
            author_email = author_email.lower()

            # Store normalized email back in data for later lookup
            data["_normalized_email"] = author_email

            if author_email not in author_data_by_email:
                author_data_by_email[author_email] = {"name": data.get("author_name")}

    if not author_data_by_email:
        # No authors to process, set all to None
        for data in commit_list:
            data["author_model"] = None
        return

    # Batch fetch existing authors
    existing_authors = {
        author.email: author
        for author in CommitAuthor.objects.filter(
            organization_id=release.organization_id,
            email__in=author_data_by_email.keys(),
        )
    }

    # Identify authors needing creation
    emails_to_create = set(author_data_by_email.keys()) - set(existing_authors.keys())

    if emails_to_create:
        # Batch create missing authors
        authors_to_create = [
            CommitAuthor(
                organization_id=release.organization_id,
                email=email,
                name=author_data_by_email[email]["name"],
            )
            for email in emails_to_create
        ]
        CommitAuthor.objects.bulk_create(authors_to_create, ignore_conflicts=True)

        # Re-fetch to get IDs (needed because bulk_create with ignore_conflicts
        # doesn't populate IDs on PostgreSQL for conflicting rows)
        newly_created = CommitAuthor.objects.filter(
            organization_id=release.organization_id,
            email__in=emails_to_create,
        )
        for author in newly_created:
            existing_authors[author.email] = author

    # Batch update names where needed
    authors_to_update = []
    for email, author in existing_authors.items():
        expected_name = author_data_by_email[email]["name"]
        if author.name != expected_name:
            author.name = expected_name
            authors_to_update.append(author)

    if authors_to_update:
        CommitAuthor.objects.bulk_update(authors_to_update, ["name"])

    # Assign author models to commit data
    for data in commit_list:
        author_email = data.pop("_normalized_email", None)
        data["author_model"] = existing_authors.get(author_email) if author_email else None


def create_repositories(commit_list: list[_CommitData], release: Release) -> None:
    repos = {}
    for data in commit_list:
        repo_name = data.get("repository") or f"organization-{release.organization_id}"
        if repo_name not in repos:
            repo = (
                Repository.objects.filter(
                    organization_id=release.organization_id,
                    name=repo_name,
                    status=ObjectStatus.ACTIVE,
                )
                .order_by("-pk")
                .first()
            )

            if repo is None:
                repo = Repository.objects.create(
                    organization_id=release.organization_id,
                    name=repo_name,
                )

            repos[repo_name] = repo
        else:
            repo = repos[repo_name]

        data["repo_model"] = repo
