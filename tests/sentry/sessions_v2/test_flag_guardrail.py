"""Flag rollout guardrails with the sessions dataset mocked: these never touch ClickHouse, the
issue platform producer is patched, and the flag provider is a mocked `safe_urlopen`."""

from __future__ import annotations

import hashlib
import hmac
import math
import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.flags.models import FlagWebHookSigningSecretModel
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.status_change_message import StatusChangeMessage
from sentry.models.group import GroupStatus
from sentry.sessions_v2.flag_guardrail import (
    Arm,
    Comparison,
    SequentialTest,
    guarded_comparisons,
    run_flag_guardrail,
    two_proportion_z,
)
from sentry.sessions_v2.grouptype import SessionHealthGroupType
from sentry.sessions_v2.models import FlagGuardrailRollback
from sentry.sessions_v2.tasks import schedule_flag_guardrails
from sentry.testutils.cases import APITestCase, TestCase
from sentry.utils import json
from sentry.workflow_engine.models import DataConditionGroup, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

MODULE = "sentry.sessions_v2.flag_guardrail"
FEATURE = "organizations:sessions-v2"
PRODUCE = (
    "sentry.workflow_engine.handlers.detector_outcome.issue_platform.produce_occurrence_to_kafka"
)
NOW = datetime(2024, 12, 21, 12, 0, tzinfo=UTC)
SESSIONS = "count_unique(session.id)"
HEALTHY = "healthy_rate()"
FLAG = "flags.fast_checkout"
RELEASE = "web-shop@2.5.0"

CONDITIONS = [
    (Condition.GREATER, 0.10, DetectorPriorityLevel.HIGH),
    (Condition.GREATER, 0.05, DetectorPriorityLevel.MEDIUM),
    (Condition.LESS_OR_EQUAL, 0.05, DetectorPriorityLevel.OK),
]


def arm(flag: str, sessions: int, healthy: float, **cohort: str) -> dict[str, Any]:
    return {"release": RELEASE, FLAG: flag, SESSIONS: sessions, HEALTHY: healthy, **cohort}


# Firefox with the flag on is 46% unhealthy against 2% off; every other browser is even.
FIREFOX_BAD = {
    "": [arm("true", 205, 0.868), arm("false", 495, 0.988)],
    "browser.name": [
        arm("true", 50, 0.54, **{"browser.name": "Firefox"}),
        arm("false", 129, 0.977, **{"browser.name": "Firefox"}),
        arm("true", 89, 0.966, **{"browser.name": "Chrome"}),
        arm("false", 181, 0.989, **{"browser.name": "Chrome"}),
        # Too few flag-on sessions to judge.
        arm("true", 4, 0.0, **{"browser.name": "Opera"}),
        arm("false", 30, 1.0, **{"browser.name": "Opera"}),
    ],
    "user.geo.country_code": [
        arm("true", 64, 0.83, **{"user.geo.country_code": "US"}),
        arm("false", 155, 0.98, **{"user.geo.country_code": "US"}),
    ],
}
RECOVERED = {
    "": [arm("true", 300, 0.985), arm("false", 300, 0.988)],
    "browser.name": [
        arm("true", 60, 0.98, **{"browser.name": "Firefox"}),
        arm("false", 60, 0.98, **{"browser.name": "Firefox"}),
    ],
}


def rows(by_cohort: dict[str, list[dict[str, Any]]]) -> Any:
    """Answers run_table_query by the cohort attribute grouped by, if any."""

    def run(*, selected_columns: list[str], **kwargs: Any) -> Any:
        cohort = next(
            (c for c in selected_columns if c not in ("release", FLAG, SESSIONS, HEALTHY)), ""
        )
        data = by_cohort.get(cohort, [])
        return {"data": [{k: v for k, v in row.items() if k in selected_columns} for row in data]}

    return run


TEST = SequentialTest()


def peeking_false_alarms(
    trials: int,
    looks: int,
    bad_share: float,
    per_look: tuple[int, int],
    alarms: Any,
    seed: int,
) -> float:
    """The share of rollouts that alarm at least once over `looks` looks, when the flag changes
    nothing: both arms bad at `bad_share`, each look adding `per_look` sessions to each arm."""
    rng = random.Random(seed)
    alarmed = 0
    for _ in range(trials):
        treatment = control = (0, 0)
        for _ in range(looks):
            t = sum(rng.random() < bad_share for _ in range(per_look[0]))
            c = sum(rng.random() < bad_share for _ in range(per_look[1]))
            treatment = (treatment[0] + per_look[0], treatment[1] + t)
            control = (control[0] + per_look[1], control[1] + c)
            comparison = Comparison(RELEASE, None, Arm(*treatment), Arm(*control))
            if treatment[0] >= 20 and alarms(comparison):
                alarmed += 1
                break
    return alarmed / trials


class GuardrailMathTest(TestCase):
    def test_sequential_test_and_guarded_value(self) -> None:
        comparison = Comparison(RELEASE, None, Arm(50, 23), Arm(129, 3))
        z = two_proportion_z(comparison.treatment, comparison.control)
        assert z is not None and 7 < z < 8
        p = TEST.p_value(comparison)
        assert p is not None and p < 1e-4
        assert TEST.guarded_value(comparison) == round(23 / 50 - 3 / 129, 6)
        # A large difference on few sessions isn't significant, so it doesn't count.
        noisy = Comparison(RELEASE, None, Arm(5, 1), Arm(15, 0))
        assert TEST.guarded_value(noisy) == 0.0
        # Better with the flag on is never a regression, and its p-value is 1.
        better = Comparison(RELEASE, None, Arm(100, 0), Arm(100, 20))
        assert TEST.guarded_value(better) == 0.0
        assert TEST.p_value(better) == 1.0
        assert two_proportion_z(Arm(10, 0), Arm(10, 0)) is None
        assert TEST.p_value(Comparison(RELEASE, None, Arm(10, 0), Arm(10, 0))) is None

    def test_p_value_matches_the_mixture_likelihood_ratio(self) -> None:
        comparison = Comparison(RELEASE, None, Arm(400, 40), Arm(400, 20))
        pooled = 60 / 800
        variance = pooled * (1 - pooled) * (2 / 400)
        tau2 = 0.05**2
        excess = 0.05
        ratio = math.sqrt(variance / (variance + tau2)) * math.exp(
            tau2 * excess**2 / (2 * variance * (variance + tau2))
        )
        p = TEST.p_value(comparison)
        assert p is not None and math.isclose(p, 1 / ratio)
        # More conservative than the fixed-sample one-sided p-value it replaces.
        z = two_proportion_z(comparison.treatment, comparison.control)
        assert z is not None
        assert p > 0.5 * math.erfc(z / math.sqrt(2))

    def test_the_cohort_with_the_highest_z_leads(self) -> None:
        """R8: a +77 pt excess on 35 sessions explains the regression better than a +22 pt one
        on 63, though the mixture, tuned to small excesses, gives the second a larger ratio."""
        how_to = Comparison(RELEASE, ("support.intent", "how_to"), Arm(35, 27), Arm(104, 0))
        team = Comparison(RELEASE, ("customer.plan", "team"), Arm(63, 14), Arm(203, 0))
        assert (TEST.log_likelihood_ratio(team) or 0) > (TEST.log_likelihood_ratio(how_to) or 0)
        kept = guarded_comparisons([team, how_to], 15, TEST)
        assert [c.key for c in kept] == [how_to.key]

    def test_alpha_and_tau_come_from_the_config(self) -> None:
        test = SequentialTest.from_config({"flag": "f", "metric": "healthy_rate", "alpha": 0.05})
        assert test.alpha == 0.05 and test.tau == 0.05
        # A legacy min_z is ignored.
        legacy = SequentialTest.from_config({"flag": "f", "metric": "healthy_rate", "min_z": 2})
        assert legacy == SequentialTest()

    def test_false_alarms_under_repeated_looks(self) -> None:
        """The flag changes nothing, and the guardrail looks 72 times as sessions come in (every
        5 minutes over 6 hours). A z-test past 2 alarms on most such rollouts sooner or later,
        and even past 3 well over its nominal 0.13%. The sequential test stays under alpha."""
        trials, looks, seed = 400, 72, 20261223
        for bad_share, per_look in ((0.05, (10, 30)), (0.2, (5, 5))):
            msprt = peeking_false_alarms(
                trials, looks, bad_share, per_look, TEST.is_significant, seed
            )
            z2 = peeking_false_alarms(
                trials,
                looks,
                bad_share,
                per_look,
                lambda c: (c.z or 0) >= 2 and c.excess > 0,
                seed,
            )
            z3 = peeking_false_alarms(
                trials,
                looks,
                bad_share,
                per_look,
                lambda c: (c.z or 0) >= 3 and c.excess > 0,
                seed,
            )
            assert msprt <= TEST.alpha, (bad_share, msprt)
            # One-sided z past 2 is p 0.023 at one look; peeking makes it many times that.
            assert z2 > 0.1, (bad_share, z2)
            assert z3 > msprt, (bad_share, z3, msprt)

    def test_finds_a_real_regression_while_it_ramps(self) -> None:
        """Firefox's checkout fails on 46% with the flag on against 2% off: the sequential
        test flags it within the first looks of the ramp."""
        rng = random.Random(7)
        treatment = control = (0, 0)
        for look in range(1, 73):
            treatment = (treatment[0] + 1, treatment[1] + (rng.random() < 0.46))
            control = (control[0] + 2, control[1] + sum(rng.random() < 0.02 for _ in range(2)))
            if TEST.is_significant(Comparison(RELEASE, None, Arm(*treatment), Arm(*control))):
                break
        assert look <= 30

    def test_one_view_per_release(self) -> None:
        firefox = Comparison(RELEASE, ("browser.name", "Firefox"), Arm(50, 23), Arm(129, 3))
        chrome = Comparison(RELEASE, ("browser.name", "Chrome"), Arm(89, 3), Arm(181, 2))
        us = Comparison(RELEASE, ("user.geo.country_code", "US"), Arm(64, 11), Arm(155, 3))
        whole = Comparison(RELEASE, None, Arm(205, 27), Arm(495, 6))
        other = Comparison("web-shop@2.4.0", None, Arm(100, 2), Arm(100, 2))
        kept = guarded_comparisons([whole, firefox, chrome, us, other], 20, TEST)
        # The browser explains it best (highest z): its cohorts, not the country or the
        # release as a whole. A release with nothing significant is read whole.
        assert [c.key for c in kept] == [firefox.key, chrome.key, other.key]


class GuardrailTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        patcher = patch(PRODUCE)
        self.produce: MagicMock = patcher.start()
        self.addCleanup(patcher.stop)

    def guardrail(
        self,
        config: dict[str, Any] | None = None,
        conditions: Sequence[tuple[str, float, int]] = CONDITIONS,
    ) -> Detector:
        group = DataConditionGroup.objects.create(
            logic_type=DataConditionGroup.Type.ANY, organization_id=self.organization.id
        )
        for type, comparison, result in conditions:
            DataCondition.objects.create(
                type=type, comparison=comparison, condition_result=result, condition_group=group
            )
        return Detector.objects.create(
            project=self.project,
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            name="fast_checkout guardrail",
            config={
                "flag": "fast_checkout",
                "metric": "healthy_rate",
                "cohorts": ["browser.name", "user.geo.country_code"],
                "time_window": 6 * 3600,
                "min_sessions": 20,
                **(config or {}),
            },
            workflow_condition_group=group,
        )

    def sent(self) -> list[IssueOccurrence | StatusChangeMessage]:
        out = [
            call.kwargs["occurrence"] or call.kwargs["status_change"]
            for call in self.produce.call_args_list
        ]
        self.produce.reset_mock()
        return out


class GuardrailDetectorTest(GuardrailTestCase):
    def test_opens_for_the_cohort_and_resolves(self) -> None:
        detector = self.guardrail()
        with patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)) as query:
            packet = run_flag_guardrail(detector, NOW)
        assert packet is not None
        assert set(packet.comparisons) == {
            f"{RELEASE} · browser.name=Firefox",
            f"{RELEASE} · browser.name=Chrome",
        }
        first = query.call_args_list[0].kwargs
        assert first["query_string"] == f"has:{FLAG} has:release"
        assert first["selected_columns"] == ["release", FLAG, SESSIONS, HEALTHY]
        assert first["sampling_mode"] == "HIGHEST_ACCURACY"
        assert first["params"].end - first["params"].start == timedelta(hours=6)

        (opened,) = self.sent()
        assert isinstance(opened, IssueOccurrence)
        assert opened.type is SessionHealthGroupType
        assert (
            opened.issue_title
            == "Flag rollout: fast_checkout worse when on for browser.name=Firefox"
        )
        assert opened.subtitle.startswith(
            "Unhealthy sessions 46.0% with fast_checkout on against 2.3% off for "
            "browser.name=Firefox in web-shop@2.5.0 (+43.7 pts, z 7."
        )
        assert opened.evidence_data["cohort"] == ["browser.name", "Firefox"]
        assert opened.evidence_data["treatment"]["sessions"] == 50
        assert opened.evidence_data["test"] == "msprt"
        assert opened.evidence_data["p_value"] < opened.evidence_data["alpha"]
        assert opened.priority == DetectorPriorityLevel.HIGH

        with patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(RECOVERED)):
            run_flag_guardrail(detector, NOW + timedelta(minutes=30))
        (resolved,) = self.sent()
        assert isinstance(resolved, StatusChangeMessage)
        assert resolved.new_status == GroupStatus.RESOLVED
        assert resolved.fingerprint == opened.fingerprint

    def test_a_group_no_longer_read_resolves(self) -> None:
        detector = self.guardrail()
        with patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)):
            run_flag_guardrail(detector, NOW)
        (opened,) = self.sent()
        # The rollout finished: no flag-off sessions are left to compare with.
        with patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows({})):
            run_flag_guardrail(detector, NOW + timedelta(minutes=30))
        (resolved,) = self.sent()
        assert isinstance(resolved, StatusChangeMessage)
        assert resolved.fingerprint == opened.fingerprint

    def test_marker_and_custom_values(self) -> None:
        from sentry.sessions_v2.models import HealthMarker

        marker = HealthMarker.objects.create(
            organization=self.organization, name="Checkout failed", query="session.errors:>0"
        )
        detector = self.guardrail(
            {
                "metric": "marker_rate",
                "marker_id": str(marker.id),
                "treatment": "variant-b",
                "control": "control",
                "cohorts": [],
            }
        )
        column = "marker_rate(`session.errors:>0`)"
        data = [
            {"release": RELEASE, FLAG: "variant-b", SESSIONS: 100, column: 0.30},
            {"release": RELEASE, FLAG: "control", SESSIONS: 100, column: 0.02},
            # A third arm is neither: left out.
            {"release": RELEASE, FLAG: "variant-c", SESSIONS: 100, column: 0.90},
        ]
        with patch(
            f"{MODULE}.Sessions.run_table_query",
            side_effect=lambda **kw: {"data": data},
        ):
            packet = run_flag_guardrail(detector, NOW)
        assert packet is not None
        (comparison,) = packet.comparisons.values()
        assert comparison.treatment.bad_share == 0.30
        (opened,) = self.sent()
        assert isinstance(opened, IssueOccurrence)
        assert opened.subtitle.startswith("Checkout failed 30.0% with fast_checkout on")

    def test_deleted_marker_is_skipped(self) -> None:
        detector = self.guardrail({"metric": "marker_rate", "marker_id": "999999"})
        with patch(f"{MODULE}.Sessions.run_table_query") as query:
            assert run_flag_guardrail(detector, NOW) is None
        query.assert_not_called()

    def test_scheduler_needs_the_feature(self) -> None:
        detector = self.guardrail({"time_window": 900})
        with patch("sentry.sessions_v2.tasks.run_flag_guardrail.delay") as delay:
            schedule_flag_guardrails()
            delay.assert_not_called()
            with self.feature(FEATURE):
                schedule_flag_guardrails()
        delay.assert_called_once()
        assert delay.call_args.kwargs["detector_id"] == detector.id


class GuardrailRollbackTest(GuardrailTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.secret = FlagWebHookSigningSecretModel.objects.create(
            organization=self.organization, provider="generic", secret="a" * 32
        )

    def test_high_priority_calls_the_provider_once(self) -> None:
        detector = self.guardrail()
        rollback = FlagGuardrailRollback.objects.create(
            organization=self.organization,
            detector=detector,
            provider="generic",
            url="https://flags.example.com/disable",
        )
        with (
            patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)),
            patch("sentry.http.safe_urlopen") as urlopen,
        ):
            urlopen.return_value.status_code = 200
            run_flag_guardrail(detector, NOW)
        urlopen.assert_called_once()
        call = urlopen.call_args
        assert call.args[0] == "https://flags.example.com/disable"
        body = call.kwargs["data"]
        payload = json.loads(body)
        assert payload["action"] == "disable"
        assert payload["flag"] == "fast_checkout"
        assert payload["cohort"] == ["browser.name", "Firefox"]
        expected = hmac.new(b"a" * 32, body, hashlib.sha256).hexdigest()
        assert call.kwargs["headers"]["X-Sentry-Signature"] == expected
        rollback.refresh_from_db()
        assert rollback.last_status == 200
        assert rollback.last_error is None

    def test_failure_is_recorded_without_the_url(self) -> None:
        detector = self.guardrail()
        rollback = FlagGuardrailRollback.objects.create(
            organization=self.organization,
            detector=detector,
            provider="unleash",
            url="https://unleash.example.com/api/admin/x/off",
            token="admin-token",
        )
        with (
            patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)),
            patch("sentry.http.safe_urlopen", side_effect=ConnectionError("refused")) as urlopen,
        ):
            run_flag_guardrail(detector, NOW)
        assert urlopen.call_args.kwargs["headers"]["Authorization"] == "admin-token"
        rollback.refresh_from_db()
        assert rollback.last_status is None
        assert rollback.last_error == "ConnectionError"

    def test_not_automatic_or_medium_does_not_call(self) -> None:
        detector = self.guardrail()
        FlagGuardrailRollback.objects.create(
            organization=self.organization,
            detector=detector,
            provider="generic",
            url="https://flags.example.com/disable",
            automatic=False,
        )
        with (
            patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)),
            patch("sentry.http.safe_urlopen") as urlopen,
        ):
            run_flag_guardrail(detector, NOW)
        urlopen.assert_not_called()


class FlagGuardrailEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.detector = Detector.objects.create(
            project=self.project,
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            name="fast_checkout guardrail",
            config={
                "flag": "fast_checkout",
                "metric": "healthy_rate",
                "cohorts": ["browser.name"],
                "min_sessions": 20,
            },
        )

    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-flag-guardrails",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def rollback_url(self, detector_id: int) -> str:
        return reverse(
            "sentry-api-0-organization-flag-guardrail-rollback",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "detector_id": detector_id,
            },
        )

    def test_needs_the_feature(self) -> None:
        assert self.client.get(self.url()).status_code == 404

    def test_comparisons_worst_first(self) -> None:
        FlagGuardrailRollback.objects.create(
            organization=self.organization,
            detector=self.detector,
            provider="launchdarkly",
            url="https://app.launchdarkly.com/webhook/triggers/secret-token",
        )
        with (
            self.feature(FEATURE),
            patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows(FIREFOX_BAD)),
        ):
            response = self.client.get(self.url(), {"flag": "fast_checkout", "project": -1})
            other = self.client.get(self.url(), {"flag": "something_else", "project": -1})
        assert response.status_code == 200
        (guardrail,) = response.data
        assert guardrail["flag"] == "fast_checkout"
        assert guardrail["rateName"] == "Unhealthy sessions"
        first = guardrail["comparisons"][0]
        assert first["cohort"] == ["browser.name", "Firefox"]
        assert first["significant"] is True
        opera = next(
            c for c in guardrail["comparisons"] if c["cohort"] == ["browser.name", "Opera"]
        )
        assert opera["enoughSessions"] is False
        assert guardrail["rollback"]["provider"] == "launchdarkly"
        assert "secret-token" not in json.dumps(response.data)
        assert other.data == []

    def test_set_and_call_rollback(self) -> None:
        with self.feature(FEATURE):
            bad = self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "generic", "url": "ftp://example.com"},
                format="json",
            )
            assert bad.status_code == 400
            response = self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "statsig", "url": "https://statsig.example.com/x", "token": "k"},
                format="json",
            )
            assert response.status_code == 200
            assert response.data == {
                "provider": "statsig",
                "automatic": True,
                "hasToken": True,
                "lastCalledAt": None,
                "lastStatus": None,
                "lastError": None,
            }
            with patch("sentry.http.safe_urlopen") as urlopen:
                urlopen.return_value.status_code = 204
                called = self.client.post(self.rollback_url(self.detector.id))
        assert called.status_code == 200
        assert called.data["lastStatus"] == 204
        assert urlopen.call_args.kwargs["method"] == "PUT"
        assert urlopen.call_args.kwargs["headers"]["STATSIG-API-KEY"] == "k"

    def test_update_keeps_the_stored_url_and_token(self) -> None:
        with self.feature(FEATURE):
            no_url = self.client.put(
                self.rollback_url(self.detector.id), {"provider": "unleash"}, format="json"
            )
            assert no_url.status_code == 400
            self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "unleash", "url": "https://unleash.example.com/off", "token": "t1"},
                format="json",
            )
            kept = self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "unleash", "automatic": False},
                format="json",
            )
            assert kept.status_code == 200
            assert kept.data["hasToken"] is True
            assert kept.data["automatic"] is False
            rollback = FlagGuardrailRollback.objects.get(detector=self.detector)
            assert rollback.url == "https://unleash.example.com/off"
            assert rollback.token == "t1"

            replaced = self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "unleash", "token": "t2"},
                format="json",
            )
            assert "t2" not in json.dumps(replaced.data)
            rollback.refresh_from_db()
            assert rollback.token == "t2"

            removed = self.client.put(
                self.rollback_url(self.detector.id),
                {"provider": "launchdarkly", "token": ""},
                format="json",
            )
            assert removed.data["hasToken"] is False
            rollback.refresh_from_db()
            assert rollback.token == ""
            assert rollback.url == "https://unleash.example.com/off"

    def test_other_organizations_guardrail_is_not_found(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other = Detector.objects.create(
            project=other_project,
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            name="theirs",
            config={"flag": "x", "metric": "healthy_rate"},
        )
        with self.feature(FEATURE):
            response = self.client.put(
                self.rollback_url(other.id),
                {"provider": "generic", "url": "https://example.com/x"},
                format="json",
            )
        assert response.status_code == 404
        assert not FlagGuardrailRollback.objects.filter(detector=other).exists()


class FlagGuardrailDetectorApiTest(APITestCase):
    endpoint = "sentry-api-0-organization-project-detector-index"
    method = "POST"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def payload(self, **config: Any) -> dict[str, Any]:
        return {
            "name": "fast_checkout guardrail",
            "type": "flag_rollout_guardrail",
            "config": {"flag": "fast_checkout", "metric": "healthy_rate", **config},
            "conditionGroup": {
                "logicType": "any",
                "conditions": [
                    {"type": "gt", "comparison": 0.1, "conditionResult": 75},
                    {"type": "lte", "comparison": 0.05, "conditionResult": 0},
                ],
            },
        }

    def test_create(self) -> None:
        with self.feature(FEATURE):
            response = self.get_success_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(cohorts=["browser.name"], minZ=3),
                status_code=201,
            )
        detector = Detector.objects.get(id=response.data["id"])
        assert detector.type == "flag_rollout_guardrail"
        assert detector.config["cohorts"] == ["browser.name"]
        assert detector.config["min_z"] == 3

    def test_rejects_bad_config(self) -> None:
        with self.feature(FEATURE):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(flag="has space"),
                status_code=400,
            )
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(treatment="on", control="ON"),
                status_code=400,
            )
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(metric="marker_rate"),
                status_code=400,
            )

    def test_listed_with_the_monitors(self) -> None:
        detector = Detector.objects.create(
            project=self.project,
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            name="fast_checkout guardrail",
            config={"flag": "fast_checkout", "metric": "healthy_rate"},
        )
        url = reverse(
            "sentry-api-0-organization-detector-index",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        with self.feature(FEATURE):
            response = self.client.get(url, {"project": self.project.id})
        assert response.status_code == 200
        assert str(detector.id) in [row["id"] for row in response.data]
        with self.feature(FEATURE):
            response = self.client.get(
                url, {"project": self.project.id, "query": "type:flag_rollout_guardrail"}
            )
        assert [row["id"] for row in response.data] == [str(detector.id)]
