from __future__ import annotations

import logging
from typing import Any, Final, Literal, NotRequired, TypedDict

from pydantic import BaseModel, validator

logger = logging.getLogger(__name__)

ANOMALY_INVESTIGATION_WORKFLOW: Final = "anomaly_verification_then_full"
AUTOMATION_PROMPT_WORKFLOW: Final = "automation_prompt"
PARTICIPANTS_NODE = "participants"
REPORT_READY_NODE = "notebook/metadata"
NEXT_STEPS_NODE = "notebook/next_steps"
JUDGE_NODE = "judge"
BROAD_SCAN_NODE = "broad_scan"
# Anomaly verification's last step. Its output is the result after the skeptic's attack.
SKEPTIC_NODE = "verdict_skeptic"
QUERY_SUMMARY_NODE = "query_summary"


class SkepticFinalDimensions(BaseModel):
    """
    The dimensions of Seer's anomaly verification that the alert rule reads, with every value
    Seer can give them. None: Seer didn't send the dimension, or sent a value that isn't listed.
    """

    anomaly_sources: Literal["many", "few", "single", "unknown"] | None = None
    anomaly_magnitude: (
        Literal["clearly_outside", "marginally_outside", "within", "too_few_events", "unknown"]
        | None
    ) = None
    failure_history: Literal["new", "existing", "unknown"] | None = None
    failure_rate_per_request: (
        Literal["rose", "flat_or_lower", "not_applicable", "not_checked", "unknown"] | None
    ) = None
    outcome_of_failing_work: (
        Literal["not_done", "done_slower", "done_by_retry_or_fallback", "unknown"] | None
    ) = None
    estimated_product_importance: (
        Literal["critical", "customer_facing", "background", "unknown"] | None
    ) = None
    recovery_status: Literal["still_outside", "back_within", "unknown"] | None = None

    @classmethod
    def parse_each(cls, raw: Any) -> SkepticFinalDimensions:
        """Read each dimension on its own, so one that doesn't parse doesn't lose the others."""
        values: dict[str, Any] = {}
        for name in cls.__fields__:
            dimension = raw.get(name) if isinstance(raw, dict) else None
            value = dimension.get("value") if isinstance(dimension, dict) else None
            try:
                if value is None:
                    raise ValueError("missing")
                cls.parse_obj({name: value})
            except ValueError:
                logger.error(
                    "investigations.skeptic_dimension.invalid",
                    extra={"dimension": name, "value": value},
                )
            else:
                values[name] = value
        return cls(**values)


class SkepticResult(BaseModel):
    final_signal_verdict: Literal["real", "unsure", "noise"]
    final_dimensions: SkepticFinalDimensions

    @validator("final_dimensions", pre=True)
    def parse_each_dimension(cls, raw: Any) -> SkepticFinalDimensions:
        return SkepticFinalDimensions.parse_each(raw)


class InvestigationParticipant(TypedDict):
    """Someone Seer found to involve in an investigation."""

    name: str
    email: NotRequired[str]


class ParticipantsArtifact(TypedDict):
    participants: list[InvestigationParticipant]


def parse_investigation_participant(value: Any) -> InvestigationParticipant | None:
    if not isinstance(value, dict):
        return None
    name, email = value.get("name"), value.get("email")
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip()
    if isinstance(email, str) and email:
        return InvestigationParticipant(name=name, email=email)
    return InvestigationParticipant(name=name)


def parse_participants_artifact(value: Any) -> ParticipantsArtifact | None:
    """A `ParticipantsArtifact` output, keeping only the participants that parse."""
    participants = value.get("participants") if isinstance(value, dict) else None
    if not isinstance(participants, list):
        return None
    return ParticipantsArtifact(
        participants=[
            participant
            for item in participants
            if (participant := parse_investigation_participant(item)) is not None
        ]
    )
