from unittest.mock import MagicMock, patch

from scm.types import Reaction

from sentry.seer.autofix.pr_iteration.completion_reactions import _set_reaction, ack_feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.github_comment import (
    GithubIssueComment,
    GithubPrCommentFeedbackSource,
)
from sentry.seer.autofix.pr_iteration.out_of_credits import mark_out_of_credits
from sentry.seer.models.run import SeerRunFeedbackReaction
from sentry.testutils.cases import TestCase

REACTIONS_PATH = "sentry.seer.autofix.pr_iteration.completion_reactions"
SOURCE = GithubPrCommentFeedbackSource(comment=GithubIssueComment(id=111, body="@sentry fix it"))


@patch(f"{REACTIONS_PATH}._delete_comment_reaction")
@patch(f"{REACTIONS_PATH}._add_comment_reaction", return_value="r-new")
class FeedbackReactionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=1)

    def _ack(self) -> None:
        ack_feedback(
            MagicMock(), organization_id=self.organization.id, run_id=1, source=SOURCE, pr_number=7
        )

    def _set(self, new: Reaction, replaces: tuple[Reaction | None, ...]) -> bool:
        return _set_reaction(MagicMock(), self.seer_run, SOURCE, 7, new, replaces=replaces)

    def test_follows_the_reactions_through_a_credit_stop(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        mock_add.side_effect = ["r1", "r2", "r3", "r4"]
        self._ack()
        assert self._set("confused", (None, "eyes"))
        assert not self._set("confused", (None, "eyes"))
        assert self._set("eyes", ("confused",))
        assert self._set("hooray", ("eyes", "confused"))
        assert not self._set("confused", ("eyes",))

        assert [c.kwargs["reaction"] for c in mock_add.call_args_list] == [
            "eyes",
            "confused",
            "eyes",
            "hooray",
        ]
        assert [c.kwargs["reaction_id"] for c in mock_delete.call_args_list] == ["r1", "r2", "r3"]
        row = SeerRunFeedbackReaction.objects.get()
        assert (row.reaction, row.reaction_id) == ("hooray", "r4")

    def test_failed_add_keeps_the_old_reaction_and_retries(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        mock_add.side_effect = ["r1", None, "r2"]
        self._ack()

        assert not self._set("confused", (None, "eyes"))
        mock_delete.assert_not_called()
        row = SeerRunFeedbackReaction.objects.get()
        assert (row.reaction, row.reaction_id) == ("eyes", "r1")

        assert self._set("confused", (None, "eyes"))
        assert [c.kwargs["reaction_id"] for c in mock_delete.call_args_list] == ["r1"]
        row.refresh_from_db()
        assert (row.reaction, row.reaction_id) == ("confused", "r2")

    def test_failed_ack_is_retried_by_the_next_ack(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        mock_add.side_effect = [None, "r1"]
        self._ack()
        assert SeerRunFeedbackReaction.objects.get().reaction is None

        self._ack()

        row = SeerRunFeedbackReaction.objects.get()
        assert (row.reaction, row.reaction_id) == ("eyes", "r1")

    def test_leaves_feedback_it_has_no_record_of(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        assert not self._set("hooray", ("eyes", "confused"))
        mock_add.assert_not_called()

    def test_no_eyes_when_the_drain_got_there_first(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        self._set("confused", (None, "eyes"))
        self._ack()

        assert [c.kwargs["reaction"] for c in mock_add.call_args_list] == ["confused"]

    def test_no_confused_when_a_resuming_drain_got_there_first(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        # The ack read the marker before the drain took it, but the drain reacted first.
        mark_out_of_credits(run_id=1, organization_id=self.organization.id, denial_reason=None)
        assert self._set("eyes", (None, "confused"))
        self._ack()

        assert [c.kwargs["reaction"] for c in mock_add.call_args_list] == ["eyes"]
        assert SeerRunFeedbackReaction.objects.get().reaction == "eyes"

    def test_acks_with_confused_while_out_of_credits(
        self, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        mark_out_of_credits(run_id=1, organization_id=self.organization.id, denial_reason=None)
        self._ack()

        assert [c.kwargs["reaction"] for c in mock_add.call_args_list] == ["confused"]

    @patch(f"{REACTIONS_PATH}.is_github_rate_limit_sensitive", return_value=True)
    def test_rate_limit_sensitive_org_gets_untracked_eyes(
        self, mock_sensitive: MagicMock, mock_add: MagicMock, mock_delete: MagicMock
    ) -> None:
        # Even while out of credits: these orgs never get :confused:.
        mark_out_of_credits(run_id=1, organization_id=self.organization.id, denial_reason=None)
        self._ack()

        assert [c.kwargs["reaction"] for c in mock_add.call_args_list] == ["eyes"]
        assert not SeerRunFeedbackReaction.objects.exists()
