from datetime import timedelta

import pytest
from django.utils import timezone

from sentry.agent_signup.assertion import (
    ASSERTION_TYP,
    InvalidAssertion,
    _signing_key,
    issue_assertion,
    issuer,
    verify_assertion,
)
from sentry.agent_signup.constants import JWT_BEARER_GRANT_TYPE, PRE_CLAIM_SCOPES
from sentry.agent_signup.service import exchange_identity_assertion
from sentry.models.agentregistration import (
    AgentRegistration,
    AgentRegistrationStatus,
    generate_claim_token,
    hash_secret,
)
from sentry.models.apitoken import ApiToken
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test
from sentry.utils import json, jwt


@control_silo_test
class IdentityAssertionTest(TestCase):
    def setUp(self) -> None:
        self.placeholder = self.create_user(email="agent-sandbox-test@agents.invalid")
        self.registration = AgentRegistration.objects.create(
            organization_id=self.organization.id,
            placeholder_user=self.placeholder,
            claim_token_hash=hash_secret(generate_claim_token()),
            ip_bucket="x",
        )

    def test_round_trip(self) -> None:
        token, expires = issue_assertion(self.registration)
        assert expires == self.registration.expires_at
        assert jwt.peek_header(token)["typ"] == ASSERTION_TYP
        assert verify_assertion(token) == self.registration.registration_id

    def test_rejects_other_key(self) -> None:
        claims = jwt.peek_claims(issue_assertion(self.registration)[0])
        forged = jwt.encode(claims, "not-the-key", headers={"typ": ASSERTION_TYP})
        with pytest.raises(InvalidAssertion):
            verify_assertion(forged)

    def test_rejects_wrong_typ(self) -> None:
        claims = jwt.peek_claims(issue_assertion(self.registration)[0])
        other = jwt.encode(claims, _signing_key(), headers={"typ": "JWT"})
        with pytest.raises(InvalidAssertion):
            verify_assertion(other)

    def test_rejects_expired(self) -> None:
        now = timezone.now()
        claims = {
            "iss": issuer(),
            "aud": issuer(),
            "sub": self.registration.registration_id,
            "exp": int((now - timedelta(minutes=1)).timestamp()),
        }
        expired = jwt.encode(claims, _signing_key(), headers={"typ": ASSERTION_TYP})
        with pytest.raises(InvalidAssertion):
            verify_assertion(expired)

    def test_exchange_mints_short_lived_pre_claim_token(self) -> None:
        result = exchange_identity_assertion(issue_assertion(self.registration)[0])
        assert result.token is not None
        assert result.token.user_id == self.placeholder.id
        assert result.token.scoping_organization_id == self.organization.id
        assert sorted(result.token.get_scopes()) == sorted(PRE_CLAIM_SCOPES)
        assert result.token.expires_at is not None
        assert result.token.expires_at <= timezone.now() + timedelta(hours=1)

    def test_exchange_can_repeat(self) -> None:
        assertion = issue_assertion(self.registration)[0]
        assert exchange_identity_assertion(assertion).token is not None
        assert exchange_identity_assertion(assertion).token is not None

    def test_exchange_rejected_after_claim(self) -> None:
        assertion = issue_assertion(self.registration)[0]
        self.registration.update(status=AgentRegistrationStatus.CLAIMED)
        assert exchange_identity_assertion(assertion).error == "invalid_grant"

    def test_exchange_rejects_garbage(self) -> None:
        assert exchange_identity_assertion("nope").error == "invalid_grant"
        assert exchange_identity_assertion(None).error == "invalid_request"

    def test_exchange_through_token_endpoint(self) -> None:
        assertion = issue_assertion(self.registration)[0]
        with override_options({"agent-signup.enabled": True}):
            response = self.client.post(
                "/oauth/token/", {"grant_type": JWT_BEARER_GRANT_TYPE, "assertion": assertion}
            )
        assert response.status_code == 200
        body = json.loads(response.content)
        assert body["token_type"] == "Bearer"
        assert body["refresh_token"] is None
        assert 0 < body["expires_in"] <= 3600
        assert ApiToken.objects.filter(user_id=self.placeholder.id).count() == 1

    def test_token_endpoint_unsupported_when_disabled(self) -> None:
        assertion = issue_assertion(self.registration)[0]
        with override_options({"agent-signup.enabled": False}):
            response = self.client.post(
                "/oauth/token/", {"grant_type": JWT_BEARER_GRANT_TYPE, "assertion": assertion}
            )
        assert response.status_code == 400
        assert json.loads(response.content)["error"] == "unsupported_grant_type"
