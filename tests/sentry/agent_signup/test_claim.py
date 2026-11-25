import pytest

from sentry.agent_signup.service import (
    AgentSignupError,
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
        attempt = start_code_claim(self.claim_token, "http://testserver")
        assert exchange_claim_grant(attempt.claim_token).error == "authorization_pending"

    def test_attempt_rotates_claim_token(self) -> None:
        attempt = start_code_claim(self.claim_token, "http://testserver")
        assert attempt.claim_token != self.claim_token
        assert exchange_claim_grant(self.claim_token).error == "invalid_grant"
        with pytest.raises(AgentSignupError, match="Unknown claim token"):
            start_code_claim(self.claim_token, "http://testserver")
        second = start_code_claim(attempt.claim_token, "http://testserver")
        assert second.claim_token not in (self.claim_token, attempt.claim_token)

    def test_attempt_ids_are_random(self) -> None:
        first = start_code_claim(self.claim_token, "http://testserver")
        second = start_code_claim(first.claim_token, "http://testserver")
        assert first.attempt_id.startswith("cla_")
        assert len(first.attempt_id) == len("cla_") + 24
        assert first.attempt_id != second.attempt_id

    def test_poll_unknown_token(self) -> None:
        assert exchange_claim_grant("clm_nope").error == "invalid_grant"
