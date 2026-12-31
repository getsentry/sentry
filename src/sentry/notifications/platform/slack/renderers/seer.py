from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

import meteorjson as orjson
from django.conf import settings
from slack_sdk.models.blocks import (
    ActionsBlock,
    Block,
    ButtonElement,
    ContextBlock,
    DividerBlock,
    InteractiveElement,
    LinkButtonElement,
    MarkdownBlock,
    MarkdownTextObject,
    PlainTextObject,
    RichTextBlock,
    RichTextElementParts,
    RichTextListElement,
    RichTextQuoteElement,
    RichTextSectionElement,
    SectionBlock,
    TaskCardBlock,
)

from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.templates.seer import (
    SeerAgentError,
    SeerAgentOutOfCredits,
    SeerAgentResponse,
    SeerAutofixError,
    SeerAutofixOutOfCredits,
    SeerAutofixStopped,
    SeerAutofixTrigger,
    SeerAutofixUpdate,
    SeerAutomationRunStarted,
    SeerInvestigationConclusion,
    SeerInvestigationError,
    SeerInvestigationNextSteps,
    SeerInvestigationStarted,
    SeerInvestigationStatus,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.seer.agent.client_models import RepoPRState
from sentry.seer.autofix.utils import AutofixStoppingPoint, CodingAgentProviderType
from sentry.seer.credits import OUT_OF_CREDITS
from sentry.utils.strings import truncatechars

if TYPE_CHECKING:
    from sentry.models.group import Group


class AutofixStageConfig(TypedDict):
    heading: str
    label: str
    working_text: str
    completed_text: str


SEER_AUTO_RELOAD_MODAL_FRAGMENT = "open-seer-auto-reload-modal"

MAX_STEPS = 10
MAX_CHANGES = 5
MAX_PRS = 3

HANDOFF_TARGET_LABELS: dict[CodingAgentProviderType, str] = {
    CodingAgentProviderType.CURSOR_BACKGROUND_AGENT: "Cursor",
    CodingAgentProviderType.CLAUDE_CODE_AGENT: "Claude",
    CodingAgentProviderType.GITHUB_COPILOT_AGENT: "Copilot",
}

AUTOFIX_CONFIG: dict[AutofixStoppingPoint, AutofixStageConfig] = {
    AutofixStoppingPoint.ROOT_CAUSE: AutofixStageConfig(
        heading=":mag:  *Root Cause Analysis*",
        label="Fix with Seer",
        working_text="Seer is peering into the void... Updates will appear in this thread.",
        completed_text="Seer's eye has seen the root cause",
    ),
    AutofixStoppingPoint.SOLUTION: AutofixStageConfig(
        heading=":test_tube:  *Proposed Solution*",
        label="Plan a Solution",
        working_text="Seer is conjuring a solution...",
        completed_text="Seer has materialized a plan",
    ),
    AutofixStoppingPoint.CODE_CHANGES: AutofixStageConfig(
        heading=":pencil2:  *Code Change Suggestions*",
        label="Write Code Changes",
        working_text="Seer's many hands are typing...",
        completed_text="Seer has synthesized the changes",
    ),
    AutofixStoppingPoint.OPEN_PR: AutofixStageConfig(
        heading=":link:  *Pull Request*",
        label="Draft a PR",
        working_text="Seer is manifesting a PR...",
        completed_text="Seer has summoned your pull request",
    ),
}


@renderer_registry.register(
    NotificationProviderKey.SLACK,
    sources=[
        NotificationSource.SEER_AUTOFIX_TRIGGER,
        NotificationSource.SEER_AUTOFIX_ERROR,
        NotificationSource.SEER_AUTOFIX_STOPPED,
        NotificationSource.SEER_AUTOFIX_SUCCESS,
        NotificationSource.SEER_AUTOFIX_UPDATE,
        NotificationSource.SEER_AUTOFIX_OUT_OF_CREDITS,
        NotificationSource.SEER_AGENT_RESPONSE,
        NotificationSource.SEER_AGENT_ERROR,
        NotificationSource.SEER_AGENT_OUT_OF_CREDITS,
        NotificationSource.SEER_INVESTIGATION_STARTED,
        NotificationSource.SEER_INVESTIGATION_ERROR,
        NotificationSource.SEER_INVESTIGATION_STATUS,
        NotificationSource.SEER_INVESTIGATION_CONCLUSION,
        NotificationSource.SEER_INVESTIGATION_NEXT_STEPS,
        NotificationSource.SEER_AUTOMATION_RUN_STARTED,
    ],
)
class SeerSlackRenderer(NotificationRenderer[SlackRenderable]):
    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> SlackRenderable:
        if isinstance(data, SeerAutofixTrigger):
            autofix_button = cls._render_autofix_button(data)
            return SlackRenderable(
                blocks=[ActionsBlock(elements=[autofix_button])],
                text="Seer Autofix Trigger",
            )
        elif isinstance(data, SeerAutofixError):
            return cls._render_autofix_error(data)
        elif isinstance(data, SeerAutofixStopped):
            return cls._render_autofix_stopped(data)
        elif isinstance(data, SeerAutofixUpdate):
            return cls._render_autofix_update(data, link_decorator)
        elif isinstance(data, (SeerAutofixOutOfCredits, SeerAgentOutOfCredits)):
            return cls._render_out_of_credits(data, link_decorator)
        elif isinstance(data, SeerAgentError):
            return cls._render_agent_error(data)
        elif isinstance(data, SeerAgentResponse):
            return cls._render_agent_response(data, link_decorator)
        elif isinstance(data, SeerInvestigationStarted):
            return cls._render_investigation_started(data, link_decorator)
        elif isinstance(data, SeerInvestigationError):
            return cls._render_investigation_error(data)
        elif isinstance(data, SeerInvestigationStatus):
            return cls._render_investigation_status(data, link_decorator)
        elif isinstance(data, SeerInvestigationConclusion):
            return cls._render_investigation_conclusion(data, link_decorator)
        elif isinstance(data, SeerInvestigationNextSteps):
            return cls._render_investigation_next_steps(data)
        elif isinstance(data, SeerAutomationRunStarted):
            return cls._render_automation_run_started(data, rendered_template, link_decorator)
        else:
            raise ValueError(f"SeerSlackRenderer does not support {data.__class__.__name__}")

    @classmethod
    def _render_section(cls, text: str, expand: bool | None = None) -> SectionBlock:
        # Slack rejects blocks >3000 characters, truncate anything exceeding that
        return SectionBlock(
            text=MarkdownTextObject(text=truncatechars(text, SectionBlock.text_max_length)),
            # Without expand, Slack hides long text behind "Show more"
            expand=expand,
        )

    @classmethod
    def create_first_block_id(cls, group_id: int, run_id: int | None) -> str:
        # The action handler will fail if the first block's block_id is not JSON-encoded with
        # group data, so we have to modify that block when emitting actions.
        return orjson.dumps({"issue": group_id, "run_id": run_id}).decode()

    @classmethod
    def _render_autofix_button(
        cls, data: SeerAutofixTrigger, style: str | None = "primary"
    ) -> ButtonElement:
        from sentry.integrations.slack.message_builder.routing import encode_action_id
        from sentry.integrations.slack.message_builder.types import SlackAction

        return ButtonElement(
            text=AUTOFIX_CONFIG[data.stopping_point]["label"],
            style=style,
            value=data.stopping_point,
            action_id=encode_action_id(
                action=SlackAction.SEER_AUTOFIX_START.value,
                organization_id=data.organization_id,
                project_id=data.project_id,
            ),
        )

    @classmethod
    def _render_handoff_button(
        cls,
        *,
        target: CodingAgentProviderType,
        organization_id: int,
        project_id: int,
    ) -> ButtonElement:
        from sentry.integrations.slack.message_builder.routing import encode_action_id
        from sentry.integrations.slack.message_builder.types import SlackAction

        return ButtonElement(
            text=f"Hand off to {HANDOFF_TARGET_LABELS[target]}",
            style="primary",
            action_id=encode_action_id(
                action=SlackAction.SEER_AUTOFIX_HANDOFF.value,
                organization_id=organization_id,
                project_id=project_id,
            ),
        )

    @classmethod
    def _render_out_of_credits(
        cls,
        data: SeerAutofixOutOfCredits | SeerAgentOutOfCredits,
        link_decorator: NotificationLinkDecorator,
    ) -> SlackRenderable:
        from sentry.integrations.slack.message_builder.routing import encode_action_id
        from sentry.integrations.slack.message_builder.types import SlackAction
        from sentry.models.organization import Organization

        message = data.message
        blocks: list[Block] = [SectionBlock(text=message)]

        try:
            organization = Organization.objects.get_from_cache(id=data.organization_id)
        except Organization.DoesNotExist:
            return SlackRenderable(blocks=blocks, text=message)

        fragment = SEER_AUTO_RELOAD_MODAL_FRAGMENT
        if data.denial_reason:
            fragment += f":{data.denial_reason}"
        blocks.append(
            ActionsBlock(
                elements=[
                    ButtonElement(
                        text="Configure auto-reload",
                        style="primary",
                        url=link_decorator.decorate_url(
                            organization.absolute_url(
                                f"/settings/{organization.slug}/billing/overview/",
                                fragment=fragment,
                            )
                        ),
                        action_id=encode_action_id(
                            action=SlackAction.SEER_VIEW_BILLING.value,
                            organization_id=data.organization_id,
                            project_id=None,
                        ),
                    )
                ]
            )
        )
        return SlackRenderable(blocks=blocks, text=message)

    @classmethod
    def _render_autofix_error(cls, data: SeerAutofixError) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                cls._render_section(data.error_title),
                cls._render_section(f">{data.error_message}"),
            ],
            text=f"Seer stumbled: {data.error_title}",
        )

    @classmethod
    def _render_autofix_stopped(cls, data: SeerAutofixStopped) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                SectionBlock(text="Seer stopped early"),
                cls._render_section(f">{data.reason}"),
                cls._render_section(f"*Suggestion:* {data.suggestion}"),
            ],
            text="Seer stopped early",
        )

    @classmethod
    def _render_autofix_update(
        cls, data: SeerAutofixUpdate, link_decorator: NotificationLinkDecorator
    ) -> SlackRenderable:
        from sentry.integrations.slack.message_builder.routing import encode_action_id
        from sentry.integrations.slack.message_builder.types import SlackAction

        first_block_id = cls.create_first_block_id(group_id=data.group_id, run_id=data.run_id)
        link_button = cls._render_link_button(
            organization_id=data.organization_id,
            project_id=data.project_id,
            group_link=link_decorator.decorate_url(data.group_link),
        )
        action_elements: list[InteractiveElement] = [link_button]
        if data.handoff_target and data.current_point == AutofixStoppingPoint.ROOT_CAUSE:
            action_elements.append(
                cls._render_handoff_button(
                    target=data.handoff_target,
                    organization_id=data.organization_id,
                    project_id=data.project_id,
                )
            )
        elif data.has_next_trigger:
            action_elements.append(
                cls._render_autofix_button(data=SeerAutofixTrigger.from_update(data))
            )

        blocks = [
            block
            for update in [*data.earlier_stages, data]
            for block in cls._render_autofix_sections(update)
        ]
        blocks[0].block_id = first_block_id
        if isinstance(data.ending, SeerAutofixStopped):
            blocks.extend(cls._render_autofix_stopped(data.ending)["blocks"])
        elif isinstance(data.ending, SeerAutofixOutOfCredits):
            blocks.extend(cls._render_out_of_credits(data.ending, link_decorator)["blocks"])
        elif isinstance(data.ending, SeerAutofixError):
            blocks.extend(cls._render_autofix_error(data.ending)["blocks"])
        for index, pr in enumerate(data.pull_requests[:MAX_PRS]):
            action_elements.append(
                LinkButtonElement(
                    text=f"View PR (#{pr['pr_number']})",
                    style="primary",
                    url=link_decorator.decorate_url(pr["pr_url"]),
                    action_id=encode_action_id(
                        action=SlackAction.SEER_AUTOFIX_VIEW_PR.value,
                        organization_id=data.organization_id,
                        project_id=data.project_id,
                        suffix=f"{index}-{pr['pr_number']}",
                    ),
                )
            )

        if action_elements:
            blocks.append(ActionsBlock(elements=action_elements))

        return SlackRenderable(blocks=blocks, text="Seer has emerged with news from its voyage")

    @classmethod
    def _render_autofix_sections(cls, data: SeerAutofixUpdate) -> list[Block]:
        config = AUTOFIX_CONFIG[data.current_point]
        blocks: list[Block] = [SectionBlock(text=MarkdownTextObject(text=config["heading"]))]

        if data.summary:
            blocks.append(cls._render_section(data.summary))
        if data.reasoning:
            if data.reasoning_header:
                blocks.append(
                    SectionBlock(text=MarkdownTextObject(text=f"*{data.reasoning_header}*"))
                )
            parts = [RichTextElementParts.Text(text=item) for item in data.reasoning[:MAX_STEPS]]
            sections = [RichTextSectionElement(elements=[part]) for part in parts]
            list_element = RichTextListElement(style="ordered", indent=0, elements=sections)
            blocks.append(RichTextBlock(elements=[list_element]))
        if data.steps:
            if data.steps_header:
                blocks.append(SectionBlock(text=MarkdownTextObject(text=f"*{data.steps_header}*")))
            parts = [RichTextElementParts.Text(text=step) for step in data.steps[:MAX_STEPS]]
            sections = [RichTextSectionElement(elements=[part]) for part in parts]
            list_element = RichTextListElement(style="ordered", indent=0, elements=sections)
            blocks.append(RichTextBlock(elements=[list_element]))
        if data.changes:
            for change in data.changes[:MAX_CHANGES]:
                change_mrkdwn = [f"_In {change['repo_name']}_:"]
                if change.get("title"):
                    change_mrkdwn.append(f"*{change['title']}*")

                if change.get("description"):
                    change_mrkdwn.append(f"{change['description']}")
                text = "\n".join(change_mrkdwn)
                if diff := change.get("diff"):
                    # Cut the diff, not the fence, so the code block stays closed.
                    max_diff_length = SectionBlock.text_max_length - len(text) - len("\n``````")
                    if max_diff_length >= len("..."):
                        text += f"\n```{truncatechars(diff, max_diff_length)}```"
                blocks.append(cls._render_section(text))
        return blocks

    @classmethod
    def _render_agent_error(cls, data: SeerAgentError) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                cls._render_section(data.error_title),
                cls._render_section(f">{data.error_message}"),
            ],
            text=f"Seer stumbled: {data.error_title}",
        )

    @classmethod
    def _render_investigation_started(
        cls, data: SeerInvestigationStarted, link_decorator: NotificationLinkDecorator
    ) -> SlackRenderable:
        starter = f"<@{data.slack_user_id}>" if data.slack_user_id else "Sentry"
        investigation_url = link_decorator.decorate_url(data.investigation_url)
        return SlackRenderable(
            blocks=[
                MarkdownBlock(
                    text=f"{starter} started a [Seer investigation]({investigation_url}) for this alert."
                )
            ],
            text=f"{starter} started a Seer investigation for this alert.",
        )

    @classmethod
    def render_investigation_link_button(
        cls, investigation_url: str, link_decorator: NotificationLinkDecorator
    ) -> ButtonElement:
        return ButtonElement(
            text="Open investigation",
            url=link_decorator.decorate_url(investigation_url),
            value="link_clicked",
        )

    @classmethod
    def _render_automation_run_started(
        cls,
        data: SeerAutomationRunStarted,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> SlackRenderable:
        from sentry.integrations.slack.utils.escape import escape_slack_text

        (action,) = rendered_template.actions
        automation_url = link_decorator.decorate_url(data.automation_url)
        automation_name = escape_slack_text(data.automation_name)
        section = SectionBlock(
            text=MarkdownTextObject(text=f"*<{automation_url}|{automation_name}>* started a run"),
            accessory=ButtonElement(
                text=action.label,
                url=link_decorator.decorate_url(action.link),
                value="link_clicked",
            ),
        )
        return SlackRenderable(blocks=[section], text=rendered_template.subject_text)

    @classmethod
    def _render_investigation_error(cls, data: SeerInvestigationError) -> SlackRenderable:
        text = f"Seer couldn't start an investigation: {data.error_message}"
        return SlackRenderable(blocks=[MarkdownBlock(text=text)], text=text)

    @classmethod
    def _render_progress(cls, data: SeerInvestigationStatus) -> list[Block]:
        if not data.progress:
            return []
        return [
            TaskCardBlock(
                task_id="investigation-progress",
                title=data.progress["title"],
                status=data.progress["status"],
                details=RichTextBlock(
                    elements=[
                        RichTextSectionElement(
                            elements=[RichTextElementParts.Text(text=data.progress["detail"])]
                        )
                    ]
                ),
            )
        ]

    @classmethod
    def _render_investigation_status(
        cls, data: SeerInvestigationStatus, link_decorator: NotificationLinkDecorator
    ) -> SlackRenderable:
        from sentry.integrations.slack.utils.escape import escape_slack_text

        text = f"Investigating {data.title}"
        header = f"*{escape_slack_text(text)}*"
        if data.subtitle:
            header += f"\n{escape_slack_text(data.subtitle)}"
        bold = RichTextElementParts.TextStyle(bold=True)
        blocks: list[Block] = [cls._render_section(header)]
        for index, hypothesis in enumerate(data.hypotheses, start=1):
            quote = RichTextQuoteElement(
                elements=[
                    RichTextElementParts.Text(
                        text=f"{index}. {hypothesis['statement']}", style=bold
                    ),
                    RichTextElementParts.Text(text=f"\n{hypothesis['label']}", style=bold),
                    RichTextElementParts.Text(text=f"\n{hypothesis['detail']}"),
                ]
            )
            blocks.append(RichTextBlock(elements=[quote]))
        blocks.extend(cls._render_progress(data))
        if not data.progress or data.progress["status"] != "complete":
            blocks.append(DividerBlock())
            blocks.append(
                ActionsBlock(
                    elements=[
                        ButtonElement(
                            text="View full investigation",
                            style="primary",
                            url=link_decorator.decorate_url(data.investigation_url),
                            value="link_clicked",
                        )
                    ]
                )
            )
        return SlackRenderable(blocks=blocks, text=escape_slack_text(text))

    @classmethod
    def _render_investigation_conclusion(
        cls, data: SeerInvestigationConclusion, link_decorator: NotificationLinkDecorator
    ) -> SlackRenderable:
        from sentry.integrations.slack.utils.escape import escape_slack_text

        text = f"*{escape_slack_text(data.summary)}*"
        if data.summary_description:
            text += f"\n{escape_slack_text(data.summary_description)}"
        blocks: list[Block] = [cls._render_section(text)]
        if data.next_step:
            next_step = (
                f"*Suggested next step:* {escape_slack_text(data.next_step['title'])}\n"
                f"{escape_slack_text(data.next_step['rationale'])}"
            )
            blocks.append(cls._render_section(next_step, expand=True))
        blocks.append(DividerBlock())
        blocks.append(
            ActionsBlock(
                elements=[
                    ButtonElement(
                        text="View full investigation",
                        style="primary",
                        url=link_decorator.decorate_url(data.investigation_url),
                        value="link_clicked",
                    )
                ]
            )
        )
        return SlackRenderable(blocks=blocks, text="Seer finished the investigation")

    @classmethod
    def _render_investigation_next_steps(cls, data: SeerInvestigationNextSteps) -> SlackRenderable:
        from sentry.integrations.slack.utils.escape import escape_slack_text

        text = "Here's what you should do next:"
        blocks: list[Block] = [cls._render_section(text)]
        for index, step in enumerate(data.next_steps, start=1):
            blocks.append(
                cls._render_section(
                    f"*{index}. {escape_slack_text(step['title'])}*\n"
                    f"{escape_slack_text(step['rationale'])}",
                    expand=True,
                )
            )
        return SlackRenderable(blocks=blocks, text=text)

    @classmethod
    def _render_agent_response(
        cls, data: SeerAgentResponse, link_decorator: NotificationLinkDecorator
    ) -> SlackRenderable:
        from sentry import features
        from sentry.models.organization import Organization
        from sentry.seer.endpoints.utils import get_seer_run

        blocks: list[Block] = [MarkdownBlock(text=data.summary)]
        if data.repo_pr_states:
            pr_status = "\n".join(cls._render_agent_pr_state(pr) for pr in data.repo_pr_states)
            blocks.append(ContextBlock(elements=[MarkdownTextObject(text=pr_status)]))
        try:
            organization = Organization.objects.get_from_cache(id=data.organization_id)
        except Organization.DoesNotExist:
            organization = None
        if organization and features.has("organizations:seer-run-id-in-slack", organization):
            # Explore Agents conversations use SeerRun.uuid (gen_ai.conversation.id),
            # not Seer's numeric DbRunState id from the Slack payload.
            seer_run = get_seer_run(data.run_id, organization)
            if seer_run is not None:
                conversation_id = str(seer_run.uuid)
                run_url = organization.absolute_url(
                    f"/organizations/{organization.slug}/explore/agents/conversations/{conversation_id}/"
                )
                run_url = link_decorator.decorate_url(run_url)
                blocks.append(
                    ContextBlock(
                        elements=[
                            MarkdownTextObject(text=f"Agent Trace: <{run_url}|{conversation_id}>")
                        ]
                    )
                )

        if data.missing_scope_settings_url:
            blocks.extend(
                cls.render_missing_scope_footer(
                    link_decorator.decorate_url(data.missing_scope_settings_url)
                )
            )

        return SlackRenderable(blocks=blocks, text="Seer Agent has finished")

    @staticmethod
    def _render_agent_pr_state(pr: RepoPRState) -> str:
        repo_text = f"`{pr.repo_name}`"
        pr_text = f"<{pr.pr_url}|{pr.repo_name}#{pr.pr_number}>" if pr.pr_url else repo_text
        match pr.pr_creation_status:
            case "creating":
                return (
                    f"Updating {pr_text}..." if pr.pr_number else f"Creating a PR in {repo_text}..."
                )
            case "error" if pr.pr_creation_error_code == OUT_OF_CREDITS:
                return f"Couldn't push to {pr_text}: your organization does not have enough Seer credit"
            case "error":
                return f"Latest push failed for {pr_text}"
            case "completed":
                commit = f" (`{pr.commit_sha[:7]}`)" if pr.commit_sha else ""
                return f"Latest push complete for {pr_text}{commit}"
            case _:
                return pr_text

    @classmethod
    def _render_link_button(
        cls,
        *,
        organization_id: int,
        project_id: int,
        group_link: str,
        text: str = "View in Sentry",
    ) -> LinkButtonElement:
        from sentry.integrations.slack.message_builder.routing import encode_action_id
        from sentry.integrations.slack.message_builder.types import SlackAction

        return LinkButtonElement(
            text=text,
            url=group_link,
            action_id=encode_action_id(
                action=SlackAction.SEER_AUTOFIX_VIEW_IN_SENTRY.value,
                organization_id=organization_id,
                project_id=project_id,
            ),
        )

    @classmethod
    def render_footer_blocks(
        cls,
        data: SeerAutofixUpdate,
        link_decorator: NotificationLinkDecorator,
        extra_text: str | None = None,
        has_complete_stage: bool = True,
    ) -> list[Block]:
        if data.handoff_target is not None:
            label = HANDOFF_TARGET_LABELS[data.handoff_target]
            raw_text = f"{label}'s got this" if has_complete_stage else f"Handing off to {label}..."
        else:
            config = AUTOFIX_CONFIG[data.current_point]
            raw_text = config["completed_text"] if has_complete_stage else config["working_text"]
        markdown_text = f"_{raw_text}_"

        if extra_text:
            markdown_text += f"\n_{extra_text}_"

        blocks: list[Block] = [
            SectionBlock(
                text=MarkdownTextObject(text=markdown_text),
                accessory=cls._render_link_button(
                    organization_id=data.organization_id,
                    project_id=data.project_id,
                    group_link=link_decorator.decorate_url(data.group_link),
                ),
            ),
        ]

        if settings.DEBUG:
            blocks.append(ContextBlock(elements=[PlainTextObject(text=f"Run ID: {data.run_id}")]))

        return blocks

    @classmethod
    def render_missing_scope_footer(cls, settings_url: str) -> list[Block]:
        """Return a context block warning that optional history scopes are missing."""
        footer_text = (
            f"_I am only able to see the message with the mention. I can't read the whole thread. "
            f"<{settings_url}|Reinstall me> to change that._"
        )
        return [ContextBlock(elements=[MarkdownTextObject(text=footer_text)])]

    @classmethod
    def render_autofix_button(cls, group: Group) -> InteractiveElement:
        """
        Returns an autofix button for manual RCA trigger.
        """

        return cls._render_autofix_button(
            data=SeerAutofixTrigger(
                group_id=group.id,
                project_id=group.project_id,
                organization_id=group.project.organization_id,
                stopping_point=AutofixStoppingPoint.ROOT_CAUSE,
            ),
            style=None,
        )
