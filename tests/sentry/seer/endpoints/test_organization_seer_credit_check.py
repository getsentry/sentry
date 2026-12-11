from __future__ import annotations

from unittest.mock import MagicMock, patch

from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsRequest,
    CheckSeerCreditsResponse,
)

from sentry.seer.agent.model_selection import set_last_chat_model_selection
from sentry.seer.credits import (
    FALLBACK_CHAT_MESSAGE_ESTIMATE,
    SEER_OPERATION_ESTIMATES,
    SeerOperation,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS,
    PICK_MODEL_FEATURES,
)


class OrganizationSeerCreditCheckTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-credit-check"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_get_returns_has_enough_credits_when_billing_has_credits(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="autofix_root_cause")

        assert response.data == {"hasEnoughCredits": True, "denialReason": None}
        mock_check_seer_credits.assert_called_once_with(
            CheckSeerCreditsRequest(
                organization_id=self.organization.id,
                feature_id="autofix_web",
                predicted_credit_usage=SEER_OPERATION_ESTIMATES[SeerOperation.AUTOFIX_ROOT_CAUSE](
                    None
                ),
                take_lease=False,
            )
        )

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_get_returns_not_enough_credits_when_billing_has_no_credits(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="agent_chat_message")

        assert response.data == {"hasEnoughCredits": False, "denialReason": None}
        assert mock_check_seer_credits.call_args.args[0].feature_id == "seer_agent"

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(
            has_enough_credits=False,
            denial_reason=CheckSeerCreditsResponse.DENIAL_REASON_NOT_ENOUGH_CREDITS,
        ),
    )
    def test_get_returns_not_enough_credits_denial_reason(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="agent_chat_message")

        assert response.data == {"hasEnoughCredits": False, "denialReason": "not_enough_credits"}

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(
            has_enough_credits=False,
            denial_reason=CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED,
        ),
    )
    def test_get_returns_daily_cap_exceeded_denial_reason(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="agent_chat_message")

        assert response.data == {"hasEnoughCredits": False, "denialReason": "daily_cap_exceeded"}

    @with_feature(PICK_MODEL_FEATURES)
    @override_options(CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS)
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_get_with_model_uses_its_estimate(self, mock_check_seer_credits: MagicMock) -> None:
        self.get_success_response(
            self.organization.slug,
            operation="agent_chat_message",
            model="opus-5.5",
            reasoning_effort="high",
        )

        assert mock_check_seer_credits.call_args.args[0].predicted_credit_usage == 55

    @with_feature(PICK_MODEL_FEATURES)
    @override_options(CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS)
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_get_without_model_uses_starting_model_estimate(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        self.get_success_response(self.organization.slug, operation="agent_chat_message")

        assert mock_check_seer_credits.call_args.args[0].predicted_credit_usage == 3

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS)
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_get_with_model_uses_fallback_estimate_when_org_cannot_pick(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        self.get_success_response(
            self.organization.slug,
            operation="agent_chat_message",
            model="gpt-6",
            reasoning_effort="low",
        )

        assert (
            mock_check_seer_credits.call_args.args[0].predicted_credit_usage
            == FALLBACK_CHAT_MESSAGE_ESTIMATE
        )

    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_get_returns_has_enough_credits_when_not_token_billed(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="autofix_solution")

        assert response.data == {"hasEnoughCredits": True, "denialReason": None}
        mock_check_seer_credits.assert_not_called()

    def test_get_returns_400_when_operation_missing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400)

    def test_get_returns_400_when_operation_invalid(self) -> None:
        self.get_error_response(self.organization.slug, operation="nightshift", status_code=400)

    @with_feature(PICK_MODEL_FEATURES)
    @override_options(CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS)
    def test_get_returns_400_when_model_not_offered(self) -> None:
        self.get_error_response(
            self.organization.slug,
            operation="agent_chat_message",
            model="gpt-6",
            reasoning_effort="low",
            status_code=400,
        )
