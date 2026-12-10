from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.models.run import SeerAgentRun, SeerRun

if TYPE_CHECKING:
    from sentry.seer.agent.client_models import SeerRunState

SINGLE_RUN_ROOT_CAUSE_KEY = "single_run_root_cause"
SINGLE_RUN_STOP_KEY = "stop"
# Set in a single run's extras when it hands the fix to the project's coding agent.
CODING_AGENT_HANDOFF_KEY = "coding_agent_handoff"
SINGLE_RUN_ENABLE_CODING_KEY = "enable_coding"


def hands_off_to_coding_agent(agent_run: SeerAgentRun) -> bool:
    return bool((agent_run.extras or {}).get(CODING_AGENT_HANDOFF_KEY))


def single_run_had_coding(agent_run: SeerAgentRun | None) -> bool:
    # Runs started before the key was recorded count as coding.
    if agent_run is None:
        return True
    return bool((agent_run.extras or {}).get(SINGLE_RUN_ENABLE_CODING_KEY, True))


def single_run_relevant_repos(state: SeerRunState) -> list[str]:
    """The repos the fix belongs in, as "owner/name", most relevant first."""
    artifact = state.get_artifacts().get(SINGLE_RUN_ROOT_CAUSE_KEY)
    return list((artifact.data or {}).get("relevant_repos") or []) if artifact else []


def is_single_run(state: SeerRunState) -> bool:
    return (state.metadata or {}).get("feature_id") == SINGLE_RUN_FEATURE_ID


def is_single_run_record(run: SeerRun) -> bool:
    return SeerAgentRun.objects.filter(run=run, source=SINGLE_RUN_FEATURE_ID).exists()


def single_run_stopping_point(organization_id: int, run_id: int) -> str | None:
    agent_run = SeerAgentRun.objects.get_or_none(
        run__organization_id=organization_id,
        run__seer_run_state_id=run_id,
        source=SINGLE_RUN_FEATURE_ID,
    )
    return None if agent_run is None else agent_run.extras.get("stopping_point")


def single_run_root_cause_payload(state: SeerRunState) -> dict[str, Any] | None:
    artifact = state.get_artifacts().get(SINGLE_RUN_ROOT_CAUSE_KEY)
    if artifact is None or not artifact.data:
        return None
    # Matches the API's headline and cause, plus the step-by-step keys integrators rely on.
    # The slimmer payload ships later, with notice (AIML-3817).
    return {
        "headline": artifact.data.get("headline"),
        "cause": artifact.data.get("cause"),
        "one_line_description": artifact.data.get("headline"),
        "five_whys": [],
        "reproduction_steps": [],
    }


def rename_single_run_root_cause(artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {**artifact, "key": "root_cause"}
        if artifact["key"] == SINGLE_RUN_ROOT_CAUSE_KEY
        else artifact
        for artifact in artifacts
    ]


class SingleRunStop(TypedDict):
    reason: str
    suggestion: str


def single_run_stop_payload(state: SeerRunState) -> SingleRunStop | None:
    artifact = state.get_artifacts().get(SINGLE_RUN_STOP_KEY)
    data = artifact.data if artifact else None
    if not data or not data.get("reason") or not data.get("suggestion"):
        return None
    return {"reason": data["reason"], "suggestion": data["suggestion"]}
