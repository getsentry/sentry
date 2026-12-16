from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from scm.errors import RateLimitExceeded, ResourceNotFound

from sentry.seer.agent.client_models import (
    AgentFilePatch,
    FilePatch,
    MemoryBlock,
    Message,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.autofix.pr_iteration.feedback import Feedback, serialize_feedback
from sentry.seer.autofix.pr_iteration.feedback_reactions import (
    record_finished_feedback,
    sync_feedback_reactions,
    track_feedback,
    track_started_turn,
    wanted_reaction,
)
from sentry.seer.autofix.pr_iteration.feedback_sources.github_comment import (
    GithubIssueComment,
    GithubPrCommentFeedbackSource,
    GithubPrReviewBodyFeedbackSource,
    GithubPrReviewCommentFeedbackSource,
    GithubPullRequestReviewComment,
)
from sentry.seer.autofix.pr_iteration.feedback_sources.user_ui import UserUIFeedbackSource
from sentry.seer.autofix.pr_iteration.out_of_credits import (
    mark_out_of_credits,
    take_out_of_credits,
)
from sentry.testutils.cases import TestCase

MODULE = "sentry.seer.autofix.pr_iteration.feedback_reactions"
RUN_ID = 67890
PR_NUMBER = 7


class FakeGithub:
    def __init__(self) -> None:
        self.reactions: dict[tuple[str, str], dict[str, str]] = {}
        self.calls = 0
        self.broken: set[str] = set()
        self.rate_limited = False
        self.gone: set[str] = set()

    def shown(self, kind: str, target: int) -> list[str]:
        return sorted(self.reactions.get((kind, str(target)), {}).values())

    def _add(self, kind: str, pull_request: str, target: str, reaction: str) -> Any:
        assert pull_request == str(PR_NUMBER)
        self.calls += 1
        if self.rate_limited:
            raise RateLimitExceeded()
        if target in self.gone:
            raise ResourceNotFound()
        if target in self.broken:
            raise RuntimeError("github is down")
        reaction_id = f"reaction-{self.calls}"
        self.reactions.setdefault((kind, target), {})[reaction_id] = reaction
        return {"data": {"id": reaction_id}}

    def _remove(self, kind: str, target: str, reaction_id: str) -> None:
        self.calls += 1
        del self.reactions[(kind, target)][reaction_id]

    def create_pull_request_comment_reaction(
        self, pull_request: str, target: str, reaction: str
    ) -> Any:
        return self._add("comment", pull_request, target, reaction)

    def create_review_comment_reaction(self, pull_request: str, target: str, reaction: str) -> Any:
        return self._add("review-comment", pull_request, target, reaction)

    def create_pull_request_review_reaction(
        self, pull_request: str, target: str, reaction: str
    ) -> Any:
        return self._add("review", pull_request, target, reaction)

    def delete_pull_request_comment_reaction(
        self, pull_request: str, target: str, reaction_id: str
    ) -> None:
        self._remove("comment", target, reaction_id)

    def delete_review_comment_reaction(
        self, pull_request: str, target: str, reaction_id: str
    ) -> None:
        self._remove("review-comment", target, reaction_id)

    def delete_pull_request_review_reaction(
        self, pull_request: str, target: str, reaction: str
    ) -> None:
        self.calls += 1
        of_review = self.reactions[("review", target)]
        self.reactions[("review", target)] = {
            reaction_id: shown for reaction_id, shown in of_review.items() if shown != reaction
        }


def comment(comment_id: int) -> Feedback:
    return Feedback(
        source=GithubPrCommentFeedbackSource(
            comment=GithubIssueComment(id=comment_id, body="@sentry fix it")
        )
    )


def review_comment(comment_id: int) -> Feedback:
    return Feedback(
        source=GithubPrReviewCommentFeedbackSource(
            comment=GithubPullRequestReviewComment(id=comment_id, body="rename this")
        )
    )


def review_body(review_id: int) -> Feedback:
    return Feedback(source=GithubPrReviewBodyFeedbackSource(review_id=review_id, body="redo it"))


def turn_block(index: int, items: list[Feedback]) -> MemoryBlock:
    return MemoryBlock(
        id=f"iteration-{index}",
        message=Message(
            role="assistant",
            metadata={
                "step": "pr_iteration",
                "iteration_index": str(index),
                "feedback": serialize_feedback(items),
            },
        ),
        timestamp="2024-01-01T00:00:00Z",
        merged_file_patches=[
            AgentFilePatch(
                repo_name="owner/repo",
                diff="diff --git a/test.py b/test.py",
                patch=FilePatch(path="test.py", type="M", added=2, removed=1),
            )
        ],
        pr_commit_shas={"owner/repo": "sha-1"},
    )


def failed_turns(*turns: list[Feedback], failure_reason: str) -> SeerRunState:
    return SeerRunState(
        run_id=RUN_ID,
        blocks=[turn_block(index, items) for index, items in enumerate(turns)],
        status="error",
        failure_reason=failure_reason,
        updated_at="2024-01-01T00:00:00Z",
    )


def pushed_turns(*turns: list[Feedback]) -> SeerRunState:
    return SeerRunState(
        run_id=RUN_ID,
        blocks=[turn_block(index, items) for index, items in enumerate(turns)],
        status="completed",
        updated_at="2024-01-01T00:00:00Z",
        repo_pr_states={
            "owner/repo": RepoPRState(
                repo_name="owner/repo", pr_number=PR_NUMBER, commit_sha="sha-1"
            )
        },
    )


def test_wanted_reaction() -> None:
    assert wanted_reaction(outcome="", out_of_credits=False) == "eyes"
    assert wanted_reaction(outcome="", out_of_credits=True) == "confused"
    assert wanted_reaction(outcome="pushed", out_of_credits=False) == "hooray"
    assert wanted_reaction(outcome="pushed", out_of_credits=True) == "hooray"
    assert wanted_reaction(outcome="unchanged", out_of_credits=False) is None
    assert wanted_reaction(outcome="unchanged", out_of_credits=True) is None


class FeedbackReactionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.create_seer_run(organization=self.organization, seer_run_state_id=RUN_ID)
        self.repo = self.create_repo(project=self.project, name="owner/repo")
        self.github = FakeGithub()
        make_scm = patch(f"{MODULE}.make_scm", return_value=self.github)
        make_scm.start()
        self.addCleanup(make_scm.stop)

    def track(self, *items: Feedback) -> None:
        with self.tasks():
            track_feedback(RUN_ID, self.organization.id, self.repo.id, PR_NUMBER, items)

    def sync(self) -> None:
        sync_feedback_reactions(run_id=RUN_ID, organization_id=self.organization.id)

    def test_credits_swap_eyes_for_confused_and_back_on_every_kind_of_comment(self) -> None:
        self.track(comment(1), review_comment(2), review_body(3))
        assert self.github.shown("comment", 1) == ["eyes"]
        assert self.github.shown("review-comment", 2) == ["eyes"]
        assert self.github.shown("review", 3) == ["eyes"]

        with self.tasks():
            mark_out_of_credits(run_id=RUN_ID, organization_id=self.organization.id)
        assert self.github.shown("comment", 1) == ["confused"]
        assert self.github.shown("review-comment", 2) == ["confused"]
        assert self.github.shown("review", 3) == ["confused"]

        with self.tasks():
            take_out_of_credits(run_id=RUN_ID, organization_id=self.organization.id)
        assert self.github.shown("comment", 1) == ["confused"]

        self.sync()
        assert self.github.shown("comment", 1) == ["eyes"]
        assert self.github.shown("review-comment", 2) == ["eyes"]
        assert self.github.shown("review", 3) == ["eyes"]

    def test_only_feedback_the_pushed_turn_worked_on_gets_hooray(self) -> None:
        self.track(comment(1), comment(2))

        with self.tasks():
            record_finished_feedback(RUN_ID, self.organization.id, pushed_turns([comment(1)]))

        assert self.github.shown("comment", 1) == ["hooray"]
        assert self.github.shown("comment", 2) == ["eyes"]

    def test_a_comment_credits_stopped_gets_hooray_when_a_later_turn_pushes(self) -> None:
        self.track(comment(1), comment(2))
        stopped = failed_turns([comment(1)], failure_reason="out_of_credits")
        record_finished_feedback(RUN_ID, self.organization.id, stopped)

        with self.tasks():
            pushed = pushed_turns([comment(1)], [comment(2)])
            record_finished_feedback(RUN_ID, self.organization.id, pushed)

        assert self.github.shown("comment", 1) == ["hooray"]
        assert self.github.shown("comment", 2) == ["hooray"]

    def test_comments_of_a_failed_turn_keep_eyes_when_a_later_turn_pushes(self) -> None:
        self.track(comment(1), comment(2), comment(3))
        failed = failed_turns([comment(1)], [comment(2)], failure_reason="agent crashed")
        record_finished_feedback(RUN_ID, self.organization.id, failed)

        with self.tasks():
            pushed = pushed_turns([comment(1)], [comment(2)], [comment(3)])
            record_finished_feedback(RUN_ID, self.organization.id, pushed)

        assert self.github.shown("comment", 1) == ["eyes"]
        assert self.github.shown("comment", 2) == ["eyes"]
        assert self.github.shown("comment", 3) == ["hooray"]

    def test_review_feedback_on_a_repo_the_turn_left_alone_loses_its_eyes(self) -> None:
        untouched = self.create_repo(project=self.project, name="owner/untouched")
        items = [review_comment(1), review_comment(2), review_body(3)]
        self.track(items[0])
        with self.tasks():
            track_feedback(RUN_ID, self.organization.id, untouched.id, PR_NUMBER, items[1:])

        with self.tasks():
            record_finished_feedback(RUN_ID, self.organization.id, pushed_turns(items))

        assert self.github.shown("review-comment", 1) == ["hooray"]
        assert self.github.shown("review-comment", 2) == []
        assert self.github.shown("review", 3) == []

    def test_feedback_nobody_tracked_gets_eyes_when_its_turn_starts(self) -> None:
        from_the_ui = Feedback(
            source=UserUIFeedbackSource(user_id=1, user_feedback="tidy up", source_id="3")
        )
        turn = [review_comment(1), review_body(2), from_the_ui]

        with self.tasks():
            track_started_turn(RUN_ID, self.organization.id, pushed_turns(turn), turn)
        assert self.github.shown("review-comment", 1) == ["eyes"]
        assert self.github.shown("review", 2) == ["eyes"]
        assert self.github.calls == 2

        with self.tasks():
            record_finished_feedback(RUN_ID, self.organization.id, pushed_turns(turn))
        assert self.github.shown("review-comment", 1) == ["hooray"]
        assert self.github.shown("review", 2) == ["hooray"]

    def test_an_error_while_marking_does_not_reach_the_completion_hook(self) -> None:
        self.track(comment(1))

        queue_down = patch(
            f"{MODULE}.sync_feedback_reactions.delay", side_effect=RuntimeError("queue is down")
        )
        with queue_down:
            record_finished_feedback(RUN_ID, self.organization.id, pushed_turns([comment(1)]))

        self.sync()
        assert self.github.shown("comment", 1) == ["hooray"]

    def test_syncing_again_calls_github_no_more(self) -> None:
        self.track(comment(1), review_body(3))
        calls = self.github.calls

        self.sync()
        self.sync()

        assert self.github.calls == calls

    def test_a_comment_that_is_gone_is_forgotten_instead_of_retried(self) -> None:
        self.github.gone = {"1"}

        self.track(comment(1), comment(2))

        assert self.github.shown("comment", 2) == ["eyes"]
        calls = self.github.calls
        self.sync()
        assert self.github.calls == calls

    def test_a_rate_limit_stops_the_sync_at_the_first_comment(self) -> None:
        self.github.rate_limited = True

        with pytest.raises(RateLimitExceeded):
            self.track(comment(1), comment(2))

        assert self.github.calls == 1

    def test_one_failing_comment_does_not_block_the_others_and_is_retried(self) -> None:
        self.github.broken = {"1"}
        with pytest.raises(RuntimeError):
            self.track(comment(1), comment(2))
        assert self.github.shown("comment", 2) == ["eyes"]

        self.github.broken = set()
        self.sync()

        assert self.github.shown("comment", 1) == ["eyes"]
