from __future__ import annotations

from typing import Any, Final, Literal, NotRequired, TypedDict

from pydantic import BaseModel

ANOMALY_INVESTIGATION_WORKFLOW: Final = "anomaly_verification_then_full"
PARTICIPANTS_NODE = "participants"
REPORT_READY_NODE = "notebook/metadata"
NEXT_STEPS_NODE = "notebook/next_steps"
JUDGE_NODE = "judge"
BROAD_SCAN_NODE = "broad_scan"
# Anomaly verification's last step. Its output is the result after the skeptic's attack.
SKEPTIC_NODE = "verdict_skeptic"


class SkepticDimension(BaseModel):
    # A string, not an enum, so a value Seer adds later doesn't fail the parse.
    value: str


class SkepticFinalDimensions(BaseModel):
    """The dimensions of Seer's anomaly verification that decide whether to alert."""

    anomaly_sources: SkepticDimension
    outcome_of_failing_work: SkepticDimension
    estimated_product_importance: SkepticDimension


class SkepticResult(BaseModel):
    """What Seer's skeptic step saves: is the signal real, and the dimensions it was judged on."""

    final_signal_verdict: Literal["real", "unsure", "noise"]
    final_dimensions: SkepticFinalDimensions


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
