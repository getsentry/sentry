from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Literal, Protocol, get_args

from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_UNSPECIFIED,
    SeerBillingFeature,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsRequest,
    CheckSeerCreditsResponse,
)

from sentry import features, seer_credit
from sentry.models.organization import Organization
from sentry.seer.agent.client_models import RepoPRState, SeerRunState
from sentry.seer.agent.model_selection import ModelSelection, get_seer_models

# Seer's failure_reason and pr_creation_error_code when the org ran out of credits.
OUT_OF_CREDITS = "out_of_credits"


SeerCreditDenialReason = Literal["not_enough_credits", "daily_cap_exceeded"]

# Unspecified and unknown reasons map to None, so a reason added to the proto
# before this mapping doesn't leak an enum name into the API.
_DENIAL_REASONS: dict[CheckSeerCreditsResponse.DenialReason.ValueType, SeerCreditDenialReason] = {
    CheckSeerCreditsResponse.DENIAL_REASON_NOT_ENOUGH_CREDITS: "not_enough_credits",
    CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED: "daily_cap_exceeded",
}

# Seer sends the reason as a plain str; one this code doesn't know maps to None.
_RUN_DENIAL_REASONS: dict[str, SeerCreditDenialReason] = {
    reason: reason for reason in get_args(SeerCreditDenialReason)
}


class SeerOperation(StrEnum):
    AGENT_CHAT_MESSAGE = "agent_chat_message"
    AUTOFIX_ROOT_CAUSE = "autofix_root_cause"
    AUTOFIX_SOLUTION = "autofix_solution"
    AUTOFIX_CODE_CHANGES = "autofix_code_changes"
    AUTOFIX_OPEN_PR = "autofix_open_pr"
    AUTOFIX_PR_ITERATION = "autofix_pr_iteration"
    AUTOFIX_SINGLE_RUN = "autofix_single_run"
    AUTOFIX_SINGLE_RUN_REPLY = "autofix_single_run_reply"


def billing_feature_label(feature: int) -> str:
    """
    The label LLM proxy usage and billing use for a SeerBillingFeature value: the enum name,
    lowercased, without its prefix. Missing attribution is "unattributed", like the LLM proxy.
    """
    if feature == SEER_BILLING_FEATURE_UNSPECIFIED:
        return "unattributed"
    return (
        SeerBillingFeature.Name(SeerBillingFeature.ValueType(feature))
        .removeprefix("SEER_BILLING_FEATURE_")
        .lower()
    )


# The current p90 on sonnet-4-6 (Seer's default model when this was set).
FALLBACK_CHAT_MESSAGE_ESTIMATE = 40


def _estimate_chat_message(model_selection: ModelSelection | None = None) -> int:
    """A chat message's estimate: its model's from seer.chat.models, else the fallback."""
    # We don't know the chat's model, so it runs on Seer's default model.
    if model_selection is None:
        return FALLBACK_CHAT_MESSAGE_ESTIMATE
    model = get_seer_models().get(model_selection["model"])
    # The model has no credit estimate set.
    if model is None or model.credit_estimate is None:
        return FALLBACK_CHAT_MESSAGE_ESTIMATE
    return model.credit_estimate


class _OperationEstimate(Protocol):
    def __call__(self, model_selection: ModelSelection | None = None) -> int: ...


# Credits an operation is expected to use, about the p90 of what one costs. A credit is one cent.
# The operation and its inputs set the estimate.
# Callers pass the feature, since an operation can run under more than one feature.
SEER_OPERATION_ESTIMATES: dict[SeerOperation, _OperationEstimate] = {
    SeerOperation.AGENT_CHAT_MESSAGE: _estimate_chat_message,
    SeerOperation.AUTOFIX_ROOT_CAUSE: lambda model_selection=None: 75,
    SeerOperation.AUTOFIX_SOLUTION: lambda model_selection=None: 45,
    SeerOperation.AUTOFIX_CODE_CHANGES: lambda model_selection=None: 75,
    SeerOperation.AUTOFIX_OPEN_PR: lambda model_selection=None: 15,
    SeerOperation.AUTOFIX_PR_ITERATION: lambda model_selection=None: 90,
    # TODO(CW-3067): Single-run estimates are guesses until we have real cost data. A run sums
    # root cause, code changes and open PR; a reply is one more turn, like a PR iteration.
    SeerOperation.AUTOFIX_SINGLE_RUN: lambda model_selection=None: 165,
    SeerOperation.AUTOFIX_SINGLE_RUN_REPLY: lambda model_selection=None: 90,
}


def _check_seer_credits(
    organization: Organization,
    feature: int,
    operation: SeerOperation,
    model_selection: ModelSelection | None,
) -> CheckSeerCreditsResponse:
    return seer_credit.backend.check_seer_credits(
        CheckSeerCreditsRequest(
            organization_id=organization.id,
            feature_id=billing_feature_label(feature),
            predicted_credit_usage=SEER_OPERATION_ESTIMATES[operation](model_selection),
            take_lease=False,
        )
    )


def check_seer_operation(
    organization: Organization,
    feature: int,
    operation: SeerOperation,
    *,
    model_selection: ModelSelection | None = None,
) -> CheckSeerCreditsResponse:
    """Checks whether the organization is token-billed and has enough Seer credits to run the operation."""
    if not features.has("organizations:token-billed-seer-enabled", organization):
        return CheckSeerCreditsResponse(has_enough_credits=True)
    return _check_seer_credits(organization, feature, operation, model_selection)


def get_denial_reason(response: CheckSeerCreditsResponse) -> SeerCreditDenialReason | None:
    return _DENIAL_REASONS.get(response.denial_reason)


def _first_known_denial_reason(reasons: Iterable[str | None]) -> SeerCreditDenialReason | None:
    known = (_RUN_DENIAL_REASONS.get(reason or "") for reason in reasons)
    return next((reason for reason in known if reason), None)


def get_run_denial_reason(state: SeerRunState) -> SeerCreditDenialReason | None:
    """Why billing refused credit for the run or, failing that, for one of its PR pushes."""
    reasons = [state.credit_denial_reason]
    reasons += [pr.credit_denial_reason for pr in state.repo_pr_states.values()]
    return _first_known_denial_reason(reasons)


def get_pr_denial_reason(prs: Iterable[RepoPRState]) -> SeerCreditDenialReason | None:
    """Why billing refused credit for the first of these PR pushes that says."""
    return _first_known_denial_reason(pr.credit_denial_reason for pr in prs)
