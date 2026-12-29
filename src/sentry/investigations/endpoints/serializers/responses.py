from typing import NotRequired, TypedDict


class InvestigationCandidateResponse(TypedDict):
    workflowInvestigationId: NotRequired[str]
    status: str


class InvestigationCandidatesResponse(TypedDict):
    items: list[InvestigationCandidateResponse]
