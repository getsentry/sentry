from __future__ import annotations

from typing import Literal, TypedDict

from pydantic import Field

from sentry.constants import ENABLE_SEER_CODING_DEFAULT
from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.types import (
    NotificationCategory,
    NotificationData,
    NotificationRenderedAction,
    NotificationRenderedTemplate,
    NotificationSource,
    NotificationTemplate,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.organizations.services.organization.service import organization_service
from sentry.seer.agent.client_models import RepoPRState
from sentry.seer.autofix.issue_summary import STOPPING_POINT_HIERARCHY
from sentry.seer.autofix.utils import AutofixStoppingPoint, CodingAgentProviderType
from sentry.seer.credits import SeerCreditDenialReason

# Inverted hierarchy for looking up stopping point by rank
_RANK_TO_STOPPING_POINT = {rank: point for point, rank in STOPPING_POINT_HIERARCHY.items()}


def _get_next_stopping_point(current: AutofixStoppingPoint) -> AutofixStoppingPoint | None:
    """Get the next stopping point in the autofix progression sequence."""
    current_rank = STOPPING_POINT_HIERARCHY.get(current)
    if current_rank is None:
        return None
    return _RANK_TO_STOPPING_POINT.get(current_rank + 1)


class SeerAutofixError(NotificationData):
    error_message: str
    source: NotificationSource = NotificationSource.SEER_AUTOFIX_ERROR
    error_title: str = "Seer had some trouble..."


@template_registry.register(NotificationSource.SEER_AUTOFIX_ERROR)
class SeerAutofixErrorTemplate(NotificationTemplate[SeerAutofixError]):
    category = NotificationCategory.SEER
    example_data = SeerAutofixError(
        source=NotificationSource.SEER_AUTOFIX_ERROR,
        organization_id=1,
        error_message="(401): Could not connect to your GitHub repository for this project.",
    )
    hide_from_debugger = True

    def render(self, data: SeerAutofixError) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=data.error_title,
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.error_message)])],
        )


class SeerAutofixStopped(NotificationData):
    reason: str
    suggestion: str
    source: NotificationSource = NotificationSource.SEER_AUTOFIX_STOPPED


@template_registry.register(NotificationSource.SEER_AUTOFIX_STOPPED)
class SeerAutofixStoppedTemplate(NotificationTemplate[SeerAutofixStopped]):
    category = NotificationCategory.SEER
    example_data = SeerAutofixStopped(
        organization_id=1,
        reason="The error comes from an expired third-party API key.",
        suggestion="Rotate the API key in your provider's dashboard.",
    )
    hide_from_debugger = True

    def render(self, data: SeerAutofixStopped) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject="Seer stopped early",
            body=[
                ParagraphSection(blocks=[PlainTextBlock(text=data.reason)]),
                ParagraphSection(blocks=[PlainTextBlock(text=f"Suggestion: {data.suggestion}")]),
            ],
        )


# NO_RELOADS is for when auto-reload is already on.
AUTOFIX_OUT_OF_CREDITS_MESSAGE = "Your organization does not have enough credits to run Autofix. Set up auto-reload to keep your flow uninterrupted."
AUTOFIX_OUT_OF_CREDITS_NO_RELOADS_MESSAGE = "Your organization does not have enough credits to run Autofix, and you have no auto-reloads remaining. Adjust your spend and turn on auto-reload."
AUTOFIX_DAILY_LIMIT_MESSAGE = (
    "Your organization hit its daily usage limit, so you cannot run Autofix."
)


class SeerAutofixOutOfCredits(NotificationData):
    source: NotificationSource = NotificationSource.SEER_AUTOFIX_OUT_OF_CREDITS
    auto_reload_enabled: bool = False
    denial_reason: SeerCreditDenialReason | None = None

    @property
    def is_daily_limit_reached(self) -> bool:
        return self.denial_reason == "daily_cap_exceeded"

    @property
    def message(self) -> str:
        if self.is_daily_limit_reached:
            return AUTOFIX_DAILY_LIMIT_MESSAGE
        if self.auto_reload_enabled:
            return AUTOFIX_OUT_OF_CREDITS_NO_RELOADS_MESSAGE
        return AUTOFIX_OUT_OF_CREDITS_MESSAGE


@template_registry.register(NotificationSource.SEER_AUTOFIX_OUT_OF_CREDITS)
class SeerAutofixOutOfCreditsTemplate(NotificationTemplate[SeerAutofixOutOfCredits]):
    category = NotificationCategory.SEER
    example_data = SeerAutofixOutOfCredits(
        source=NotificationSource.SEER_AUTOFIX_OUT_OF_CREDITS,
        organization_id=1,
    )
    hide_from_debugger = True

    def render(self, data: SeerAutofixOutOfCredits) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=data.message,
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.message)])],
        )


class SeerAutofixCodeChange(TypedDict):
    repo_name: str
    diff: str
    description: str
    title: str


class SeerAutofixPullRequest(TypedDict):
    pr_number: int
    pr_url: str


class SeerAutofixUpdate(NotificationData):
    run_id: int
    project_id: int
    group_id: int
    current_point: AutofixStoppingPoint
    group_link: str
    steps: list[str] = Field(default_factory=list)
    reasoning: list[str] = Field(default_factory=list)
    reasoning_header: str | None = None
    steps_header: str | None = None
    changes: list[SeerAutofixCodeChange] = Field(default_factory=list)
    pull_requests: list[SeerAutofixPullRequest] = Field(default_factory=list)
    summary: str | None = None
    handoff_target: CodingAgentProviderType | None = None
    hide_next_trigger: bool = False
    source: NotificationSource = NotificationSource.SEER_AUTOFIX_UPDATE

    @property
    def has_next_trigger(self) -> bool:
        if self.hide_next_trigger:
            return False
        match self.current_point:
            case AutofixStoppingPoint.ROOT_CAUSE:
                return True
            case AutofixStoppingPoint.SOLUTION | AutofixStoppingPoint.CODE_CHANGES:
                has_coding_enabled = organization_service.get_option(
                    organization_id=self.organization_id,
                    key="sentry:enable_seer_coding",
                )
                if has_coding_enabled is None:
                    has_coding_enabled = ENABLE_SEER_CODING_DEFAULT
                return has_coding_enabled
            case AutofixStoppingPoint.OPEN_PR:
                return False


@template_registry.register(NotificationSource.SEER_AUTOFIX_UPDATE)
class SeerAutofixUpdateTemplate(NotificationTemplate[SeerAutofixUpdate]):
    category = NotificationCategory.SEER
    example_data = SeerAutofixUpdate(
        source=NotificationSource.SEER_AUTOFIX_UPDATE,
        run_id=12152025,
        project_id=123,
        group_id=456,
        current_point=AutofixStoppingPoint.ROOT_CAUSE,
        organization_id=1,
        summary="Undefined variable `name06` in `error_function` causes an unhandled `NameError` during test transaction execution.",
        steps=[
            "Flask application starts, initializing Sentry SDK for error capture.",
            "User triggers the error route, starting the test transaction context.",
            "The application calls the error function, which contains the bug.",
            "Attempting to print an undefined variable raises an unhandled NameError.",
        ],
        changes=[
            {
                "repo_name": "getsentry/sentry",
                "diff": "--- flask-error/src/runner.py\n+++ flask-error/src/runner.py\n@@ -1,2 +1,3 @@\n def error_function():\n+    name06 = 'demo variable'\n     print(name06)",
                "description": "- Added definition for local variable `name06` in `error_function`.",
                "title": "refactor: Define local variable name06 in runner.py",
            }
        ],
        pull_requests=[
            {
                "pr_number": 123,
                "pr_url": "https://github.com/getsentry/sentry/pull/123",
            }
        ],
        group_link="https://sentry.sentry.io/issues/123456/",
    )
    hide_from_debugger = True

    def render(self, data: SeerAutofixUpdate) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(subject="Seer Autofix Update", body=[])


class SeerAutofixTrigger(NotificationData):
    """
    Note: This data is only used to render the trigger itself for an autofix run,
    not the entire message it may be attached to. This was done for compatibility with existing
    alert rendering, prior to being migrated to the Notification Platform.
    """

    project_id: int
    group_id: int
    run_id: int | None = None
    source: NotificationSource = NotificationSource.SEER_AUTOFIX_TRIGGER
    stopping_point: AutofixStoppingPoint = AutofixStoppingPoint.ROOT_CAUSE

    @staticmethod
    def from_update(update: SeerAutofixUpdate) -> SeerAutofixTrigger:
        """Get the next trigger after a given update."""
        stopping_point = _get_next_stopping_point(update.current_point)
        if stopping_point is None:
            raise ValueError(f"No next stopping point for {update.current_point}")
        return SeerAutofixTrigger(
            group_id=update.group_id,
            project_id=update.project_id,
            organization_id=update.organization_id,
            stopping_point=stopping_point,
        )


class SeerAgentError(NotificationData):
    error_message: str
    error_title: str = "Seer had some trouble..."
    source: NotificationSource = NotificationSource.SEER_AGENT_ERROR


@template_registry.register(NotificationSource.SEER_AGENT_ERROR)
class SeerAgentErrorTemplate(NotificationTemplate[SeerAgentError]):
    category = NotificationCategory.SEER
    example_data = SeerAgentError(
        organization_id=1,
        error_title="Seer had some trouble...",
        error_message="Seer could not explore your organization.",
    )
    hide_from_debugger = True

    def render(self, data: SeerAgentError) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=data.error_title,
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.error_message)])],
        )


AGENT_OUT_OF_CREDITS_MESSAGE = "Your organization does not have enough credits left for you to message Seer. Adjust your spend and turn on auto-reload."
AGENT_OUT_OF_CREDITS_NO_RELOADS_MESSAGE = "Your organization does not have enough credits left for you to message Seer, and you have no auto-reloads remaining. Adjust your spend and turn on auto-reload."
AGENT_DAILY_LIMIT_MESSAGE = (
    "Your organization hit its daily usage limit, so you cannot continue messaging Seer."
)


class SeerAgentOutOfCredits(NotificationData):
    source: NotificationSource = NotificationSource.SEER_AGENT_OUT_OF_CREDITS
    auto_reload_enabled: bool = False
    denial_reason: SeerCreditDenialReason | None = None

    @property
    def is_daily_limit_reached(self) -> bool:
        return self.denial_reason == "daily_cap_exceeded"

    @property
    def message(self) -> str:
        if self.is_daily_limit_reached:
            return AGENT_DAILY_LIMIT_MESSAGE
        if self.auto_reload_enabled:
            return AGENT_OUT_OF_CREDITS_NO_RELOADS_MESSAGE
        return AGENT_OUT_OF_CREDITS_MESSAGE


@template_registry.register(NotificationSource.SEER_AGENT_OUT_OF_CREDITS)
class SeerAgentOutOfCreditsTemplate(NotificationTemplate[SeerAgentOutOfCredits]):
    category = NotificationCategory.SEER
    example_data = SeerAgentOutOfCredits(organization_id=1)
    hide_from_debugger = True

    def render(self, data: SeerAgentOutOfCredits) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=data.message,
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.message)])],
        )


class SeerAgentResponse(NotificationData):
    """Notification data for Agent completion response in Slack."""

    run_id: int
    summary: str
    missing_scope_settings_url: str | None = None
    repo_pr_states: list[RepoPRState] = Field(default_factory=list)
    source: NotificationSource = NotificationSource.SEER_AGENT_RESPONSE


@template_registry.register(NotificationSource.SEER_AGENT_RESPONSE)
class SeerAgentResponseTemplate(NotificationTemplate[SeerAgentResponse]):
    category = NotificationCategory.SEER
    example_data = SeerAgentResponse(
        run_id=12345,
        organization_id=1,
        summary="I've finished analyzing your question.",
    )
    hide_from_debugger = True

    def render(self, data: SeerAgentResponse) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(subject="Seer Agent Response", body=[])


class SeerAgentWriteApproval(NotificationData):
    run_id: int
    input_id: str
    scopes: list[str]
    source: NotificationSource = NotificationSource.SEER_AGENT_WRITE_APPROVAL


@template_registry.register(NotificationSource.SEER_AGENT_WRITE_APPROVAL)
class SeerAgentWriteApprovalTemplate(NotificationTemplate[SeerAgentWriteApproval]):
    category = NotificationCategory.SEER
    example_data = SeerAgentWriteApproval(
        run_id=12345,
        organization_id=1,
        input_id="approval-1",
        scopes=["org:write"],
    )
    hide_from_debugger = True

    def render(self, data: SeerAgentWriteApproval) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(subject="Seer Agent Write Approval", body=[])


class SeerAutomationRunStarted(NotificationData):
    automation_name: str
    runs_url: str
    source: NotificationSource = NotificationSource.SEER_AUTOMATION_RUN_STARTED


@template_registry.register(NotificationSource.SEER_AUTOMATION_RUN_STARTED)
class SeerAutomationRunStartedTemplate(NotificationTemplate[SeerAutomationRunStarted]):
    category = NotificationCategory.SEER
    example_data = SeerAutomationRunStarted(
        organization_id=1,
        automation_name="Latency investigation",
        runs_url="https://example.sentry.io/seer/automations/1/runs/",
    )
    hide_from_debugger = True

    def render(self, data: SeerAutomationRunStarted) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=f"{data.automation_name} started a run",
            body=[],
            actions=[NotificationRenderedAction(label="View runs", link=data.runs_url)],
        )


class SeerInvestigationStarted(NotificationData):
    """Posted in an alert's Slack thread when a Seer investigation starts."""

    slack_user_id: str | None = None
    investigation_url: str
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_STARTED


@template_registry.register(NotificationSource.SEER_INVESTIGATION_STARTED)
class SeerInvestigationStartedTemplate(NotificationTemplate[SeerInvestigationStarted]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationStarted(
        organization_id=1,
        slack_user_id="U0123456789",
        investigation_url="https://example.sentry.io/seer/investigations/1/",
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationStarted) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject="Seer investigation started",
            body=[
                ParagraphSection(
                    blocks=[PlainTextBlock(text="Seer started an investigation for this alert.")]
                )
            ],
        )


class SeerInvestigationError(NotificationData):
    error_message: str
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_ERROR


@template_registry.register(NotificationSource.SEER_INVESTIGATION_ERROR)
class SeerInvestigationErrorTemplate(NotificationTemplate[SeerInvestigationError]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationError(
        organization_id=1, error_message="An unexpected error occurred"
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationError) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject="Seer couldn't start an investigation",
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.error_message)])],
        )


class SeerInvestigationHypothesis(TypedDict):
    statement: str
    label: str
    detail: str


class SeerInvestigationProgress(TypedDict):
    title: str
    status: Literal["in_progress", "complete", "error"]
    detail: str


class SeerInvestigationNextStep(TypedDict):
    title: str
    rationale: str


class SeerInvestigationStatus(NotificationData):
    """Live status of a Seer investigation, edited in place in the alert's Slack thread."""

    title: str
    investigation_url: str
    subtitle: str | None = None
    hypotheses: list[SeerInvestigationHypothesis] = Field(default_factory=list)
    progress: SeerInvestigationProgress | None = None
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_STATUS


@template_registry.register(NotificationSource.SEER_INVESTIGATION_STATUS)
class SeerInvestigationStatusTemplate(NotificationTemplate[SeerInvestigationStatus]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationStatus(
        organization_id=1,
        title="FCP on organization login pages",
        subtitle="`/auth/login/[org]/` · Aug 27, 09:00–11:00 UTC",
        investigation_url="https://sentry.io/organizations/example/seer/investigations/1/",
        hypotheses=[
            SeerInvestigationHypothesis(
                statement="Database or cache degradation delayed the response",
                label="● Verifying",
                detail="Comparing server response time, organization lookup spans, and cache behavior…",
            ),
            SeerInvestigationHypothesis(
                statement="A frontend release added render-blocking assets",
                label="● Supported",
                detail="The FCP increase lines up with the release that added a new font file.",
            ),
            SeerInvestigationHypothesis(
                statement="A third-party script slowed the first paint",
                label="● Refuted",
                detail="Third-party script timings did not change during the breach window.",
            ),
        ],
        progress=SeerInvestigationProgress(
            title="Verifying hypotheses",
            status="in_progress",
            detail="Checking the remaining explanations against related telemetry.",
        ),
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationStatus) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=f"Investigating {data.title}",
            body=[
                ParagraphSection(blocks=[PlainTextBlock(text=f"{h['statement']}: {h['label']}")])
                for h in data.hypotheses
            ],
            actions=[
                NotificationRenderedAction(
                    label="View full investigation", link=data.investigation_url
                )
            ],
        )


class SeerInvestigationAnnouncement(NotificationData):
    """The channel message telling people about an investigation that needs their attention."""

    headline: str
    summary: str
    investigation_url: str
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_ANNOUNCEMENT


@template_registry.register(NotificationSource.SEER_INVESTIGATION_ANNOUNCEMENT)
class SeerInvestigationAnnouncementTemplate(NotificationTemplate[SeerInvestigationAnnouncement]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationAnnouncement(
        organization_id=1,
        headline="Investigating Checkout p95 latency",
        summary="A render-blocking font slowed the login page",
        investigation_url="https://sentry.io/organizations/example/seer/investigations/1/",
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationAnnouncement) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=data.headline,
            body=[ParagraphSection(blocks=[PlainTextBlock(text=data.summary)])],
            actions=[
                NotificationRenderedAction(label="View investigation", link=data.investigation_url)
            ],
        )


class SeerInvestigationNextSteps(NotificationData):
    """The steps Seer suggests after an investigation, posted in its alert's Slack thread."""

    next_steps: list[SeerInvestigationNextStep]
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_NEXT_STEPS


@template_registry.register(NotificationSource.SEER_INVESTIGATION_NEXT_STEPS)
class SeerInvestigationNextStepsTemplate(NotificationTemplate[SeerInvestigationNextSteps]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationNextSteps(
        organization_id=1,
        next_steps=[
            SeerInvestigationNextStep(
                title="Preload the font file",
                rationale="Preloading lets the browser fetch the font without blocking the first paint.",
            ),
            SeerInvestigationNextStep(
                title="Raise the monitor threshold",
                rationale="The breach was a short spike that the current threshold flags too eagerly.",
            ),
        ],
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationNextSteps) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject="Here's what you should do next:",
            body=[
                ParagraphSection(
                    blocks=[PlainTextBlock(text=f"{step['title']}: {step['rationale']}")]
                )
                for step in data.next_steps
            ],
        )


class SeerInvestigationConclusion(NotificationData):
    """The summary of a finished Seer investigation, posted in the alert's Slack thread."""

    summary: str
    summary_description: str | None
    next_step: SeerInvestigationNextStep | None
    investigation_url: str
    source: NotificationSource = NotificationSource.SEER_INVESTIGATION_CONCLUSION


@template_registry.register(NotificationSource.SEER_INVESTIGATION_CONCLUSION)
class SeerInvestigationConclusionTemplate(NotificationTemplate[SeerInvestigationConclusion]):
    category = NotificationCategory.SEER
    example_data = SeerInvestigationConclusion(
        organization_id=1,
        summary="A render-blocking font slowed the login page",
        summary_description="A frontend release added a render-blocking font file, "
        "which delayed the first paint on organization login pages.",
        next_step=SeerInvestigationNextStep(
            title="Preload the font file",
            rationale="Preloading lets the browser fetch the font without blocking the first paint.",
        ),
        investigation_url="https://sentry.io/organizations/example/seer/investigations/1/",
    )
    hide_from_debugger = True

    def render(self, data: SeerInvestigationConclusion) -> NotificationRenderedTemplate:
        texts = [data.summary, data.summary_description]
        if data.next_step:
            texts.append(f"Suggested next step: {data.next_step['title']}")
        return NotificationRenderedTemplate(
            subject="Seer investigation conclusion",
            body=[ParagraphSection(blocks=[PlainTextBlock(text=text)]) for text in texts if text],
            actions=[
                NotificationRenderedAction(
                    label="View full investigation", link=data.investigation_url
                )
            ],
        )
