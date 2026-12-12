import logging
from typing import Any, NotRequired, TypedDict

from django.db.models import Q
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
    SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
)
from taskbroker_client.retry import Retry

from sentry import features, options
from sentry.constants import ENABLE_SEER_CODING_DEFAULT
from sentry.inbox.issue import ISSUE_PR_READY_FOR_REVIEW, IssuePRReadyForReviewData
from sentry.inbox.types import SYSTEM_ACTOR as INBOX_SYSTEM_ACTOR
from sentry.inbox.types import InboxActor
from sentry.investigations.services import create_agentic_breached_metric_investigation
from sentry.investigations.services.breached_metrics import BreachedMetricSource
from sentry.issues.action_log.publish import action_context_scope
from sentry.issues.action_log.types import SYSTEM_ACTOR, ActionSource, GroupActionActor
from sentry.locks import locks
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notebooks.telemetry import record_notebook_started
from sentry.notifications.platform.inbox import create_inbox_items
from sentry.notifications.platform.strategies.issue_owners import IssueOwnersActivityAlertStrategy
from sentry.organizations.services.organization import RpcOrganization
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_models import CodingAgentState, SeerRunState
from sentry.seer.agent.client_utils import fetch_run_status
from sentry.seer.agent.model_selection import (
    CHAT_RUN_SOURCES,
    ModelSelection,
    can_pick_chat_model,
    get_org_default_chat_model_selection,
    get_seer_models,
)
from sentry.seer.agent.on_completion_hook import AgentOnCompletionHook
from sentry.seer.autofix.commit_author import commit_author_for_user
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.dispatch import (
    check_autofix_billing,
    get_run_billing_feature,
    should_use_single_run,
    single_run_writes_code,
)
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import (
    AutofixStoppingPoint,
    get_automation_handoff,
    is_issue_category_eligible,
)
from sentry.seer.credits import SeerOperation
from sentry.seer.entrypoints.cache import (
    SeerOperatorAgentCache,
    SeerOperatorAutofixCache,
    SeerOperatorInvestigationCache,
)
from sentry.seer.entrypoints.metrics import (
    SeerOperatorEventLifecycleMetric,
    SeerOperatorInteractionType,
)
from sentry.seer.entrypoints.registry import (
    agent_entrypoint_registry,
    autofix_entrypoint_registry,
    investigation_entrypoint_registry,
)
from sentry.seer.entrypoints.types import (
    SeerAgentEntrypoint,
    SeerAutofixEntrypoint,
    SeerEntrypointKey,
    SeerInvestigationEntrypoint,
    SeerOperatorCacheResult,
)
from sentry.seer.models import SeerPermissionError
from sentry.seer.seer_setup import has_seer_access
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.types.activity import ActivityType
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.safe import get_path, safe_execute
from sentry.viewer_context import ActorId, ActorType

SEER_EVENT_TO_ACTIVITY_TYPE: dict[SentryAppEventType, ActivityType] = {
    SentryAppEventType.SEER_ROOT_CAUSE_STARTED: ActivityType.SEER_RCA_STARTED,
    SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED: ActivityType.SEER_RCA_COMPLETED,
    SentryAppEventType.SEER_SOLUTION_STARTED: ActivityType.SEER_SOLUTION_STARTED,
    SentryAppEventType.SEER_SOLUTION_COMPLETED: ActivityType.SEER_SOLUTION_COMPLETED,
    SentryAppEventType.SEER_CODING_STARTED: ActivityType.SEER_CODING_STARTED,
    SentryAppEventType.SEER_CODING_COMPLETED: ActivityType.SEER_CODING_COMPLETED,
    SentryAppEventType.SEER_PR_CREATED: ActivityType.SEER_PR_CREATED,
    SentryAppEventType.SEER_PR_READY_FOR_REVIEW: ActivityType.SEER_PR_READY_FOR_REVIEW,
    SentryAppEventType.SEER_ITERATION_STARTED: ActivityType.SEER_ITERATION_STARTED,
    SentryAppEventType.SEER_ITERATION_COMPLETED: ActivityType.SEER_ITERATION_COMPLETED,
    SentryAppEventType.SEER_STOPPED: ActivityType.SEER_STOPPED,
}


class SeerActivityAttribution(TypedDict):
    referrer: AutofixReferrer
    actor_user_id: NotRequired[int]


ITERATION_REFERRER_TO_ACTION_SOURCE: dict[AutofixReferrer, ActionSource] = {
    AutofixReferrer.GROUP_AUTOFIX_ENDPOINT: ActionSource.API,
    AutofixReferrer.CLI: ActionSource.SENTRY_CLI,
    AutofixReferrer.LINEAR_AGENT: ActionSource.API,
    AutofixReferrer.MCP: ActionSource.MCP,
    AutofixReferrer.WEB: ActionSource.WEB,
    AutofixReferrer.GITHUB_PR_COMMENT: ActionSource.GITHUB,
    AutofixReferrer.GITHUB_PR_REVIEW: ActionSource.GITHUB,
    AutofixReferrer.GITHUB_CHECK_SUITE: ActionSource.GITHUB,
    AutofixReferrer.UNKNOWN: ActionSource.UNKNOWN,
}

logger = logging.getLogger(__name__)


def _get_replaced_thread_model(client: SeerAgentClient, run_id: int) -> ModelSelection | None:
    """The model and effort that replaced the conversation's retired model, else None."""
    seer_models = get_seer_models()
    if not seer_models.successors:
        # Nothing replaces a thread's model before the first retirement, so until then we skip
        # reading it from Seer, and a thread keeps an effort its model dropped. Entries keep their
        # retired aliases, so after the first retirement every reply reads it.
        return None
    try:
        stored = client.get_run(run_id).model_selection
    except Exception:
        # The model only matters once retired, so we still send the message without it.
        logger.exception(
            "seer.operator.read_thread_model_failed",
            extra={"organization_id": client.organization.id, "run_id": run_id},
        )
        return None
    return seer_models.replacement(stored.dict() if stored is not None else None)


# The cache here will not stop entrypoints from triggering autofixupdates, it only affects the
# entrypoint's ability to receive updates from those triggers. So 12 is plenty, even accounting for
# incidents, since a run should not take nearly that long to complete.
PROCESS_AUTOFIX_TIMEOUT_SECONDS = 60 * 5  # 5 minutes
PROCESS_INVESTIGATION_TIMEOUT_SECONDS = 60

AGENT_REFRESH_TIMEOUT_SECONDS = 60


def has_seer_autofix_entrypoint_access(
    *,
    organization: Organization,
    entrypoint_key: SeerEntrypointKey | None = None,
) -> bool:
    """
    Checks if the organization has access to Seer and at least one autofix entrypoint.
    If an entrypoint_key is provided, ensures the organization has access to that specific
    autofix entrypoint.
    """
    if not has_seer_access(organization):
        return False

    if entrypoint_key:
        if entrypoint_key not in autofix_entrypoint_registry.registrations:
            logger.error(
                "seer.operator.invalid_entrypoint_key",
                extra={
                    "entrypoint_key": str(entrypoint_key),
                    "organization_id": organization.id,
                },
            )
            return False
        entrypoint_cls = autofix_entrypoint_registry.registrations[entrypoint_key]
        return entrypoint_cls.has_access(organization)

    return any(
        entrypoint_cls.has_access(organization=organization)
        for entrypoint_cls in autofix_entrypoint_registry.registrations.values()
    )


class SeerAutofixOperator[CachePayloadT]:
    """
    A class that connects to entrypoint implementations and runs operations for Seer with them.
    It does this to ensure all entrypoints have consistent behavior and responses.
    """

    def __init__(self, entrypoint: SeerAutofixEntrypoint[CachePayloadT]):
        self.entrypoint = entrypoint

    @classmethod
    def has_access(
        cls,
        *,
        organization: Organization,
        entrypoint_key: SeerEntrypointKey | None = None,
    ) -> bool:
        return has_seer_autofix_entrypoint_access(
            organization=organization, entrypoint_key=entrypoint_key
        )

    @classmethod
    def can_trigger_autofix(cls, *, group: Group) -> bool:
        """
        Checks if a group is permitted to trigger autofix.
        Validates Seer access for the organization, the issue category, and that the
        organization can pay for the run it would start.
        """
        if not has_seer_access(group.organization) or not is_issue_category_eligible(group):
            return False
        writes_code = should_use_single_run(
            group, AutofixStep.ROOT_CAUSE
        ) and single_run_writes_code(group, None)
        try:
            check_autofix_billing(
                group.organization,
                SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
                (
                    SeerOperation.AUTOFIX_SINGLE_RUN
                    if writes_code
                    else SeerOperation.AUTOFIX_ROOT_CAUSE
                ),
                is_new_run=True,
                # Free cohort orgs have no subscription, so the quota check always fails for them.
                skip_quota_for_free_cohort=True,
            )
        except (NoSeerQuotaException, SeerOutOfCreditsException):
            return False
        return True

    def trigger_autofix(
        self,
        *,
        group: Group,
        user: User | RpcUser,
        stopping_point: AutofixStoppingPoint,
        instruction: str | None = None,
        run_id: int | None = None,
    ) -> None:
        self.trigger_autofix_agent(
            group=group,
            user=user,
            stopping_point=stopping_point,
            instruction=instruction,
            run_id=run_id,
        )

    def trigger_autofix_agent(
        self,
        *,
        group: Group,
        user: User | RpcUser,
        stopping_point: AutofixStoppingPoint,
        instruction: str | None = None,
        run_id: int | None = None,
    ) -> None:
        from sentry.seer.autofix.autofix_agent import (
            get_autofix_agent_state,
            get_autofix_run_state,
            trigger_autofix_agent,
            trigger_push_changes,
        )
        from sentry.seer.autofix.feature.models import FEATURE_ID as AUTOFIX_FEATURE_ID
        from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
        from sentry.seer.autofix.steps import AutofixStep

        event_lifecyle = SeerOperatorEventLifecycleMetric(
            interaction_type=SeerOperatorInteractionType.OPERATOR_TRIGGER_AUTOFIX,
            entrypoint_key=self.entrypoint.key,
        )

        with event_lifecyle.capture() as lifecycle:
            lifecycle.add_extras(
                {
                    "group_id": str(group.id),
                    "user_id": str(user.id),
                    "stopping_point": str(stopping_point),
                }
            )

            try:
                existing_state = get_autofix_agent_state(
                    group.organization, group.id, sources=(AUTOFIX_FEATURE_ID,)
                )
                if run_id is not None and (
                    existing_state is None or existing_state.run_id != run_id
                ):
                    existing_state = get_autofix_run_state(group, run_id)
                single_run_state = (
                    get_autofix_agent_state(
                        group.organization, group.id, sources=(SINGLE_RUN_FEATURE_ID,)
                    )
                    if run_id is None
                    else None
                )
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_autofix_error(
                        error="Encountered an error while talking to Seer"
                    )
                lifecycle.record_failure(failure_reason=e)
                return
            blocking_state = existing_state
            has_complete_stage = (
                get_autofix_explorer_status(stopping_point, existing_state)
                if existing_state
                else None
            )
            if (
                has_complete_stage is None
                and single_run_state is not None
                and single_run_state.status != "error"
            ):
                blocking_state = single_run_state
                has_complete_stage = single_run_state.status != "processing"
            if blocking_state:
                lifecycle.add_extras(
                    {
                        "existing_run_id": str(blocking_state.run_id),
                        "existing_run_status": str(blocking_state.status),
                    }
                )

            # For now, we don't support re-runs over slack -- it causes a confusing UX without
            # reliably being able to edit messages.
            if blocking_state and has_complete_stage is not None:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_ALREADY_EXISTS,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_autofix_already_exists(
                        run_id=blocking_state.run_id,
                        has_complete_stage=has_complete_stage,
                    )
                return

            try:
                if not run_id:
                    with action_context_scope(ActionSource.SLACK, GroupActionActor.user(user.id)):
                        run = trigger_autofix_agent(
                            group=group,
                            step=AutofixStep.ROOT_CAUSE,
                            referrer=AutofixReferrer.SLACK,
                            run_id=None,
                            user=user,
                            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
                        )
                        run_id = run.seer_run_state_id
                        Activity.objects.create_group_activity(
                            group,
                            ActivityType.TRIGGER_AUTOFIX,
                            user_id=user.id,
                            data={"referrer": AutofixReferrer.SLACK.value},
                            send_notification=False,
                        )
                elif stopping_point == AutofixStoppingPoint.OPEN_PR:
                    trigger_push_changes(
                        group,
                        run_id,
                        legacy_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
                        referrer=AutofixReferrer.SLACK,
                        author=commit_author_for_user(
                            user,
                            group.organization.id,
                            referrer="autofix_open_pr_slack",
                        ),
                        state=existing_state,
                    )
                else:
                    assert existing_state is not None
                    # NOTE: Stopping point here is really just what
                    # step to run next. Not the same as the stopping_point
                    # argument supported by `trigger_autofix_agent` which allows one
                    # to run multiple steps at once
                    trigger_autofix_agent(
                        group=group,
                        step=AutofixStep.from_autofix_stopping_point(stopping_point),
                        referrer=AutofixReferrer.SLACK,
                        run_id=run_id,
                        billing_feature=get_run_billing_feature(
                            existing_state,
                            legacy_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
                        ),
                        user=user,
                    )
            except NoSeerQuotaException:
                error = "No budget for Seer Autofix"
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_autofix_error(error=error)
                lifecycle.record_failure(failure_reason=error)
                return
            except SeerOutOfCreditsException as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_OUT_OF_CREDITS,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_autofix_out_of_credits(
                        started=run_id is not None, denial_reason=e.denial_reason
                    )
                lifecycle.record_halt(halt_reason="not_enough_seer_credits")
                return
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_autofix_error(
                        error="Encountered an error while talking to Seer"
                    )
                lifecycle.record_failure(failure_reason=e)
                return

            assert run_id is not None
            lifecycle.add_extra("run_id", str(run_id))

            # Let the entrypoint signal to the external service that the run started
            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_SUCCESS,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                self.entrypoint.on_trigger_autofix_success(run_id=run_id)

            # Create a cache payload that will be picked up for subsequent updates
            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_CREATE_AUTOFIX_CACHE_PAYLOAD,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                cache_payload = self.entrypoint.create_autofix_cache_payload()

            if not cache_payload:
                return
            cache_result = SeerOperatorAutofixCache.populate_post_autofix_cache(
                entrypoint_key=str(self.entrypoint.key),
                cache_payload=cache_payload,
                run_id=run_id,
            )
            lifecycle.add_extras(
                {
                    "cache_key": cache_result["key"],
                    "cache_source": cache_result["source"],
                }
            )

    def trigger_handoff(
        self,
        *,
        group: Group,
        run_id: int,
    ) -> None:
        from sentry.locks import locks
        from sentry.seer.autofix.autofix_agent import trigger_coding_agent_handoff
        from sentry.seer.autofix.constants import CodingAgentStatus
        from sentry.seer.autofix.utils import CodingAgentProviderType
        from sentry.utils.locking import UnableToAcquireLock

        event_lifecycle = SeerOperatorEventLifecycleMetric(
            interaction_type=SeerOperatorInteractionType.OPERATOR_TRIGGER_HANDOFF,
            entrypoint_key=self.entrypoint.key,
        )

        with event_lifecycle.capture() as lifecycle:
            lifecycle.add_extras({"group_id": str(group.id), "run_id": str(run_id)})

            handoff_config = get_automation_handoff(group.project.get_option)
            if handoff_config is None:
                # Handoff was unset between message render and click.
                lifecycle.record_halt(halt_reason="no_handoff_configured")
                return

            try:
                target = CodingAgentProviderType(handoff_config.target)
            except ValueError:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_HANDOFF_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_handoff_error(
                        error="Encountered an error handing off to the agent"
                    )
                lifecycle.record_failure(failure_reason="invalid_handoff_target")
                return

            lifecycle.add_extras(
                {"target": target.value, "integration_id": str(handoff_config.integration_id)}
            )

            try:
                agent_state = fetch_run_status(run_id=run_id, organization=group.organization)
                coding_agents: list[CodingAgentState] = list(agent_state.coding_agents.values())
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_HANDOFF_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_handoff_error(
                        error="Encountered an error while talking to Seer"
                    )
                lifecycle.record_failure(failure_reason=e)
                return

            lock_key = f"autofix:trigger_handoff:{self.entrypoint.key}:{group.id}:{run_id}"
            lock = locks.get(lock_key, duration=30, name="autofix_trigger_handoff")
            try:
                with lock.acquire():
                    non_failed = [
                        a for a in coding_agents if a.status != CodingAgentStatus.FAILED.value
                    ]
                    if non_failed:
                        has_complete_stage = any(
                            a.status == CodingAgentStatus.COMPLETED.value for a in non_failed
                        )
                        lifecycle.add_extra("active_agents", str(len(non_failed)))
                        with SeerOperatorEventLifecycleMetric(
                            interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_HANDOFF_ALREADY_EXISTS,
                            entrypoint_key=self.entrypoint.key,
                        ).capture():
                            self.entrypoint.on_trigger_handoff_already_exists(
                                run_id=run_id, target=target, has_complete_stage=has_complete_stage
                            )
                        lifecycle.record_halt(halt_reason="agent_already_active")
                        return
                    trigger_coding_agent_handoff(
                        group=group,
                        run_id=run_id,
                        referrer=AutofixReferrer.SLACK,
                        integration_id=handoff_config.integration_id,
                    )
            except UnableToAcquireLock as e:
                lifecycle.record_halt(halt_reason=e)
                return
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_HANDOFF_ERROR,
                    entrypoint_key=self.entrypoint.key,
                ).capture():
                    self.entrypoint.on_trigger_handoff_error(
                        error="Encountered an error while launching the coding agent"
                    )
                lifecycle.record_failure(failure_reason=e)
                return

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_HANDOFF_SUCCESS,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                self.entrypoint.on_trigger_handoff_success(run_id=run_id, target=target)


def has_seer_agent_entrypoint_access(
    *,
    organization: Organization | RpcOrganization,
    entrypoint_key: SeerEntrypointKey | None = None,
) -> bool:
    """
    Checks if the organization has access to Seer Agent and at least one agent entrypoint.
    If an entrypoint_key is provided, ensures the organization has access to that specific
    agent entrypoint.

    Should not be called from the CONTROL silo since ``has_seer_agent_access_with_detail``
    depends on subscription context that getsentry's FlagpoleFeatureHandler does not
    populate in control silo.
    """
    from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail

    has_access, _ = has_seer_agent_access_with_detail(organization, None)
    if not has_access:
        return False

    if entrypoint_key:
        if entrypoint_key not in agent_entrypoint_registry.registrations:
            logger.error(
                "seer.operator.invalid_agent_entrypoint_key",
                extra={
                    "entrypoint_key": str(entrypoint_key),
                    "organization_id": organization.id,
                },
            )
            return False
        entrypoint_cls = agent_entrypoint_registry.registrations[entrypoint_key]
        return entrypoint_cls.has_access(organization)

    return any(
        entrypoint_cls.has_access(organization=organization)
        for entrypoint_cls in agent_entrypoint_registry.registrations.values()
    )


class SeerAgentOperator[CachePayloadT]:
    """
    A class that connects to entrypoint implementations and runs Seer Agent operations.
    It does this to ensure all entrypoints have consistent behavior and responses.
    """

    def __init__(self, entrypoint: SeerAgentEntrypoint[CachePayloadT]):
        self.entrypoint = entrypoint

    @classmethod
    def has_access(
        cls,
        *,
        organization: Organization | RpcOrganization,
        entrypoint_key: SeerEntrypointKey | None = None,
    ) -> bool:
        return has_seer_agent_entrypoint_access(
            organization=organization, entrypoint_key=entrypoint_key
        )

    def trigger_agent(
        self,
        *,
        organization: Organization,
        user: User | RpcUser | None,
        prompt: str,
        on_page_context: str | None = None,
        category_key: str,
        category_value: str,
        enable_turn_queue: bool = False,
    ) -> int | None:
        """
        Start or continue a Seer Agent run and return the run_id.
        If a run exists for this category (e.g. slack thread), continues it; otherwise starts new.
        Uses the entrypoint's Agent callbacks for success/error handling.
        """
        event_lifecycle = SeerOperatorEventLifecycleMetric(
            interaction_type=SeerOperatorInteractionType.OPERATOR_TRIGGER_AGENT,
            entrypoint_key=self.entrypoint.key,
        )

        with event_lifecycle.capture() as lifecycle:
            lifecycle.add_extras(
                {
                    "category_key": category_key,
                    "category_value": category_value,
                }
            )

            enable_code_mode_tools = "off"
            enable_investigation_tools = False
            enable_automation_tools = False
            has_create_pr = False
            if category_key == "slack_thread":
                enable_code_mode_tools = "only"
                # Same as Ask Seer; the client still checks the investigations feature and open membership.
                enable_investigation_tools = True
                enable_automation_tools = True
                # Same gate as Ask Seer. Seer only exposes write_pull_request when coding is also on.
                has_create_pr = features.has(
                    "organizations:ask-seer-create-pr", organization, actor=user
                )
            enable_coding = has_create_pr and organization.get_option(
                "sentry:enable_seer_coding", ENABLE_SEER_CODING_DEFAULT
            )
            # Token-billed organizations pay for the model, so with the rollout flag their new
            # conversations run on the model they set as default. A conversation on a retired model
            # moves to its successor even without the flag. Other organizations, and runs that
            # aren't chats, keep the model Seer or their feature chooses.
            is_token_billed_chat = category_key in CHAT_RUN_SOURCES and features.has(
                "organizations:token-billed-seer-enabled", organization, actor=user
            )

            try:
                # RpcUser is not in SeerAgentClient's type signature but works at runtime
                client = SeerAgentClient(
                    organization=organization,
                    user=user,
                    category_key=category_key,
                    category_value=category_value,
                    on_completion_hook=SeerOperatorCompletionHook,
                    # A failed run still owes the entrypoint a reply.
                    hook_call_on_failure=True,
                    is_interactive=True,
                    enable_coding=enable_coding,
                    enable_write_pull_request=enable_coding,
                    enable_code_mode_tools=enable_code_mode_tools,
                    enable_investigation_tools=enable_investigation_tools,
                    enable_automation_tools=enable_automation_tools,
                    # Entrypoints (e.g. Slack) render responses as plain markdown and
                    # can't display embed widgets, so the raw Markdoc tags would leak as
                    # text. Don't ask the agent to emit them in the first place.
                    enable_embeds=False,
                )
            except SeerPermissionError as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AGENT,
                    entrypoint_key=self.entrypoint.key,
                ).capture(assume_success=False):
                    self.entrypoint.on_trigger_agent_error(error=str(e))
                lifecycle.record_failure(failure_reason=e)
                return None

            try:
                # Discovery uses the local run mirror; continue/start stays remote.
                existing_run = client.latest_run(only_current_user=False)

                # Seer keeps a continued conversation on the model it runs on, even after the
                # organization changes its default, so we send one only to replace a retired one.
                if existing_run is not None and existing_run.run.seer_run_state_id is not None:
                    thread_run_id = existing_run.run.seer_run_state_id
                    run_id = client.continue_run(
                        billing_feature=(
                            billing.SEER_BILLING_FEATURE_SEER_AGENT_SLACK
                            if self.entrypoint.key == SeerEntrypointKey.SLACK
                            else billing.SEER_BILLING_FEATURE_SEER_AGENT
                        ),
                        run_id=thread_run_id,
                        prompt=prompt,
                        on_page_context=on_page_context,
                        model_selection=(
                            _get_replaced_thread_model(client, thread_run_id)
                            if is_token_billed_chat
                            else None
                        ),
                    ).seer_run_state_id
                    lifecycle.add_extra("continued", "true")
                else:
                    run_id = client.start_run(
                        prompt=prompt,
                        on_page_context=on_page_context,
                        enable_turn_queue=enable_turn_queue,
                        billing_feature=(
                            SEER_BILLING_FEATURE_SEER_AGENT_SLACK
                            if self.entrypoint.key == SeerEntrypointKey.SLACK
                            else None
                        ),
                        model_selection=(
                            get_org_default_chat_model_selection(organization)
                            if is_token_billed_chat and can_pick_chat_model(organization, user)
                            else None
                        ),
                    ).seer_run_state_id
                    lifecycle.add_extra("continued", "false")
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AGENT,
                    entrypoint_key=self.entrypoint.key,
                ).capture(assume_success=False):
                    self.entrypoint.on_trigger_agent_error(error="An unexpected error occurred")
                lifecycle.record_failure(failure_reason=e)
                return None

            assert run_id is not None
            lifecycle.add_extra("run_id", str(run_id))

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AGENT,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                self.entrypoint.on_trigger_agent_success(run_id=run_id)

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_CREATE_AGENT_CACHE_PAYLOAD,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                cache_payload = self.entrypoint.create_agent_cache_payload()

            SeerOperatorAgentCache.set(
                entrypoint_key=str(self.entrypoint.key),
                run_id=run_id,
                cache_payload=cache_payload,
            )

            return run_id


class SeerInvestigationOperator[CachePayloadT]:
    """
    Connects entrypoint implementations to investigations, so all entrypoints behave the same.
    """

    def __init__(self, entrypoint: SeerInvestigationEntrypoint[CachePayloadT]):
        self.entrypoint = entrypoint

    @classmethod
    def has_access(cls, *, organization: Organization, entrypoint_key: SeerEntrypointKey) -> bool:
        if not has_notebooks_access(organization):
            return False
        entrypoint_cls = investigation_entrypoint_registry.registrations.get(entrypoint_key)
        return entrypoint_cls is not None and entrypoint_cls.has_access(organization)

    def trigger_investigation(
        self,
        *,
        organization: Organization,
        user_id: int,
        resolved_source: BreachedMetricSource,
    ) -> tuple[Notebook, bool] | None:
        """
        Gets or creates the investigation for a breached metric and returns it with a created flag.
        Only a new investigation runs the success callback and gets a cache entry.
        """
        with SeerOperatorEventLifecycleMetric(
            interaction_type=SeerOperatorInteractionType.OPERATOR_TRIGGER_INVESTIGATION,
            entrypoint_key=self.entrypoint.key,
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {"organization_id": organization.id, "project_id": resolved_source.project_id}
            )
            try:
                with action_context_scope(
                    self.entrypoint.action_source, GroupActionActor.user(user_id)
                ):
                    investigation, created = create_agentic_breached_metric_investigation(
                        organization=organization,
                        creator=ActorId(ActorType.USER, user_id),
                        title=None,
                        resolved_source=resolved_source,
                        project_ids=[resolved_source.project_id],
                        filters={},
                        workflow_launch="background",
                    )
            except Exception as e:
                with SeerOperatorEventLifecycleMetric(
                    interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_INVESTIGATION,
                    entrypoint_key=self.entrypoint.key,
                ).capture(assume_success=False):
                    self.entrypoint.on_trigger_investigation_error(
                        error="An unexpected error occurred"
                    )
                lifecycle.record_failure(failure_reason=e)
                return None

            lifecycle.add_extras({"investigation_id": investigation.id, "created": created})
            if not created:
                return investigation, False

            record_notebook_started(investigation)

            # Cache before any Slack call so a failed callback can't cut the thread off from updates.
            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_CREATE_INVESTIGATION_CACHE_PAYLOAD,
                entrypoint_key=self.entrypoint.key,
            ).capture():
                cache_payload = self.entrypoint.create_investigation_cache_payload()

            SeerOperatorInvestigationCache.set(
                entrypoint_key=str(self.entrypoint.key),
                investigation_id=investigation.id,
                cache_payload=cache_payload,
            )

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_INVESTIGATION,
                entrypoint_key=self.entrypoint.key,
            ).capture() as ept_lifecycle:
                try:
                    self.entrypoint.on_trigger_investigation_success(investigation=investigation)
                except Exception as e:
                    ept_lifecycle.record_failure(failure_reason=e)

            process_investigation_updates.delay(investigation_id=investigation.id)
            return investigation, True


def _create_seer_activity(
    group: Group,
    event_type: SentryAppEventType,
    event_payload: dict[str, Any],
    activity_attribution: SeerActivityAttribution | None = None,
) -> None:
    activity_type = SEER_EVENT_TO_ACTIVITY_TYPE.get(event_type)
    if not activity_type:
        return

    if not options.get("issues.record-seer-actions-as-activities"):
        return

    run_id = event_payload.get("run_id")

    activity_data: dict[str, Any] = {}
    if run_id is not None:
        activity_data["run_id"] = run_id

    actor_user_id = (
        activity_attribution.get("actor_user_id") if activity_attribution is not None else None
    )
    if event_type == SentryAppEventType.SEER_ITERATION_STARTED and activity_attribution is not None:
        activity_data["referrer"] = activity_attribution["referrer"].value
    elif event_type == SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED:
        root_cause = event_payload.get("root_cause")
        if root_cause:
            activity_data["summary"] = root_cause.get("one_line_description")
    elif event_type == SentryAppEventType.SEER_SOLUTION_COMPLETED:
        solution = event_payload.get("solution")
        if solution:
            activity_data["summary"] = solution.get("one_line_summary")
    elif event_type in (
        SentryAppEventType.SEER_PR_CREATED,
        SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
    ):
        pull_requests = event_payload.get("pull_requests", [])
        if pull_requests:
            activity_data["pull_requests"] = pull_requests
    elif event_type == SentryAppEventType.SEER_ITERATION_COMPLETED:
        pull_requests = event_payload.get("pull_requests", [])
        if pull_requests:
            activity_data["pull_requests"] = pull_requests
        code_changes = event_payload.get("code_changes")
        if code_changes:
            activity_data["code_changes"] = code_changes
        iteration_index = event_payload.get("iteration_index")
        if iteration_index is not None:
            activity_data["iteration_index"] = iteration_index
    elif event_type == SentryAppEventType.SEER_STOPPED:
        activity_data.update(event_payload.get("stop") or {})

    activity = Activity.objects.create_group_activity(
        group,
        activity_type,
        user_id=actor_user_id,
        data=activity_data if activity_data else None,
        send_notification=False,
    )
    if event_type == SentryAppEventType.SEER_PR_READY_FOR_REVIEW:
        pr_urls = [
            pr_url
            for pr in get_path(event_payload, "pull_requests", default=[])
            if (pr_url := get_path(pr, "pull_request", "pr_url"))
        ]
        if pr_urls:
            owner_user_ids, owner_team_ids = IssueOwnersActivityAlertStrategy(
                group=group
            ).get_issue_owner_ids()
            safe_execute(
                create_inbox_items,
                event_type=ISSUE_PR_READY_FOR_REVIEW,
                subject=group,
                data=IssuePRReadyForReviewData(
                    activity_id=activity.id,
                    pr_urls=pr_urls,
                    seer_run_id=event_payload["run_id"],
                ),
                user_ids=owner_user_ids,
                team_ids=owner_team_ids,
                actor=InboxActor.user(actor_user_id)
                if actor_user_id is not None
                else INBOX_SYSTEM_ACTOR,
            )


def _get_pr_url(pull_request: Any) -> str | None:
    return get_path(pull_request, "pull_request", "pr_url")


def _get_announced_pr_urls(group: Group, run_id: object) -> set[str]:
    return {
        pr_url
        for data in Activity.objects.filter(
            group=group, type=ActivityType.SEER_PR_READY_FOR_REVIEW.value
        ).values_list("data", flat=True)
        if data and data.get("run_id") == run_id
        for pr in data.get("pull_requests") or []
        if (pr_url := _get_pr_url(pr))
    }


def _create_pr_ready_activity(
    group: Group,
    event_payload: dict[str, Any],
    activity_attribution: SeerActivityAttribution | None,
) -> None:
    """Records the reported pull requests that no earlier PR-ready activity for the run includes,
    and nothing if every reported pull request was already recorded."""
    run_id = event_payload.get("run_id")
    lock = locks.get(
        f"seer:pr_ready_activity:{group.id}:{run_id}", duration=30, name="seer_pr_ready_activity"
    )
    with lock.blocking_acquire(initial_delay=0.1, timeout=10):
        pull_requests = event_payload.get("pull_requests") or []
        announced = _get_announced_pr_urls(group, run_id)
        unannounced = [pr for pr in pull_requests if _get_pr_url(pr) not in announced]
        if pull_requests and not unannounced:
            return
        _create_seer_activity(
            group,
            SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
            {**event_payload, "pull_requests": unannounced},
            activity_attribution,
        )


def record_seer_activity(
    *,
    group: Group,
    event_type: SentryAppEventType,
    event_payload: dict[str, Any],
    activity_attribution: SeerActivityAttribution | None = None,
) -> None:
    normalized_attribution: SeerActivityAttribution | None = None
    if activity_attribution:
        try:
            referrer = AutofixReferrer(activity_attribution["referrer"])
        except ValueError:
            pass
        else:
            normalized_attribution = {"referrer": referrer}
            actor_user_id = activity_attribution.get("actor_user_id")
            if actor_user_id is not None:
                normalized_attribution["actor_user_id"] = actor_user_id

    action_source = ActionSource.SEER_EXPLORER
    action_actor = SYSTEM_ACTOR
    if normalized_attribution is not None:
        action_source = ITERATION_REFERRER_TO_ACTION_SOURCE.get(
            normalized_attribution["referrer"], ActionSource.SEER_EXPLORER
        )
        actor_user_id = normalized_attribution.get("actor_user_id")
        if actor_user_id is not None:
            action_actor = GroupActionActor.user(actor_user_id)

    try:
        with action_context_scope(action_source, action_actor):
            if event_type == SentryAppEventType.SEER_PR_READY_FOR_REVIEW:
                _create_pr_ready_activity(group, event_payload, normalized_attribution)
            else:
                _create_seer_activity(group, event_type, event_payload, normalized_attribution)
    except Exception:
        logger.exception(
            "seer.activity_creation_failed",
            extra={
                "group_id": group.id,
                "run_id": event_payload.get("run_id"),
                "event_type": str(event_type),
            },
        )


@instrumented_task(
    name="sentry.seer.entrypoints.operator.process_autofix_updates",
    namespace=seer_tasks,
    processing_deadline_duration=PROCESS_AUTOFIX_TIMEOUT_SECONDS,
    retry=None,
)
def process_autofix_updates(
    *,
    event_type: SentryAppEventType,
    event_payload: dict[str, Any],
    organization_id: int,
    activity_attribution: SeerActivityAttribution | None = None,
    activity_datetime: str | None = None,
    activity_already_recorded: bool = False,
) -> None:
    """
    Use the registry to iterate over all entrypoints and check if this payload's run_id or group_id
    has a cache. If so, call the entrypoint's handler with the payload it had previously cached.

    activity_datetime is accepted for compatibility with already queued tasks and intentionally
    ignored.
    """
    with SeerOperatorEventLifecycleMetric(
        interaction_type=SeerOperatorInteractionType.OPERATOR_PROCESS_AUTOFIX_UPDATE
    ).capture() as lifecycle:
        run_id = event_payload.get("run_id")
        group_id = event_payload.get("group_id")
        lifecycle.add_extras(
            {
                "group_id": str(group_id),
                "run_id": str(run_id),
                "organization_id": organization_id,
                "event_type": str(event_type),
            }
        )

        if not run_id or not group_id:
            lifecycle.record_failure(failure_reason="missing_identifiers")
            return

        if (
            event_type not in SEER_EVENT_TO_ACTIVITY_TYPE
            and event_type != SentryAppEventType.SEER_ERRORED
        ):
            lifecycle.record_halt(halt_reason="skipped")
            return

        try:
            group = Group.objects.get(id=group_id, project__organization_id=organization_id)
        except Group.DoesNotExist:
            lifecycle.record_failure(failure_reason="group_not_found")
            return

        organization = group.project.organization

        if not SeerAutofixOperator.has_access(organization=organization):
            lifecycle.record_halt(halt_reason="no_operator_access")
            return

        if not activity_already_recorded:
            record_seer_activity(
                group=group,
                event_type=event_type,
                event_payload=event_payload,
                activity_attribution=activity_attribution,
            )

        for entrypoint_key, entrypoint_cls in autofix_entrypoint_registry.registrations.items():
            logging_ctx = {
                "organization_id": organization.id,
                "group_id": group_id,
                "run_id": run_id,
                "entrypoint_key": str(entrypoint_key),
            }

            if not entrypoint_cls.has_access(organization=organization):
                logger.warning("seer.operator.no_access_entrypoint_key", extra=logging_ctx)
                continue

            cache_result: SeerOperatorCacheResult[object] | None = SeerOperatorAutofixCache.get(
                entrypoint_key=entrypoint_key, group_id=group_id, run_id=run_id
            )
            if not cache_result:
                logger.warning("seer.operator.no_cache", extra=logging_ctx)
                continue

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_AUTOFIX_UPDATE,
                entrypoint_key=entrypoint_key,
            ).capture() as ept_lifecycle:
                # We need to wrap here so that no one entrypoint failure can fail the whole task
                try:
                    entrypoint_cls.on_autofix_update(
                        event_type=event_type,
                        event_payload=event_payload,
                        cache_payload=cache_result["payload"],
                    )
                except Exception as e:
                    ept_lifecycle.record_failure(failure_reason=e)


@instrumented_task(
    name="sentry.seer.entrypoints.operator.process_investigation_updates",
    namespace=seer_tasks,
    processing_deadline_duration=PROCESS_INVESTIGATION_TIMEOUT_SECONDS,
    retry=Retry(times=4, delay=5, on=(UnableToAcquireLock,)),
)
def process_investigation_updates(*, investigation_id: int) -> None:
    """
    Sends investigation updates to each entrypoint with a cache for the notebook.
    Metric open period runs go to each entrypoint, also without a cache.
    """
    with SeerOperatorEventLifecycleMetric(
        interaction_type=SeerOperatorInteractionType.OPERATOR_PROCESS_INVESTIGATION_UPDATE
    ).capture() as lifecycle:
        investigation = Notebook.objects.filter(
            Q(orchestration_run__isnull=False) | Q(source_key__startswith="v2:metric_open_period:"),
            pk=investigation_id,
        ).get_or_none()
        if investigation is None:
            lifecycle.add_extra("investigation_id", investigation_id)
            lifecycle.record_failure(failure_reason="run_not_found")
            return

        try:
            organization = Organization.objects.get_from_cache(id=investigation.organization_id)
        except Organization.DoesNotExist:
            lifecycle.add_extra("investigation_id", investigation_id)
            lifecycle.record_failure(failure_reason="organization_not_found")
            return

        lifecycle.add_extras(
            {"investigation_id": investigation_id, "organization_id": organization.id}
        )

        if not has_notebooks_access(organization):
            lifecycle.record_halt(halt_reason="no_operator_access")
            return

        for (
            entrypoint_key,
            entrypoint_cls,
        ) in investigation_entrypoint_registry.registrations.items():
            if not entrypoint_cls.has_access(organization):
                continue

            # TODO: Use a provider-agnostic payload type once there are more investigation entrypoints.
            from sentry.seer.entrypoints.slack.investigation import SlackInvestigationCachePayload

            cache_payload = SeerOperatorInvestigationCache[SlackInvestigationCachePayload].get(
                entrypoint_key=str(entrypoint_key),
                investigation_id=investigation_id,
            )
            if cache_payload is None:
                # Metric investigations started outside Slack have no entrypoint cache, but their
                # conclusions still need to reach the Slack alert threads found via NotificationThread.
                if investigation.source_type != NotebookSourceType.METRIC_OPEN_PERIOD:
                    continue
            elif cache_payload["organization_id"] != organization.id:
                lifecycle.record_failure(failure_reason="org_mismatch")
                return

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_INVESTIGATION_UPDATE,
                entrypoint_key=str(entrypoint_key),
            ).capture() as ept_lifecycle:
                try:
                    entrypoint_cls.on_investigation_update(
                        cache_payload=cache_payload, investigation=investigation
                    )
                except UnableToAcquireLock as e:
                    ept_lifecycle.record_halt(halt_reason=e)
                    lifecycle.record_halt(halt_reason=e)
                    raise
                except Exception as e:
                    ept_lifecycle.record_failure(failure_reason=e)


def get_autofix_explorer_status(
    stopping_point: AutofixStoppingPoint, autofix_state: SeerRunState
) -> bool | None:
    from sentry.seer.autofix.steps import AutofixStep

    expected_step = AutofixStep.from_autofix_stopping_point(stopping_point)

    is_last = True
    for block in reversed(autofix_state.blocks):
        metadata = block.message.metadata
        if metadata is None:
            continue

        step_str = metadata.get("step")
        if step_str is None:
            continue

        try:
            step = AutofixStep(step_str)
        except ValueError:
            continue

        if step == expected_step:
            # OPEN_PR step gets special treatment as it's not part of the normal blocks.
            # We look for the code_changes step then the presence of repo_pr_states.
            #
            # This only works with a single code_changes step but that is the current
            # expected behaviour.
            if stopping_point == AutofixStoppingPoint.OPEN_PR:
                # If there are no repo_pr_states, it means it's not started
                if not autofix_state.repo_pr_states:
                    return None
                # If there are repo_pr_states, make sure they're not still creating
                return all(
                    pr_state.pr_creation_status != "creating"
                    for pr_state in autofix_state.repo_pr_states.values()
                )

            # If the expected step is not the last step
            # then we can assume it is already completed
            # so return True to indicate that
            if not is_last:
                return True

            # If the expected step is the last step, then
            # we check the run state to see if it's processing
            #
            # Everything except the processing status
            # is considered as some form of completed
            return autofix_state.status != "processing"

        is_last = False

    # no block matching the stopping point found, so return None
    # to indicate the step has not run before
    return None


@instrumented_task(
    name="sentry.seer.entrypoints.operator.refresh_agent_run",
    namespace=seer_tasks,
    processing_deadline_duration=AGENT_REFRESH_TIMEOUT_SECONDS,
    retry=Retry(times=10, delay=10, on=(IntegrationError, UnableToAcquireLock)),
)
def refresh_agent_run(*, organization_id: int, run_id: int) -> None:
    """Make every entrypoint for a Seer Agent run match the run's latest state."""
    try:
        organization = Organization.objects.get_from_cache(id=organization_id)
    except Organization.DoesNotExist:
        return

    # One refresh per run at a time; a busy lock raises, so the task retries later.
    lock = locks.get(
        f"seer:operator:agent-refresh:{run_id}",
        duration=AGENT_REFRESH_TIMEOUT_SECONDS,
        name="seer_operator_agent_refresh",
    )
    with lock.acquire():
        _refresh_agent_run(organization, run_id)


def _refresh_agent_run(organization: Organization, run_id: int) -> None:
    """Notify each entrypoint that has a cached payload for the run."""
    with SeerOperatorEventLifecycleMetric(
        interaction_type=SeerOperatorInteractionType.OPERATOR_PROCESS_AGENT_COMPLETION,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {
                "run_id": str(run_id),
                "organization_id": organization.id,
            }
        )

        if not SeerAgentOperator.has_access(organization=organization):
            lifecycle.record_halt(halt_reason="no_operator_access")
            return

        try:
            state = fetch_run_status(run_id, organization)
        except Exception as e:
            lifecycle.record_failure(failure_reason=e)
            return

        for (
            entrypoint_key,
            entrypoint_cls,
        ) in agent_entrypoint_registry.registrations.items():
            if not entrypoint_cls.has_access(organization=organization):
                continue

            from sentry.seer.entrypoints.slack.entrypoint import SlackAgentCachePayload

            cache_payload = SeerOperatorAgentCache[SlackAgentCachePayload].get(
                entrypoint_key=str(entrypoint_key),
                run_id=run_id,
            )
            if not cache_payload:
                continue

            if cache_payload.get("organization_id") != organization.id:
                # run_id is globally unique in Seer, so only one entrypoint will
                # have a cache entry per run. An org mismatch here is anomalous;
                # return rather than continue to abort the entire method.
                lifecycle.record_failure(failure_reason="org_mismatch")
                return

            with SeerOperatorEventLifecycleMetric(
                interaction_type=SeerOperatorInteractionType.ENTRYPOINT_ON_AGENT_UPDATE,
                entrypoint_key=str(entrypoint_key),
            ).capture() as ept_lifecycle:
                try:
                    entrypoint_cls.on_agent_update(
                        cache_payload=cache_payload,
                        run_id=run_id,
                        state=state,
                    )
                except IntegrationError:
                    # The refresh task retries integration errors.
                    raise
                except Exception as e:
                    ept_lifecycle.record_failure(failure_reason=e)


class SeerOperatorCompletionHook(AgentOnCompletionHook):
    """Completion hook that queues a refresh of every entrypoint for a Seer Agent run.

    Seer calls it when an invocation yields or fails, and when a PR push the agent queued finishes.
    It only queues the work, so Seer gets a quick success; the task does the refresh and retries.
    """

    @classmethod
    def execute(cls, organization: Organization, run_id: int) -> None:
        # If queueing fails this raises, and Seer retries the hook.
        refresh_agent_run.apply_async(kwargs={"organization_id": organization.id, "run_id": run_id})
