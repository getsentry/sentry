import tempfile
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command

from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.exposed_token_notices import send_preview_notice
from sentry.security.exposed_tokens import Outcome
from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingOutcome,
    PartnerFindingStatus,
)
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.security.secret_scanning import findings
from sentry.security.secret_scanning.tasks import (
    report_overdue_partner_findings,
    requeue_stale_partner_findings,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

NOW = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
QUEUE = "sentry.security.secret_scanning.tasks.process_partner_findings"


@control_silo_test
class PartnerFindingsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(freeze_time(NOW))
        self.enterContext(override_options({"secret-scanning.partners.dry-run": False}))
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner)

    def create_org_token_finding(self, finding_id: str = "finding-1") -> ExposedTokenPartnerFinding:
        plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        with outbox_runner():
            self.create_org_auth_token(
                organization_id=self.organization.id,
                name="deploy-pipeline",
                token_hashed=hash_token(plaintext),
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
            )
        return self.create_exposed_token_partner_finding(
            finding_id=finding_id, hashes=[hash_token(plaintext)], received_at=NOW
        )

    def test_every_revocation_outcome_is_a_finding_outcome(self) -> None:
        assert {o.value for o in Outcome} <= set(PartnerFindingOutcome.values)

    def test_revocation_is_recorded_under_a_daily_partner_reference(self) -> None:
        finding = self.create_org_token_finding()

        with self.tasks(), outbox_runner():
            findings.process_findings([finding.id])

        record = ExposedTokenRevocation.objects.get()
        assert record.reference == "partner:truffle:2024-03-01"
        assert record.source == "github https://example.com/repo"
        # Notices wait for the sweeper.
        assert record.notification_status == ExposedTokenNotificationStatus.PENDING
        assert not mail.outbox

    def test_dry_run_revokes_nothing_and_leaves_finding_pending(self) -> None:
        finding = self.create_org_token_finding()

        with (
            override_options({"secret-scanning.partners.dry-run": True}),
            self.tasks(),
            outbox_runner(),
        ):
            findings.process_findings([finding.id])

        assert not ExposedTokenRevocation.objects.exists()
        token = OrgAuthToken.objects.get()
        assert token.date_deactivated is None
        finding.refresh_from_db()
        assert finding.status == PartnerFindingStatus.PENDING
        assert (finding.outcome, finding.processed_at, finding.attempts) == (None, None, 0)

    def test_sweeper_revokes_dry_run_findings_once_the_dry_run_ends(self) -> None:
        finding = self.create_org_token_finding()
        with override_options({"secret-scanning.partners.dry-run": True}):
            findings.process_findings([finding.id])
        self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(days=1),
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.NOT_FOUND,
        )

        with freeze_time(NOW + timedelta(minutes=30)):
            with (
                override_options({"secret-scanning.partners.dry-run": True}),
                patch(QUEUE) as queue,
            ):
                requeue_stale_partner_findings()
                report_overdue_partner_findings()
            queue.delay.assert_not_called()

            with self.tasks(), outbox_runner():
                requeue_stale_partner_findings()

        finding.refresh_from_db()
        assert finding.outcome == PartnerFindingOutcome.REVOKED
        assert OrgAuthToken.objects.get().date_deactivated is not None

    def assert_finding_reported(
        self,
        finding: ExposedTokenPartnerFinding,
        *,
        outcome: PartnerFindingOutcome,
        token_type: str,
        organization_id: int | None,
        dry_run: bool,
        token_kind: str | None = None,
    ) -> None:
        with (
            override_options({"secret-scanning.partners.dry-run": dry_run}),
            patch("sentry.security.secret_scanning.findings.logger") as logger,
            patch("sentry.security.secret_scanning.findings.metrics") as metrics,
            outbox_runner(),
        ):
            findings.process_findings([finding.id])

        logger.info.assert_called_once_with(
            "secret_scanning.partner.finding-processed",
            extra={
                "finding": finding.id,
                "partner": "truffle",
                "outcome": outcome,
                "token_type": token_type,
                "token_kind": token_kind,
                "organization_id": organization_id,
                "dry_run": dry_run,
                "source": "github",
            },
        )
        metrics.incr.assert_called_once_with(
            "secret_scanning.partner.findings",
            tags={
                "partner": "truffle",
                "outcome": outcome,
                "token_type": token_type,
                "token_kind": token_kind or "none",
                "dry_run": dry_run,
            },
            sample_rate=1.0,
        )

    def test_processed_finding_is_logged_with_its_org_and_counted_by_token_type(self) -> None:
        self.assert_finding_reported(
            self.create_org_token_finding(),
            outcome=PartnerFindingOutcome.REVOKED,
            token_type="sntrys_",
            organization_id=self.organization.id,
            dry_run=False,
        )

    def test_dry_run_finding_is_logged_and_counted(self) -> None:
        self.assert_finding_reported(
            self.create_org_token_finding(),
            outcome=PartnerFindingOutcome.REVOKED,
            token_type="sntrys_",
            organization_id=self.organization.id,
            dry_run=True,
        )

    def test_unrecognized_finding_is_logged_without_an_org(self) -> None:
        self.assert_finding_reported(
            self.create_exposed_token_partner_finding(token_type=findings.UNRECOGNIZED_TOKEN_TYPE),
            outcome=PartnerFindingOutcome.UNRECOGNIZED,
            token_type=findings.UNRECOGNIZED_TOKEN_TYPE,
            organization_id=None,
            dry_run=False,
        )

    def test_app_token_finding_is_logged_with_its_kind(self) -> None:
        app = self.create_internal_integration(organization=self.organization, name="deploy-bot")
        with outbox_runner():
            token = self.create_internal_integration_token(
                user=self.owner, internal_integration=app
            )
        # Integration tokens are unprefixed, so they're reported as personal tokens.
        finding = self.create_exposed_token_partner_finding(
            token_type="sntryu_", hashes=[hash_token(token.token)]
        )

        self.assert_finding_reported(
            finding,
            outcome=PartnerFindingOutcome.REVOKED,
            token_type="sntryi_",
            token_kind="internal_integration",
            organization_id=self.organization.id,
            dry_run=True,
        )

    def test_failed_finding_goes_back_to_pending(self) -> None:
        finding = self.create_exposed_token_partner_finding()

        with patch(
            "sentry.security.secret_scanning.findings.revoke_exposed_tokens",
            side_effect=RuntimeError("boom"),
        ):
            findings.process_findings([finding.id])

        finding.refresh_from_db()
        assert finding.status == PartnerFindingStatus.PENDING
        assert finding.outcome is None

    def test_finding_that_keeps_failing_is_recorded_as_failed(self) -> None:
        finding = self.create_exposed_token_partner_finding(attempts=findings.MAX_ATTEMPTS - 1)

        with patch(
            "sentry.security.secret_scanning.findings.revoke_exposed_tokens",
            side_effect=RuntimeError("boom"),
        ):
            findings.process_findings([finding.id])

        finding.refresh_from_db()
        assert finding.status == PartnerFindingStatus.PROCESSED
        assert finding.outcome == PartnerFindingOutcome.FAILED
        assert finding.attempts == findings.MAX_ATTEMPTS
        assert finding.resolved_at is None

    def test_run_that_died_counts_as_an_attempt(self) -> None:
        stuck = dict(status=PartnerFindingStatus.PROCESSING, processed_at=NOW - timedelta(hours=2))
        retried = self.create_exposed_token_partner_finding(attempts=0, **stuck)
        given_up = self.create_exposed_token_partner_finding(
            attempts=findings.MAX_ATTEMPTS - 1, **stuck
        )

        findings.stale_finding_ids(NOW)

        retried.refresh_from_db()
        given_up.refresh_from_db()
        assert (retried.status, retried.attempts) == (PartnerFindingStatus.PENDING, 1)
        assert (given_up.status, given_up.outcome) == (
            PartnerFindingStatus.PROCESSED,
            PartnerFindingOutcome.FAILED,
        )

    def test_processed_finding_is_not_processed_again(self) -> None:
        finding = self.create_exposed_token_partner_finding(status=PartnerFindingStatus.PROCESSED)

        with patch("sentry.security.secret_scanning.findings.revoke_exposed_tokens") as revoke:
            findings.process_findings([finding.id])

        revoke.assert_not_called()

    def test_sweeper_requeues_stale_findings_in_batches(self) -> None:
        self.create_exposed_token_partner_finding(received_at=NOW - timedelta(minutes=5))
        stale = [
            self.create_exposed_token_partner_finding(received_at=NOW - timedelta(minutes=30))
            for _ in range(11)
        ]
        stuck = self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(hours=3),
            status=PartnerFindingStatus.PROCESSING,
            processed_at=NOW - timedelta(hours=2),
        )
        running = self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(hours=3),
            status=PartnerFindingStatus.PROCESSING,
            processed_at=NOW - timedelta(minutes=5),
        )

        with patch(QUEUE) as queue:
            requeue_stale_partner_findings()

        ids = [f.id for f in stale] + [stuck.id]
        assert [c.kwargs["finding_ids"] for c in queue.delay.call_args_list] == [ids[:10], ids[10:]]
        running.refresh_from_db()
        assert running.status == PartnerFindingStatus.PROCESSING

    def test_one_notice_per_organization_for_tokens_reported_separately(self) -> None:
        first = self.create_org_token_finding("finding-1")
        second = self.create_org_token_finding("finding-2")
        with outbox_runner():
            findings.process_findings([first.id])
            findings.process_findings([second.id])
        assert not mail.outbox

        with self.tasks():
            findings.send_pending_notices(NOW)
            findings.send_pending_notices(NOW)

        assert [m.to for m in mail.outbox] == [["owner@example.com"]]
        assert "found in a public location" in str(mail.outbox[0].body)

    def test_failed_notices_are_retried_for_a_week(self) -> None:
        finding = self.create_org_token_finding()
        with outbox_runner():
            findings.process_findings([finding.id])

        with self.tasks():
            findings.send_pending_notices(NOW + timedelta(days=8))
        assert not mail.outbox
        with self.tasks():
            findings.send_pending_notices(NOW + timedelta(days=6))
        assert [m.to for m in mail.outbox] == [["owner@example.com"]]

    def test_notices_with_no_recipients_are_retried_for_recent_days(self) -> None:
        finding = self.create_org_token_finding()
        with outbox_runner():
            findings.process_findings([finding.id])
        self.owner.update(is_active=False)
        findings.send_pending_notices(NOW)
        self.owner.update(is_active=True)
        record = ExposedTokenRevocation.objects.get()
        assert record.notification_status == ExposedTokenNotificationStatus.NO_RECIPIENTS

        with self.tasks():
            findings.send_pending_notices(NOW + timedelta(days=8))
        assert not mail.outbox
        with self.tasks():
            findings.send_pending_notices(NOW + timedelta(days=1))
        assert [m.to for m in mail.outbox] == [["owner@example.com"]]

    def test_preview_of_partner_notice_uses_partner_wording(self) -> None:
        finding = self.create_org_token_finding()
        with outbox_runner():
            findings.process_findings([finding.id])

        with (
            override_options({"system.security-email": "security@example.com"}),
            self.tasks(),
        ):
            assert send_preview_notice("partner:truffle:2024-03-01", "me@example.com")

        body = str(mail.outbox[0].body)
        assert "found in a public location" in body
        assert "deploy-pipeline" not in body

    def test_not_found_findings_are_rechecked_for_thirty_days(self) -> None:
        recent = self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(days=29),
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.NOT_FOUND,
        )
        self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(days=31),
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.NOT_FOUND,
        )
        self.create_exposed_token_partner_finding(
            received_at=NOW - timedelta(days=1),
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED,
        )

        with patch(QUEUE) as queue:
            report_overdue_partner_findings()

        queue.delay.assert_called_once_with(finding_ids=[recent.id])
        recent.refresh_from_db()
        assert recent.status == PartnerFindingStatus.PENDING

    def test_deadline_report_counts_unresolved_findings_past_the_report_age(self) -> None:
        old = NOW - timedelta(days=8)
        processed = PartnerFindingStatus.PROCESSED
        self.create_exposed_token_partner_finding(received_at=old)
        self.create_exposed_token_partner_finding(
            received_at=old, status=processed, outcome=PartnerFindingOutcome.NOT_FOUND
        )
        self.create_exposed_token_partner_finding(
            received_at=old, status=processed, outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED
        )
        self.create_exposed_token_partner_finding(
            received_at=old,
            status=processed,
            outcome=PartnerFindingOutcome.REVOKED,
            resolved_at=old,
        )
        self.create_exposed_token_partner_finding(
            received_at=old,
            status=processed,
            outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED,
            resolved_at=NOW,
        )
        self.create_exposed_token_partner_finding(received_at=NOW - timedelta(days=6))

        with (
            override_options({"secret-scanning.partners.deadline-report-days": 7}),
            patch("sentry.security.secret_scanning.findings.metrics") as metrics,
        ):
            report = findings.report_overdue_findings(NOW)

        assert report == {
            "truffle": {"pending": 1, "not_found": 1, "skipped_unsupported": 1},
        }
        metrics.gauge.assert_called_once_with(
            "secret_scanning.partner.overdue_findings",
            3,
            tags={"partner": "truffle"},
            sample_rate=1.0,
        )

    def test_resolve_command_resolves_listed_processed_findings(self) -> None:
        processed = PartnerFindingStatus.PROCESSED
        unsupported = PartnerFindingOutcome.SKIPPED_UNSUPPORTED
        self.create_exposed_token_partner_finding(
            finding_id="a", status=processed, outcome=unsupported
        )
        self.create_exposed_token_partner_finding(finding_id="b")
        self.create_exposed_token_partner_finding(
            finding_id="c", status=processed, outcome=unsupported
        )
        # Saved from a numeric partner id.
        self.create_exposed_token_partner_finding(
            finding_id="7", status=processed, outcome=unsupported
        )
        ids_file = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        ids_file.write("a\nb\n\n7\n")
        ids_file.close()

        call_command(
            "resolve_partner_findings", "--partner", "truffle", "--finding-ids-file", ids_file.name
        )

        resolved = dict(ExposedTokenPartnerFinding.objects.values_list("finding_id", "resolved_at"))
        assert resolved == {"a": NOW, "b": None, "c": None, "7": NOW}

    def test_recheck_command_queues_pending_findings_of_the_partner(self) -> None:
        pending = [
            self.create_exposed_token_partner_finding(finding_id=finding_id).id
            for finding_id in ("a", "b")
        ]
        self.create_exposed_token_partner_finding(
            finding_id="c",
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.NOT_FOUND,
        )
        self.create_exposed_token_partner_finding(finding_id="d", partner="other")
        out = StringIO()

        with patch(QUEUE) as queue:
            call_command("recheck_partner_findings", "--partner", "truffle", stdout=out)

        queue.delay.assert_called_once_with(finding_ids=pending)
        assert out.getvalue().strip() == "Queued 2 finding(s)."

    def test_recheck_command_requeues_unresolved_skipped_findings(self) -> None:
        skipped = self.create_exposed_token_partner_finding(
            finding_id="a",
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED,
        )
        self.create_exposed_token_partner_finding(
            finding_id="b",
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED,
            resolved_at=NOW,
        )

        with patch(QUEUE) as queue:
            call_command("recheck_partner_findings", "--partner", "truffle", stdout=StringIO())

        queue.delay.assert_called_once_with(finding_ids=[skipped.id])
        skipped.refresh_from_db()
        assert skipped.status == PartnerFindingStatus.PENDING

    def test_recheck_command_in_a_dry_run_leaves_findings_pending(self) -> None:
        finding = self.create_org_token_finding()

        with override_options({"secret-scanning.partners.dry-run": True}), self.tasks():
            call_command("recheck_partner_findings", "--partner", "truffle", stdout=StringIO())

        finding.refresh_from_db()
        assert finding.status == PartnerFindingStatus.PENDING
        assert OrgAuthToken.objects.get().date_deactivated is None

    def test_cleanup_deletes_old_findings(self) -> None:
        self.create_exposed_token_partner_finding(
            finding_id="old", resolved_at=NOW - timedelta(days=91)
        )
        self.create_exposed_token_partner_finding(
            finding_id="recent", resolved_at=NOW - timedelta(days=89)
        )
        self.create_exposed_token_partner_finding(
            finding_id="unresolved", received_at=NOW - timedelta(days=200)
        )
        self.create_exposed_token_partner_finding(
            finding_id="ancient", received_at=NOW - timedelta(days=366)
        )
        self.create_exposed_token_partner_finding(
            finding_id="ancient-recently-resolved",
            received_at=NOW - timedelta(days=366),
            resolved_at=NOW - timedelta(days=1),
        )

        with patch.object(findings, "CLEANUP_BATCH_SIZE", 1):
            assert findings.delete_old_findings(NOW) == 2

        assert sorted(ExposedTokenPartnerFinding.objects.values_list("finding_id", flat=True)) == [
            "ancient-recently-resolved",
            "recent",
            "unresolved",
        ]


@control_silo_test
class LiveSourceFilterTest(TestCase):
    """The sweeper honors each source's own dry-run flag independently."""

    def setUp(self) -> None:
        super().setUp()
        self.partner = self.create_exposed_token_partner_finding(
            partner="truffle", finding_id="p", received_at=NOW - timedelta(days=1)
        )
        self.public = self.create_exposed_token_partner_finding(
            partner=findings.PUBLIC_PARTNER, finding_id="pub", received_at=NOW - timedelta(days=1)
        )
        self.github = self.create_exposed_token_partner_finding(
            partner=findings.GITHUB_PARTNER, finding_id="gh", received_at=NOW - timedelta(days=1)
        )

    def stale(self, *, partners_dry: bool, public_dry: bool, github_dry: bool) -> set[int]:
        with override_options(
            {
                "secret-scanning.partners.dry-run": partners_dry,
                "secret-scanning.public.dry-run": public_dry,
                "secret-scanning.github.dry-run": github_dry,
            }
        ):
            return set(findings.stale_finding_ids(NOW))

    def test_all_live_sweeps_all(self) -> None:
        assert self.stale(partners_dry=False, public_dry=False, github_dry=False) == {
            self.partner.id,
            self.public.id,
            self.github.id,
        }

    def test_all_dry_sweeps_none(self) -> None:
        assert self.stale(partners_dry=True, public_dry=True, github_dry=True) == set()

    def test_partners_live_special_sources_dry_sweeps_partners_only(self) -> None:
        assert self.stale(partners_dry=False, public_dry=True, github_dry=True) == {self.partner.id}

    def test_github_live_others_dry_sweeps_github_only(self) -> None:
        assert self.stale(partners_dry=True, public_dry=True, github_dry=False) == {self.github.id}

    def test_public_live_others_dry_sweeps_public_only(self) -> None:
        assert self.stale(partners_dry=True, public_dry=False, github_dry=True) == {self.public.id}

    def test_only_github_dry_sweeps_the_rest(self) -> None:
        assert self.stale(partners_dry=False, public_dry=False, github_dry=True) == {
            self.partner.id,
            self.public.id,
        }

    def test_only_public_dry_sweeps_the_rest(self) -> None:
        assert self.stale(partners_dry=False, public_dry=True, github_dry=False) == {
            self.partner.id,
            self.github.id,
        }

    def test_only_partners_dry_sweeps_the_rest(self) -> None:
        assert self.stale(partners_dry=True, public_dry=False, github_dry=False) == {
            self.public.id,
            self.github.id,
        }


@control_silo_test
class GithubFindingsTest(TestCase):
    """GitHub findings share the pipeline but have their own dry-run flag."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(freeze_time(NOW))
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner)

    def create_github_org_finding(self) -> ExposedTokenPartnerFinding:
        plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        with outbox_runner():
            self.create_org_auth_token(
                organization_id=self.organization.id,
                name="deploy-pipeline",
                token_hashed=hash_token(plaintext),
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
            )
        return self.create_exposed_token_partner_finding(
            partner=findings.GITHUB_PARTNER, hashes=[hash_token(plaintext)], received_at=NOW
        )

    def test_parse_github_findings_keeps_recognized_tokens_with_their_location(self) -> None:
        plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        alerts = [
            {"token": plaintext, "type": "sentry_org_token", "source": "commit", "url": "u"},
            # Duplicate of the first, collapses to one finding.
            {"token": plaintext, "type": "sentry_org_token", "source": "wiki", "url": "u2"},
            # Not shaped like a Sentry token: dropped, not stored.
            {"token": "not-a-token", "type": "x", "source": "commit", "url": "u3"},
        ]

        parsed = findings.parse_github_findings(alerts)

        assert len(parsed) == 1
        assert parsed[0].token_type == "sntrys_"
        assert parsed[0].hashes == frozenset({hash_token(plaintext)})
        assert parsed[0].source == "commit"
        assert parsed[0].url == "u"

    def test_live_github_revokes_under_a_github_reference(self) -> None:
        finding = self.create_github_org_finding()

        with (
            override_options({"secret-scanning.github.dry-run": False}),
            outbox_runner(),
        ):
            findings.process_findings([finding.id])

        assert OrgAuthToken.objects.get().date_deactivated is not None
        record = ExposedTokenRevocation.objects.get()
        assert record.reference == "partner:github:2024-03-01"
        finding.refresh_from_db()
        assert finding.outcome == PartnerFindingOutcome.REVOKED

    def test_github_dry_run_is_independent_of_the_partner_flag(self) -> None:
        # Partners live, GitHub still a dry run: the GitHub token is left alone.
        finding = self.create_github_org_finding()

        with (
            override_options(
                {
                    "secret-scanning.partners.dry-run": False,
                    "secret-scanning.github.dry-run": True,
                }
            ),
            outbox_runner(),
        ):
            findings.process_findings([finding.id])

        assert not ExposedTokenRevocation.objects.exists()
        assert OrgAuthToken.objects.get().date_deactivated is None
        finding.refresh_from_db()
        assert finding.status == PartnerFindingStatus.PENDING
