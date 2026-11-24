import pytest

from sentry.agent_signup.service import (
    ClaimCodeRejected,
    exchange_claim_grant,
    resolve_claim_device,
    start_code_claim,
)
from sentry.models.agentregistration import AgentRegistration, generate_claim_token, hash_secret
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class ClaimAttemptTest(TestCase):
    def setUp(self) -> None:
        self.claim_token = generate_claim_token()
        self.registration = AgentRegistration.objects.create(
            organization_id=self.organization.id,
            claim_token_hash=hash_secret(self.claim_token),
            ip_bucket="x",
        )

    def test_locks_after_five_wrong_codes(self) -> None:
        attempt = start_code_claim(self.claim_token, "http://testserver")
        link = attempt.verification_uri.split("claim=", 1)[1]
        for _ in range(5):
            with pytest.raises(ClaimCodeRejected):
                resolve_claim_device(
                    link, "BBBB-BBBB" if attempt.user_code != "BBBB-BBBB" else "CCCC-CCCC"
                )
        self.registration.refresh_from_db()
        assert self.registration.claim_attempt_tries == 5
        with pytest.raises(ClaimCodeRejected, match="locked"):
            resolve_claim_device(link, attempt.user_code)

    def test_right_code_resolves(self) -> None:
        attempt = start_code_claim(self.claim_token, "http://testserver")
        link = attempt.verification_uri.split("claim=", 1)[1]
        device = resolve_claim_device(link, attempt.user_code)
        assert device.user_code == attempt.user_code

    def test_poll_pending(self) -> None:
        start_code_claim(self.claim_token, "http://testserver")
        assert exchange_claim_grant(self.claim_token).error == "authorization_pending"

    def test_poll_unknown_token(self) -> None:
        assert exchange_claim_grant("clm_nope").error == "invalid_grant"
