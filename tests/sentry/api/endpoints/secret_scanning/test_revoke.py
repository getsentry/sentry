from datetime import timedelta
from unittest.mock import patch

import meteorjson as orjson
from django.core import mail
from django.core.cache import cache
from django.http import HttpResponse
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingStatus,
)
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.security.secret_scanning import findings
from sentry.security.secret_scanning.findings import MAX_FINDINGS
from sentry.security.secret_scanning.tasks import requeue_stale_partner_findings
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

QUEUE = "sentry.security.secret_scanning.tasks.process_partner_findings"


@control_silo_test
class SecretScanningRevokeEndpointTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-revoke")

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.enterContext(
            override_options(
                {
                    "secret-scanning.public.enabled": True,
                    "secret-scanning.public.dry-run": False,
                }
            )
        )
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner)

    def create_org_token(self) -> tuple[str, OrgAuthToken]:
        plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        with outbox_runner():
            token = self.create_org_auth_token(
                organization_id=self.organization.id,
                name="deploy-pipeline",
                token_hashed=hash_token(plaintext),
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
            )
        return plaintext, token

    def post(self, tokens: list[str], **extra: str) -> HttpResponse:
        return self.client.post(
            self.path,
            data=orjson.dumps({"tokens": tokens}),
            content_type="application/json",
            **extra,
        )

    def test_disabled_returns_503_without_touching_tokens(self) -> None:
        plaintext, token = self.create_org_token()
        with override_options({"secret-scanning.public.enabled": False}), patch(QUEUE) as queue:
            response = self.post([plaintext])
        assert response.status_code == 503
        assert not ExposedTokenPartnerFinding.objects.exists()
        queue.delay.assert_not_called()
        token.refresh_from_db()
        assert token.date_deactivated is None

    def test_authenticated_request_is_rejected(self) -> None:
        plaintext, _ = self.create_org_token()
        response = self.post([plaintext], HTTP_AUTHORIZATION="Bearer anything")
        assert response.status_code == 403
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_saves_only_hashes_and_queues(self) -> None:
        plaintext, _ = self.create_org_token()
        with patch(QUEUE) as queue:
            response = self.post([plaintext])
        assert response.status_code == 202
        assert response.content == b""
        finding = ExposedTokenPartnerFinding.objects.get()
        assert finding.partner == "public"
        assert finding.token_type == "sntrys_"
        assert finding.hashes == [hash_token(plaintext)]
        assert finding.url == ""
        queue.delay.assert_called_once_with(finding_ids=[finding.id])
        assert plaintext not in repr(ExposedTokenPartnerFinding.objects.values().get(id=finding.id))

    def test_well_formed_unmatched_token_responds_like_a_match(self) -> None:
        # The no-oracle invariant: a well-formed token that matches no real token
        # gets the same status and empty body as one that does, so the response
        # can't be used to tell whether a token is valid.
        unmatched = generate_token("some-org", "https://us.sentry.io")
        with self.tasks(), outbox_runner():
            response = self.post([unmatched])
        assert response.status_code == 202
        assert response.content == b""
        assert not ExposedTokenRevocation.objects.exists()
        # A public report that matched nothing is discarded, not stored or rechecked.
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_dry_run_discards_unmatched_public_token(self) -> None:
        # Even in dry run, a fake token that would revoke nothing is dropped rather
        # than left pending, so the public source can't fill the table.
        unmatched = generate_token("some-org", "https://us.sentry.io")
        with (
            override_options({"secret-scanning.public.dry-run": True}),
            self.tasks(),
            outbox_runner(),
        ):
            response = self.post([unmatched])
        assert response.status_code == 202
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_unrecognized_tokens_are_dropped_but_response_is_the_same(self) -> None:
        with patch(QUEUE) as queue:
            response = self.post(["not-a-sentry-token", "also junk"])
        assert response.status_code == 202
        assert not ExposedTokenPartnerFinding.objects.exists()
        queue.delay.assert_not_called()

    def test_duplicate_tokens_collapse_to_one_finding(self) -> None:
        plaintext, _ = self.create_org_token()
        with patch(QUEUE):
            self.post([plaintext, plaintext])
        assert ExposedTokenPartnerFinding.objects.count() == 1

    def test_too_many_tokens_returns_400(self) -> None:
        response = self.post(["sntrys_x"] * (MAX_FINDINGS + 1))
        assert response.status_code == 400
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_oversized_body_returns_413(self) -> None:
        # A body larger than the cap is rejected before it is parsed into memory.
        big = "x" * (64 * 1024 + 1)
        response = self.client.post(
            self.path,
            data=orjson.dumps({"tokens": [big]}),
            content_type="application/json",
        )
        assert response.status_code == 413
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_non_object_body_returns_400(self) -> None:
        response = self.client.post(
            self.path, data=orjson.dumps(["sntrys_x"]), content_type="application/json"
        )
        assert response.status_code == 400

    def test_dry_run_saves_finding_but_revokes_nothing(self) -> None:
        plaintext, token = self.create_org_token()
        with (
            override_options({"secret-scanning.public.dry-run": True}),
            self.tasks(),
            outbox_runner(),
        ):
            response = self.post([plaintext])
            findings.send_pending_notices(timezone.now())
        assert response.status_code == 202
        token.refresh_from_db()
        assert token.date_deactivated is None
        assert ExposedTokenPartnerFinding.objects.exists()
        assert not mail.outbox

    def test_revokes_token_notifies_owner_and_records_audit(self) -> None:
        plaintext, token = self.create_org_token()
        with self.tasks(), outbox_runner():
            response = self.post([plaintext])
            findings.send_pending_notices(timezone.now())

        assert response.status_code == 202
        token.refresh_from_db()
        assert token.date_deactivated is not None

        revocation = ExposedTokenRevocation.objects.get()
        assert revocation.reference.startswith("self-report:")
        assert revocation.token_hash == hash_token(plaintext)
        assert revocation.organization_id == self.organization.id

        # Found-in-public notice: no token name or last use leaked to the reporter-triggered mail.
        assert len(mail.outbox) == 1
        assert "deploy-pipeline" not in mail.outbox[0].body

    def test_public_dry_run_is_independent_of_partner_dry_run(self) -> None:
        plaintext, token = self.create_org_token()
        with override_options(
            {"secret-scanning.public.dry-run": True, "secret-scanning.partners.dry-run": False}
        ):
            with self.tasks(), outbox_runner():
                self.post([plaintext])
            finding = ExposedTokenPartnerFinding.objects.get()
            assert finding.status == PartnerFindingStatus.PENDING

            # A partner sweep must not revoke a public finding while public is in dry run.
            later = timezone.now() + timedelta(minutes=30)
            with freeze_time(later), self.tasks(), outbox_runner():
                requeue_stale_partner_findings()
            token.refresh_from_db()
            assert token.date_deactivated is None

        # Public dry run ends: the sweeper revokes it.
        with (
            override_options({"secret-scanning.public.dry-run": False}),
            freeze_time(timezone.now() + timedelta(minutes=30)),
            self.tasks(),
            outbox_runner(),
        ):
            requeue_stale_partner_findings()
        token.refresh_from_db()
        assert token.date_deactivated is not None

    def test_global_cap_returns_503_when_exceeded(self) -> None:
        with (
            override_options({"secret-scanning.public.requests-per-minute": 1}),
            freeze_time("2024-03-01"),
            patch(QUEUE),
        ):
            first = self.post(["sntrys_notreal"]).status_code
            second = self.post(["sntrys_notreal"]).status_code
        assert first == 202
        assert second == 503

    def test_junk_requests_do_not_consume_the_global_cap(self) -> None:
        # The global cap is spent only on requests that produce findings, so junk
        # can't exhaust the budget reserved for real reports.
        plaintext, _ = self.create_org_token()
        with (
            override_options({"secret-scanning.public.requests-per-minute": 1}),
            freeze_time("2024-03-01"),
            patch(QUEUE),
        ):
            junk = self.post(["not-a-sentry-token"]).status_code
            real = self.post([plaintext]).status_code
        assert junk == 202
        assert real == 202

    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_per_ip_rate_limit_returns_429(self) -> None:
        # The per-IP endpoint limit is 20/min; the 21st request in one window is blocked.
        with freeze_time("2024-03-01"), patch(QUEUE):
            statuses = [self.post(["sntrys_notreal"]).status_code for _ in range(21)]
        assert statuses.count(429) == 1
        assert statuses[-1] == 429

    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_authorization_header_is_not_a_validity_oracle(self) -> None:
        # The auth middleware treats this path as anonymous, so a submitted
        # credential never selects the user rate-limit bucket. A valid and an
        # invalid token therefore get the same IP-bucket rate-limit headers, so
        # the response can't be used to tell whether the token is real.
        user = self.create_user()
        token = self.create_user_auth_token(user=user, scope_list=["project:read"])
        with freeze_time("2024-03-01"), patch(QUEUE):
            valid = self.post(["sntrys_notreal"], HTTP_AUTHORIZATION=f"Bearer {token.token}")
            invalid = self.post(["sntrys_notreal"], HTTP_AUTHORIZATION="Bearer nope")
        assert valid.status_code == 403
        assert invalid.status_code == 403
        assert valid["X-Sentry-Rate-Limit-Limit"] == "20"
        assert valid["X-Sentry-Rate-Limit-Limit"] == invalid["X-Sentry-Rate-Limit-Limit"]

    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_session_auth_does_not_bypass_the_ip_limit(self) -> None:
        # A logged-in session must not select the user rate-limit bucket either,
        # or an attacker could sidestep the per-IP limit by signing in.
        self.login_as(self.owner)
        with freeze_time("2024-03-01"), patch(QUEUE):
            response = self.post(["sntrys_notreal"])
        assert response.status_code == 202
        assert response["X-Sentry-Rate-Limit-Limit"] == "20"

    def test_resubmission_enqueues_regardless_of_prior_match(self) -> None:
        # Resubmitting a token does the same work whether it previously matched (a
        # persisted finding the worker skips) or not (a discarded one, re-inserted),
        # so whether a task is dispatched can't reveal the token's prior validity.
        plaintext, _ = self.create_org_token()
        unmatched = generate_token("some-org", "https://us.sentry.io")
        with self.tasks(), outbox_runner():
            self.post([plaintext])
            self.post([unmatched])
        # The match persisted; the fake was discarded.
        assert ExposedTokenPartnerFinding.objects.count() == 1

        with patch(QUEUE) as queue:
            self.post([plaintext])
            self.post([unmatched])
        calls = queue.delay.call_args_list
        assert len(calls) == 2
        assert all(len(call.kwargs["finding_ids"]) == 1 for call in calls)

    def test_long_org_token_is_accepted(self) -> None:
        # An org token embeds the install URL and slug, so on a self-hosted install
        # it can run past the old 256-char cap; it must still be accepted.
        long_url = "https://" + "sub." * 45 + "example.com"
        plaintext = generate_token("a-long-organization-slug-for-testing-the-limit", long_url)
        assert 256 < len(plaintext) < 1024
        with patch(QUEUE) as queue:
            response = self.post([plaintext])
        assert response.status_code == 202
        finding = ExposedTokenPartnerFinding.objects.get()
        assert finding.hashes == [hash_token(plaintext)]
        queue.delay.assert_called_once_with(finding_ids=[finding.id])

    def test_personal_token_is_revoked(self) -> None:
        user = self.create_user()
        token = self.create_user_auth_token(user=user, scope_list=["project:read"])
        plaintext = token.token
        with self.tasks(), outbox_runner():
            response = self.post([plaintext])
        assert response.status_code == 202
        assert not ApiToken.objects.filter(id=token.id).exists()
        assert ExposedTokenRevocation.objects.filter(token_hash=hash_token(plaintext)).exists()
