from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from enum import StrEnum
from typing import Literal, get_args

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


# Billing charges 1.03x the LLM provider's cost (getsentry/getsentry#23966).
LLM_COST_MARKUP = 1.03


def _estimate(p90_cost_credits: int) -> int:
    """A p90 provider cost in credits, as billing charges it, rounded up to the nearest 5."""
    return math.ceil(p90_cost_credits * LLM_COST_MARKUP / 5) * 5


# Credits an operation is expected to use. A credit is one cent. Each estimate starts from the
# p90 provider cost of one operation from Oct 28 to Nov 11 (#131005). The operation sets the
# estimate. Callers pass the feature, since an operation can run under more than one feature.
SEER_OPERATION_ESTIMATES: dict[SeerOperation, Callable[[], int]] = {
    SeerOperation.AGENT_CHAT_MESSAGE: lambda: _estimate(36),
    SeerOperation.AUTOFIX_ROOT_CAUSE: lambda: _estimate(74),
    SeerOperation.AUTOFIX_SOLUTION: lambda: _estimate(42),
    SeerOperation.AUTOFIX_CODE_CHANGES: lambda: _estimate(73),
    SeerOperation.AUTOFIX_OPEN_PR: lambda: _estimate(11),
    SeerOperation.AUTOFIX_PR_ITERATION: lambda: _estimate(89),
    # TODO(CW-3067): Single-run estimates are guesses until we have real cost data. A run sums
    # root cause, code changes and open PR; a reply is one more turn, like a PR iteration.
    SeerOperation.AUTOFIX_SINGLE_RUN: lambda: _estimate(74) + _estimate(73) + _estimate(11),
    SeerOperation.AUTOFIX_SINGLE_RUN_REPLY: lambda: _estimate(89),
}


def _check_seer_credits(
    organization: Organization, feature: int, operation: SeerOperation
) -> CheckSeerCreditsResponse:
    return seer_credit.backend.check_seer_credits(
        CheckSeerCreditsRequest(
            organization_id=organization.id,
            feature_id=billing_feature_label(feature),
            predicted_credit_usage=SEER_OPERATION_ESTIMATES[operation](),
            take_lease=False,
        )
    )


def check_seer_operation(
    organization: Organization, feature: int, operation: SeerOperation
) -> CheckSeerCreditsResponse:
    """Checks whether the organization is token-billed and has enough Seer credits to run the operation."""
    if not features.has("organizations:token-billed-seer-enabled", organization):
        return CheckSeerCreditsResponse(has_enough_credits=True)
    return _check_seer_credits(organization, feature, operation)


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
