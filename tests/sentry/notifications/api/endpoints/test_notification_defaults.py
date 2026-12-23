from __future__ import annotations

from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class NotificationDefaultTest(APITestCase):
    endpoint = "sentry-api-0-notification-defaults"

    def test_basic(self) -> None:
        response = self.get_success_response()
        assert response.data == {
            "providerDefaults": ["email", "slack"],
            "providerDefaultsByType": {"inbox": ["email", "slack", "push"]},
            "typeDefaults": {
                "alerts": "always",
                "approval": "always",
                "deploy": "committed_only",
                "quota": "always",
                "quotaThresholds": "always",
                "quotaAttachments": "always",
                "quotaErrors": "always",
                "quotaReplays": "always",
                "quotaSpendAllocations": "always",
                "quotaTransactions": "always",
                "quotaWarnings": "always",
                "quotaMonitorSeats": "always",
                "quotaSpans": "always",
                "quotaProfileDuration": "always",
                "quotaProfileDurationUI": "always",
                "quotaSeerBudget": "always",
                "quotaLogBytes": "always",
                "quotaTraceMetricBytes": "always",
                "reports": "always",
                "spikeProtection": "always",
                "workflow": "subscribe_only",
                "brokenMonitors": "always",
                "quotaSeerUsers": "always",
                "quotaSizeAnalyses": "always",
                "inbox": "always",
                "inboxAssignments": "always",
                "inboxTeamAssignments": "never",
                "inboxMentions": "always",
                "inboxPullRequestsReady": "always",
                "inboxInvestigations": "always",
            },
        }
