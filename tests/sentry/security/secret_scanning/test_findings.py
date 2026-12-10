from sentry.security.exposed_tokens import Outcome
from sentry.security.models.exposedtokenpartnerfinding import PartnerFindingOutcome
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class PartnerFindingsTest(TestCase):
    def test_every_revocation_outcome_is_a_finding_outcome(self) -> None:
        assert {o.value for o in Outcome} <= set(PartnerFindingOutcome.values)
