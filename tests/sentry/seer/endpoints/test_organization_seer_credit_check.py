from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.urls import reverse
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsRequest,
    CheckSeerCreditsResponse,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_relinquish_wallet_lease_pb2 import (
    RelinquishWalletLeaseRequest,
)

from sentry.seer.credits import SEER_OPERATION_ESTIMATES, SeerOperation
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature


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

        assert response.data == {"hasEnoughCredits": True, "denialReason": None, "leaseId": None}
        mock_check_seer_credits.assert_called_once_with(
            CheckSeerCreditsRequest(
                organization_id=self.organization.id,
                feature_id="autofix_web",
                predicted_credit_usage=SEER_OPERATION_ESTIMATES[SeerOperation.AUTOFIX_ROOT_CAUSE](),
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

        assert response.data == {"hasEnoughCredits": False, "denialReason": None, "leaseId": None}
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

        assert response.data == {
            "hasEnoughCredits": False,
            "denialReason": "not_enough_credits",
            "leaseId": None,
        }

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

        assert response.data == {
            "hasEnoughCredits": False,
            "denialReason": "daily_cap_exceeded",
            "leaseId": None,
        }

    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_get_returns_has_enough_credits_when_not_token_billed(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(self.organization.slug, operation="autofix_solution")

        assert response.data == {"hasEnoughCredits": True, "denialReason": None, "leaseId": None}
        mock_check_seer_credits.assert_not_called()

    def test_get_returns_400_when_operation_missing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400)

    def test_get_returns_400_when_operation_invalid(self) -> None:
        self.get_error_response(self.organization.slug, operation="nightshift", status_code=400)

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True, lease_id="lease-1"),
    )
    def test_get_takes_a_lease_when_asked(self, mock_check_seer_credits: MagicMock) -> None:
        response = self.get_success_response(
            self.organization.slug, operation="autofix_root_cause", take_lease="true"
        )

        assert response.data == {
            "hasEnoughCredits": True,
            "denialReason": None,
            "leaseId": "lease-1",
        }
        assert mock_check_seer_credits.call_args.args[0].take_lease is True

    @patch("sentry.seer_credit.backend.check_seer_credits")
    def test_get_takes_no_lease_without_token_billed_seer(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        response = self.get_success_response(
            self.organization.slug, operation="autofix_root_cause", take_lease="true"
        )

        assert response.data["leaseId"] is None
        mock_check_seer_credits.assert_not_called()


class OrganizationSeerReportLLMUsageTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-report-llm-usage"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def _payload(self, total_cost_usd: float = 0.01) -> dict[str, object]:
        return {
            "timestamp": "2026-03-11T12:00:00+00:00",
            "org_id": self.organization.id,
            "project_id": self.project.id,
            "feature": "autofix",
            "model": "claude-sonnet",
            "prompt_tokens": 100,
            "completion_tokens": 50,
            "total_cost_usd": total_cost_usd,
        }

    @patch("sentry.seer_credit.backend.relinquish_wallet_lease")
    def test_post_accepts_llm_proxy_cost_payload(self, mock_relinquish: MagicMock) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            data={"lease_id": None, "payload": self._payload()},
            format="json",
        )

        assert response.status_code == 204
        mock_relinquish.assert_called_once_with(
            RelinquishWalletLeaseRequest(
                organization_id=self.organization.id,
                millicredits_consumed=1000,
                feature_id="autofix",
            )
        )

    @patch("sentry.seer_credit.backend.relinquish_wallet_lease")
    def test_post_relinquishes_the_lease(self, mock_relinquish: MagicMock) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            data={"lease_id": "lease-1", "payload": self._payload(0.0385)},
            format="json",
        )

        assert response.status_code == 204
        mock_relinquish.assert_called_once_with(
            RelinquishWalletLeaseRequest(
                organization_id=self.organization.id,
                lease_id="lease-1",
                millicredits_consumed=3850,
                feature_id="autofix",
            )
        )

    @patch("sentry.seer_credit.backend.relinquish_wallet_lease")
    def test_post_reports_a_negative_cost_as_no_usage(self, mock_relinquish: MagicMock) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            data={"lease_id": "lease-1", "payload": self._payload(-0.01)},
            format="json",
        )

        assert response.status_code == 204
        assert mock_relinquish.call_args.args[0].millicredits_consumed == 0

    def test_post_rejects_payload_with_unknown_fields(self) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            data={
                "lease_id": None,
                "payload": {
                    "timestamp": "2026-03-11T12:00:00+00:00",
                    "org_id": self.organization.id,
                    "project_id": self.project.id,
                    "feature": "autofix",
                    "model": "claude-sonnet",
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_cost_usd": 0.01,
                    "unknown_field": "not part of the Kafka schema",
                },
            },
            format="json",
        )

        assert response.status_code == 400
        assert response.data == {"detail": "Invalid LLM proxy cost payload."}

    def test_post_rejects_payload_for_another_organization(self) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            data={
                "lease_id": None,
                "payload": {
                    "timestamp": "2026-03-11T12:00:00+00:00",
                    "org_id": self.organization.id + 1,
                    "project_id": self.project.id,
                    "feature": "autofix",
                    "model": "claude-sonnet",
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_cost_usd": 0.01,
                },
            },
            format="json",
        )

        assert response.status_code == 400
        assert response.data == {"detail": "Payload organization does not match URL."}
