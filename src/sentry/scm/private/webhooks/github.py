import logging
from typing import Literal, Optional, assert_never

import msgspec
from scm.providers.github.provider import GITHUB_CONCLUSION_MAP, GITHUB_STATUS_MAP
from scm.types import (
    CheckRunAction,
    CheckSuiteAction,
    CommentAction,
    EventTypeHint,
    PullRequestAction,
    PullRequestReviewAction,
    PullRequestReviewState,
)

# Raw GitHub Checks-API enum values, normalized to BuildStatus/BuildConclusion
# via GITHUB_STATUS_MAP/GITHUB_CONCLUSION_MAP.
GitHubCheckStatus = Literal["queued", "requested", "waiting", "pending", "in_progress", "completed"]
GitHubCheckConclusion = Literal[
    "success",
    "failure",
    "neutral",
    "cancelled",
    "skipped",
    "timed_out",
    "action_required",
    "startup_failure",
    "stale",
]

GITHUB_CHECK_SUITE_CONCLUSION_MAP = {**GITHUB_CONCLUSION_MAP, "startup_failure": "failure"}

from sentry.integrations.github.utils import is_github_bot_login
from sentry.scm.types import (
    CheckRunEvent,
    CheckSuiteEvent,
    CommentEvent,
    EventType,
    PullRequestEvent,
    PullRequestReviewEvent,
    SubscriptionEvent,
)

logger = logging.getLogger(__name__)

# Remaining types in use:
#   * "installation"
#   * "installation_repositories"
#   * "issues"
#   * "pull_request_review_comment"
#   * "push"


class GitHubUser(msgspec.Struct):
    id: int
    login: str  # Username
    type: str | None = None


class GitHubCheckRunEvent(msgspec.Struct, gc=False):
    action: CheckRunAction
    check_run: "GitHubCheckRun"


class GitHubCheckRun(msgspec.Struct, gc=False):
    external_id: str
    html_url: str


class GitHubIssueCommentEvent(msgspec.Struct, gc=False):
    action: CommentAction
    comment: "GitHubIssueComment"
    issue: "GitHubIssue"


class GitHubIssueComment(msgspec.Struct, gc=False):
    id: int
    user: GitHubUser | None
    body: str | None = None


class GitHubIssueCommentPullRequest(msgspec.Struct, gc=False):
    pass


class GitHubIssue(msgspec.Struct, gc=False):
    number: int
    pull_request: GitHubIssueCommentPullRequest | None = None


class GitHubPullRequestEvent(msgspec.Struct, gc=False):
    action: PullRequestAction
    number: int
    pull_request: "GitHubPullRequest"


class GitHubPullRequest(msgspec.Struct, gc=False):
    body: str | None
    head: "GitHubPullRequestHead"
    base: "GitHubPullRequestBase"
    merge_commit_sha: str | None
    title: str
    user: GitHubUser
    draft: bool = False
    merged: bool | None = None


class GitHubPullRequestBase(msgspec.Struct, gc=False):
    ref: str
    repo: "GitHubPullRequestRepo"
    sha: str


class GitHubPullRequestHead(msgspec.Struct, gc=False):
    ref: str
    repo: Optional["GitHubPullRequestRepo"]
    sha: str


class GitHubPullRequestRepo(msgspec.Struct, gc=False):
    id: int
    private: bool


class GitHubCheckSuiteEvent(msgspec.Struct, gc=False):
    action: CheckSuiteAction
    check_suite: "GitHubCheckSuite"


class GitHubCheckSuitePullRequest(msgspec.Struct, gc=False):
    id: int
    number: int


class GitHubCheckSuite(msgspec.Struct, gc=False):
    id: int
    status: GitHubCheckStatus
    conclusion: GitHubCheckConclusion | None
    pull_requests: list[GitHubCheckSuitePullRequest]


class GitHubPullRequestReviewEvent(msgspec.Struct, gc=False):
    action: PullRequestReviewAction
    review: "GitHubReview"
    pull_request: "GitHubPullRequestReviewPullRequest"


class GitHubPullRequestReviewPullRequest(msgspec.Struct, gc=False):
    id: int
    number: int


class GitHubReview(msgspec.Struct, gc=False):
    id: int
    state: PullRequestReviewState
    # GitHub sends `null` when the reviewer's account has been deleted.
    user: GitHubUser | None


check_run_decoder = msgspec.json.Decoder(GitHubCheckRunEvent)
check_suite_decoder = msgspec.json.Decoder(GitHubCheckSuiteEvent)
issue_comment_decoder = msgspec.json.Decoder(GitHubIssueCommentEvent)
pull_request_decoder = msgspec.json.Decoder(GitHubPullRequestEvent)
pull_request_review_decoder = msgspec.json.Decoder(GitHubPullRequestReviewEvent)


def deserialize_github_check_run_event(event: SubscriptionEvent) -> CheckRunEvent:
    e = check_run_decoder.decode(event["event"])

    return CheckRunEvent(
        action=e.action,
        check_run={
            "external_id": e.check_run.external_id,
            "html_url": e.check_run.html_url,
        },
        subscription_event=event,
    )


def deserialize_github_comment_event(event: SubscriptionEvent) -> CommentEvent:
    e = issue_comment_decoder.decode(event["event"])

    return CommentEvent(
        action=e.action,
        comment_type="pull_request" if e.issue.pull_request is not None else "issue",
        comment={
            "author": (
                {
                    "id": str(e.comment.user.id),
                    "username": e.comment.user.login,
                }
                if e.comment.user
                else None
            ),
            "body": e.comment.body,
            "id": str(e.comment.id),
        },
        subscription_event=event,
    )


def deserialize_github_pull_request_event(event: SubscriptionEvent) -> PullRequestEvent:
    e = pull_request_decoder.decode(event["event"])

    repo = e.pull_request.head.repo or e.pull_request.base.repo

    return PullRequestEvent(
        action=e.action,
        pull_request={
            "author": {"id": str(e.pull_request.user.id), "username": e.pull_request.user.login},
            "base": {"ref": e.pull_request.base.ref, "sha": e.pull_request.base.sha},
            "description": e.pull_request.body,
            "draft": e.pull_request.draft,
            "head": {"ref": e.pull_request.head.ref, "sha": e.pull_request.head.sha},
            "id": str(e.number),
            "is_private_repo": repo.private,
            "repository_id": str(repo.id),
            "title": e.pull_request.title,
        },
        subscription_event=event,
    )


def deserialize_github_check_suite_event(event: SubscriptionEvent) -> CheckSuiteEvent:
    e = check_suite_decoder.decode(event["event"])
    pull_request_ids = [str(pr.number) for pr in e.check_suite.pull_requests]
    status = GITHUB_STATUS_MAP.get(e.check_suite.status, "pending")
    conclusion = (
        GITHUB_CHECK_SUITE_CONCLUSION_MAP.get(e.check_suite.conclusion)
        if e.check_suite.conclusion
        else None
    )

    return CheckSuiteEvent(
        action=e.action,
        check_suite={
            "id": str(e.check_suite.id),
            "status": status,
            "conclusion": conclusion,
            "html_url": "",
            "pull_request_ids": pull_request_ids,
        },
        subscription_event=event,
    )


def deserialize_github_pull_request_review_event(
    event: SubscriptionEvent,
) -> PullRequestReviewEvent:
    e = pull_request_review_decoder.decode(event["event"])

    user = e.review.user

    return PullRequestReviewEvent(
        action=e.action,
        pull_request_review={
            "id": str(e.review.id),
            "state": e.review.state,
            "pull_request_id": str(e.pull_request.number),
        },
        author=(
            {
                "id": str(user.id),
                "username": user.login,
            }
            if user
            else None
        ),
        is_bot=(user.type == "Bot" or is_github_bot_login(user.login)) if user else False,
        subscription_event=event,
    )


def deserialize_github_event_type_hint(event: SubscriptionEvent) -> EventTypeHint | None:
    if event["event_type_hint"] == "pull_request":
        return "pull_request"
    elif event["event_type_hint"] == "issue_comment":
        return "comment"
    elif event["event_type_hint"] == "check_run":
        return "check_run"
    elif event["event_type_hint"] == "check_suite":
        return "check_suite"
    elif event["event_type_hint"] == "pull_request_review":
        return "pull_request_review"
    else:
        return None


def deserialize_github_event(event: SubscriptionEvent) -> EventType | None:
    event_type_hint = deserialize_github_event_type_hint(event)
    if not event_type_hint:
        return None

    if event_type_hint == "check_run":
        return deserialize_github_check_run_event(event)
    elif event_type_hint == "check_suite":
        return deserialize_github_check_suite_event(event)
    elif event_type_hint == "comment":
        return deserialize_github_comment_event(event)
    elif event_type_hint == "pull_request":
        return deserialize_github_pull_request_event(event)
    elif event_type_hint == "pull_request_review":
        return deserialize_github_pull_request_review_event(event)
    else:
        assert_never(event_type_hint)
