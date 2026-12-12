import hashlib
import logging
from unittest.mock import patch

import meteorjson as orjson
import pytest
import responses
import sentry_sdk
from django.core import mail
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from sentry_sdk.types import Event

from sentry.api.authentication import OrgAuthTokenAuthentication
from sentry.hybridcloud.models import OrgAuthTokenReplica
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingOutcome,
    PartnerFindingStatus,
)
from sentry.security.secret_scanning import findings
from sentry.security.secret_scanning.findings import MAX_FINDINGS
from sentry.security.secret_scanning.partners import PARTNERS
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.secret_scanning import PartnerKey, publish_keys
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

CONFIG = PARTNERS["truffle"]
QUEUE = "sentry.security.secret_scanning.tasks.process_partner_findings"


@control_silo_test
class SecretScanningPartnerEndpointTest(TestCase):
    path = reverse("sentry-api-0-secret-scanning-partner", args=["truffle"])

    @pytest.fixture(autouse=True)
    def inject_fixtures(self, caplog: pytest.LogCaptureFixture) -> None:
        self._caplog = caplog

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.enterContext(
            override_options(
                {CONFIG.enabled_option: True, "secret-scanning.partners.dry-run": False}
            )
        )
        self.key = PartnerKey()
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

    def body(self, token: str, finding_id: str = "finding-1") -> bytes:
        return orjson.dumps(
            [
                {
                    "id": finding_id,
                    "token": token,
                    "type": "Sentry",
                    "url": "https://example.com/repo/blob/main/.env",
                    "source": "github",
                }
            ]
        )

    def post(
        self,
        body: bytes,
        *,
        signature: str | None = None,
        key_id: str | None = None,
        path: str | None = None,
        **extra: str,
    ) -> HttpResponse:
        return self.client.post(
            path or self.path,
            data=body,
            content_type="application/json",
            HTTP_TRUFFLE_PUBLIC_KEY_IDENTIFIER=key_id or self.key.key_id,
            HTTP_TRUFFLE_PUBLIC_KEY_SIGNATURE=(
                signature if signature is not None else self.key.sign(body)
            ),
            **extra,
        )

    @responses.activate
    def test_saves_only_hashes_and_queues_finding_ids(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        plaintext, _ = self.create_org_token()

        with patch(QUEUE) as queue:
            response = self.post(self.body(plaintext))

        assert response.status_code == 202
        assert response.content == b""
        finding = ExposedTokenPartnerFinding.objects.get()
        assert finding.partner == "truffle"
        assert finding.finding_id == "finding-1"
        assert finding.token_type == "sntrys_"
        assert finding.hashes == [hash_token(plaintext)]
        assert finding.url == "https://example.com/repo/blob/main/.env"
        assert finding.source == "github"
        assert finding.status == PartnerFindingStatus.PENDING
        queue.delay.assert_called_once_with(finding_ids=[finding.id])
        assert plaintext not in repr(queue.mock_calls)
        assert plaintext not in repr(ExposedTokenPartnerFinding.objects.values().get(id=finding.id))

    @responses.activate
    def test_dry_run_saves_finding_but_revokes_nothing(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        plaintext, token = self.create_org_token()

        with (
            override_options({"secret-scanning.partners.dry-run": True}),
            self.tasks(),
            outbox_runner(),
        ):
            response = self.post(self.body(plaintext))
            findings.send_pending_notices(timezone.now())

        assert response.status_code == 202
        token.refresh_from_db()
        assert token.date_deactivated is None
        assert ExposedTokenPartnerFinding.objects.get().status == PartnerFindingStatus.PENDING
        assert not mail.outbox

    @responses.activate
    def test_revokes_token_and_notifies_owners(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        plaintext, token = self.create_org_token()
        with assume_test_silo_mode(SiloMode.CELL):
            assert OrgAuthTokenAuthentication().authenticate_token(_request(), plaintext)

        self._caplog.set_level(logging.DEBUG)
        with self.tasks(), outbox_runner():
            response = self.post(self.body(plaintext))
            findings.send_pending_notices(timezone.now())

        assert response.status_code == 202
        token.refresh_from_db()
        assert token.date_deactivated is not None
        with assume_test_silo_mode(SiloMode.CELL):
            assert OrgAuthTokenReplica.objects.get(orgauthtoken_id=token.id).date_deactivated
            with pytest.raises(AuthenticationFailed):
                OrgAuthTokenAuthentication().authenticate_token(_request(), plaintext)

        finding = ExposedTokenPartnerFinding.objects.get()
        assert finding.status == PartnerFindingStatus.PROCESSED
        assert finding.outcome == PartnerFindingOutcome.REVOKED
        assert finding.resolved_at is not None

        assert [m.to for m in mail.outbox] == [["owner@example.com"]]
        message = mail.outbox[0]
        assert isinstance(message, mail.EmailMultiAlternatives)
        html = str(message.alternatives[0][0])
        for text in (str(message.body), html):
            assert "found in a public location" in text
            assert "deploy-pipeline" not in text
            assert "Last used" not in text
            assert "truffle" not in text.lower()
            assert "example.com/repo" not in text
            assert plaintext not in text
        assert self._caplog.records
        assert plaintext not in self._caplog.text

    @responses.activate
    def test_replayed_finding_is_saved_and_processed_once(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        plaintext, _ = self.create_org_token()
        body = self.body(plaintext)

        with self.tasks(), outbox_runner():
            assert self.post(body).status_code == 202
            findings.send_pending_notices(timezone.now())
        with patch(QUEUE) as queue:
            assert self.post(body).status_code == 202
        with self.tasks():
            findings.send_pending_notices(timezone.now())

        assert ExposedTokenPartnerFinding.objects.count() == 1
        queue.delay.assert_not_called()
        assert len(mail.outbox) == 1

    @responses.activate
    def test_rereported_personal_token_counts_as_already_inactive(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        with outbox_runner():
            plaintext = self.create_user_auth_token(self.owner, scope_list=[]).plaintext_token

        with self.tasks(), outbox_runner():
            assert self.post(self.body(plaintext, "finding-1")).status_code == 202
            assert self.post(self.body(plaintext, "finding-2")).status_code == 202

        assert not ApiToken.objects.filter(user_id=self.owner.id).exists()
        outcomes = dict(ExposedTokenPartnerFinding.objects.values_list("finding_id", "outcome"))
        assert outcomes == {
            "finding-1": PartnerFindingOutcome.REVOKED,
            "finding-2": PartnerFindingOutcome.ALREADY_INACTIVE,
        }

    @responses.activate
    def test_records_unrecognized_and_unsupported_tokens(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = orjson.dumps(
            [
                {"id": "a", "token": "not-a-sentry-token", "url": "", "source": ""},
                {"id": "b", "token": "sntrya_" + "a" * 64, "url": "", "source": ""},
                {"id": "c", "token": "sntrys_unknown", "url": "", "source": ""},
            ]
        )

        with self.tasks(), outbox_runner():
            assert self.post(body).status_code == 202

        rows = ExposedTokenPartnerFinding.objects.order_by("finding_id")
        assert [(r.finding_id, r.token_type, r.outcome, r.resolved_at is None) for r in rows] == [
            # Not a Sentry token, so nothing is owed for it.
            ("a", "unrecognized", PartnerFindingOutcome.UNRECOGNIZED, False),
            ("b", "sntrya_", PartnerFindingOutcome.SKIPPED_UNSUPPORTED, True),
            ("c", "sntrys_", PartnerFindingOutcome.NOT_FOUND, True),
        ]
        assert not mail.outbox

    @responses.activate
    def test_unavailable_when_keys_cannot_be_fetched(self) -> None:
        responses.add(responses.GET, CONFIG.keys_url, status=500)

        with patch(QUEUE) as queue:
            assert self.post(self.body("sntrys_abc")).status_code == 503

        queue.delay.assert_not_called()

    @responses.activate
    def test_rejects_missing_or_bad_signature(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = self.body("sntrys_abc")
        other = PartnerKey()

        with patch(QUEUE) as queue:
            assert self.post(body, signature="").status_code == 401
            assert self.post(body, signature=self.key.sign(b"[]")).status_code == 401
            # The key list was fetched this minute, so an unlisted key can't be
            # checked again yet.
            assert (
                self.post(body, signature=other.sign(body), key_id=other.key_id).status_code == 503
            )

        queue.delay.assert_not_called()
        assert not ExposedTokenPartnerFinding.objects.exists()

    def test_rejects_authorization_header(self) -> None:
        response = self.post(self.body("sntrys_abc"), HTTP_AUTHORIZATION="Bearer sntrys_abc")

        assert response.status_code == 403

    def test_unavailable_while_disabled(self) -> None:
        with override_options({CONFIG.enabled_option: False}):
            assert self.post(self.body("sntrys_abc")).status_code == 503

    @responses.activate
    def test_unavailable_when_rate_limited(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())

        with patch("sentry.ratelimits.backend.is_limited", return_value=True):
            assert self.post(self.body("sntrys_abc")).status_code == 503

        assert not ExposedTokenPartnerFinding.objects.exists()

    @responses.activate
    def test_unavailable_when_save_fails(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())

        with (
            patch(
                "sentry.api.endpoints.secret_scanning.partner.save_findings",
                side_effect=DatabaseError,
            ),
            patch(QUEUE) as queue,
        ):
            assert self.post(self.body("sntrys_abc")).status_code == 503

        queue.delay.assert_not_called()

    @responses.activate
    def test_accepts_when_queueing_fails(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())

        with patch(QUEUE) as queue:
            queue.delay.side_effect = RuntimeError("broker down")
            assert self.post(self.body("sntrys_abc")).status_code == 202

        assert ExposedTokenPartnerFinding.objects.get().status == PartnerFindingStatus.PENDING

    @responses.activate
    def test_rejects_malformed_payloads(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())

        for body in (b"not json", b'{"id": "1"}'):
            assert self.post(body).status_code == 400, body

    @responses.activate
    def test_keeps_findings_with_a_usable_token(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = orjson.dumps(
            [
                {"token": "sntrys_abc"},
                {"id": "empty", "token": ""},
                {"id": "x" * 257, "token": "sntrys_abc"},
                {"id": "bad-url", "token": "sntrys_abc", "url": 1},
                {"id": "good", "token": "sntrys_abc"},
            ]
        )

        with patch(QUEUE):
            assert self.post(body).status_code == 202

        finding_ids = set(ExposedTokenPartnerFinding.objects.values_list("finding_id", flat=True))
        token_id = "token:" + hash_token("sntrys_abc")
        long_id = "sha256:" + hashlib.sha256(("x" * 257).encode()).hexdigest()
        # The empty token is dropped. The rest keep a stable id and lose bad fields.
        assert finding_ids == {token_id, long_id, "bad-url", "good"}
        assert ExposedTokenPartnerFinding.objects.get(finding_id="bad-url").url == ""

    @responses.activate
    def test_strips_nul_characters(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = orjson.dumps(
            [{"id": "a\x00b", "token": "sntrys_abc", "url": "https://x/\x00", "source": "\x00"}]
        )

        with patch(QUEUE):
            assert self.post(body).status_code == 202

        finding = ExposedTokenPartnerFinding.objects.get()
        assert (finding.finding_id, finding.url, finding.source) == ("ab", "https://x/", "")

    @responses.activate
    def test_numeric_ids_are_kept_as_text(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())

        with patch(QUEUE):
            assert self.post(orjson.dumps([{"id": 7, "token": "sntrys_abc"}])).status_code == 202

        assert ExposedTokenPartnerFinding.objects.get().finding_id == "7"

    @responses.activate
    def test_queues_findings_in_batches(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = orjson.dumps([{"id": str(i), "token": "sntrys_abc"} for i in range(25)])

        with patch(QUEUE) as queue:
            assert self.post(body).status_code == 202

        sizes = [len(c.kwargs["finding_ids"]) for c in queue.delay.call_args_list]
        assert sizes == [10, 10, 5]

    @responses.activate
    def test_rejects_too_many_findings(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        body = orjson.dumps(
            [{"id": str(i), "token": "sntrys_abc"} for i in range(MAX_FINDINGS + 1)]
        )

        assert self.post(body).status_code == 413

    def test_rejects_oversized_body(self) -> None:
        assert self.post(b"[" + b" " * 1024 * 1024 + b"]").status_code == 413

    def test_rejects_oversized_body_without_content_length(self) -> None:
        with patch("django.http.request.HttpRequest.body", b"[" + b" " * 1024 * 1024 + b"]"):
            response = self.post(b"[]", CONTENT_LENGTH="")

        assert response.status_code == 413

    def test_unknown_partner_is_not_found(self) -> None:
        path = reverse("sentry-api-0-secret-scanning-partner", args=["nobody"])

        assert self.post(self.body("sntrys_abc"), path=path).status_code == 404

    def test_only_accepts_post(self) -> None:
        assert self.client.get(self.path).status_code == 405

    @responses.activate
    def test_events_drop_request_body_and_frame_variables(self) -> None:
        publish_keys(CONFIG.keys_url, self.key.entry())
        plaintext = "sntrys_" + "b" * 40
        processed: list[Event | None] = []

        def capture(*args: object) -> list[int]:
            processed.append(_run_event_processors(plaintext))
            raise DatabaseError

        with patch("sentry.api.endpoints.secret_scanning.partner.save_findings", capture):
            assert self.post(self.body(plaintext)).status_code == 503

        (event,) = processed
        assert event is not None
        assert plaintext not in repr(event)


def _request() -> Request:
    return Request(HttpRequest())


def _run_event_processors(plaintext: str) -> Event | None:
    frame = {"function": "post", "vars": {"token": plaintext}}
    event: Event = {
        "request": {"data": [{"token": plaintext}]},
        "exception": {"values": [{"type": "DatabaseError", "stacktrace": {"frames": [frame]}}]},
    }
    return sentry_sdk.get_current_scope().run_event_processors(event, {})
