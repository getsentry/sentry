import pytest

from sentry.agent_signup import pow
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

SMALL = {"agent-signup.pow-iterations": 64, "agent-signup.pow-segments": 8}


@override_options(SMALL)
class ProofOfWorkTest(TestCase):
    def solution(self, ip: str = "1.2.3.4") -> dict[str, object]:
        challenge = pow.issue_challenge(ip)
        return {
            "challenge": challenge.token,
            "checkpoints": pow.solve(challenge.token, challenge.iterations, challenge.segments),
        }

    def test_valid_solution(self) -> None:
        pow.verify(self.solution(), "1.2.3.4")

    def test_missing(self) -> None:
        with pytest.raises(pow.InvalidProofOfWork, match="pow_required"):
            pow.verify(None, "1.2.3.4")

    def test_single_use(self) -> None:
        solution = self.solution()
        pow.verify(solution, "1.2.3.4")
        with pytest.raises(pow.InvalidProofOfWork, match="pow_reused"):
            pow.verify(solution, "1.2.3.4")

    def test_bound_to_ip(self) -> None:
        with pytest.raises(pow.InvalidProofOfWork, match="pow_wrong_ip"):
            pow.verify(self.solution("1.2.3.4"), "5.6.7.8")

    @override_options({**SMALL, "agent-signup.pow-sampled-segments": 8})
    def test_skipped_work_is_caught(self) -> None:
        solution = self.solution()
        checkpoints = list(solution["checkpoints"])  # type: ignore[call-overload]
        checkpoints[3] = "0" * 64
        with pytest.raises(pow.InvalidProofOfWork, match="pow_invalid"):
            pow.verify({**solution, "checkpoints": checkpoints}, "1.2.3.4")

    def test_forged_token(self) -> None:
        with pytest.raises(pow.InvalidProofOfWork, match="pow_invalid"):
            pow.verify({"challenge": "forged", "checkpoints": ["0" * 64] * 8}, "1.2.3.4")
