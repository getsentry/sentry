import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from inspect import unwrap
from typing import Any
from unittest.mock import Mock, patch

import pytest
from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from taskbroker_client.scheduler.config import crontab
from taskbroker_client.scheduler.runner import ScheduleEntry
from taskbroker_client.task import Task

from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.group import Group
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.processing_errors.grouptype import LowValueSpanConfigurationType
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.autofix.constants import AutofixAutomationTuningSettings
from sentry.seer.autofix.utils import (
    AGENTIC_TRIAGE_COHORT_OPTION,
    AutofixStoppingPoint,
    bulk_read_preferences_from_sentry_db,
)
from sentry.seer.models.agentic_triage import (
    SeerAgenticTriageRunErrorType,
    SeerAgenticTriageRunResult,
)
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowStrategy,
)
from sentry.snuba.referrer import Referrer
from sentry.tasks.seer.agentic_triage.cron import (
    TOKEN_BILLING_CUTOFF,
    TOKEN_BILLING_PRIOR_RUN_WINDOW,
    AgenticTriageShardPlan,
    ShardDispatchStatus,
    _agentic_triage_cron_expr,
    _complete_run,
    _current_schedule_id,
    _dispatch_pending_shards,
    _get_eligible_orgs_from_batch,
    _get_eligible_projects,
    _record_run_error,
    _update_run_extras,
    build_run_options,
    run_agentic_triage_execution,
    run_agentic_triage_for_org,
    schedule_agentic_triage,
)
from sentry.tasks.seer.agentic_triage.models import TriageAction
from sentry.tasks.seer.agentic_triage.simple_triage import (
    AGENTIC_TRIAGE_MAX_SEARCH_PAGES,
    ScoredCandidate,
    agentic_triage_snuba_factors,
    fixability_score_strategy,
    fixability_score_strategy_per_project,
)
from sentry.tasks.seer.agentic_triage.skip_cache import key as skip_cache_key
from sentry.tasks.seer.agentic_triage.skip_cache import mark_skipped, recently_skipped
from sentry.taskworker.namespaces import seer_tasks
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.fixtures import Fixtures
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils.redis import redis_clusters


def _dispatched_feature_body(
    organization: Organization,
) -> tuple[SeerRun, Any]:
    seer_run = SeerRun.objects.get(organization=organization, type=SeerRunType.FEATURE_RUN)
    outbox = CellOutbox.objects.get(
        category=OutboxCategory.SEER_RUN_CREATE,
        object_identifier=seer_run.id,
    )
    assert outbox.payload is not None
    return seer_run, outbox.payload["body"]


@override_settings(SENTRY_SELF_HOSTED=False)
@django_db_all
def test_dispatch_leaves_tool_mode_to_seer(default_organization: Organization) -> None:
    run = Factories.create_seer_workflow_run(organization=default_organization)
    plan = AgenticTriageShardPlan(payload={"candidates": []}, title="Triage")
    shards = [
        Factories.create_seer_workflow_run_execution(run=run, extras=plan.to_extras())
        for _ in range(3)
    ]

    status = _dispatch_pending_shards(run, default_organization, {}, time.monotonic())

    assert status == ShardDispatchStatus.COMPLETE
    for shard in shards:
        shard.refresh_from_db()
        assert shard.extras == plan.to_extras()
        outbox = CellOutbox.objects.get(
            category=OutboxCategory.SEER_RUN_CREATE, object_identifier=shard.seer_run_id
        )
        assert outbox.payload is not None
        assert "enable_code_mode_tools" not in outbox.payload["body"]["agent_run_options"]


@override_settings(SENTRY_SELF_HOSTED=False)
@django_db_all
def test_redispatch_preserves_original_request(default_organization: Organization) -> None:
    run = Factories.create_seer_workflow_run(organization=default_organization)
    plan = AgenticTriageShardPlan(payload={"candidates": []}, title="Triage")
    shard = Factories.create_seer_workflow_run_execution(run=run, extras=plan.to_extras())

    assert (
        _dispatch_pending_shards(run, default_organization, {}, time.monotonic())
        == ShardDispatchStatus.COMPLETE
    )
    original_run, original_body = _dispatched_feature_body(default_organization)

    assert (
        _dispatch_pending_shards(run, default_organization, {}, time.monotonic())
        == ShardDispatchStatus.COMPLETE
    )

    seer_run, body = _dispatched_feature_body(default_organization)
    shard.refresh_from_db()
    assert seer_run.id == original_run.id == shard.seer_run_id
    assert body == original_body


class AgenticTriageFixtures(Fixtures):
    """Shared agentic-triage test setup. Mixed into the test cases below so the
    project-eligibility and event-seeding logic lives in one place."""

    @pytest.fixture(autouse=True)
    def enable_agentic_triage(self) -> Iterator[None]:
        with (
            override_options({"seer.night_shift.enable": True}),
            with_feature("organizations:seer-night-shift"),
        ):
            yield

    def _make_eligible(
        self,
        project: Project,
        *,
        stopping_point: str = AutofixStoppingPoint.OPEN_PR.value,
        **tweak_overrides: object,
    ) -> Project:
        """Configure a project to pass every eligibility gate: automation on, a
        connected repo, a PR-producing stopping point, and tweaks enabled.
        Override stopping_point (or pass enabled=False) to exercise one gate."""
        project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.MEDIUM
        )
        project.update_option("sentry:seer_automated_run_stopping_point", stopping_point)
        repo = self.create_repo(project=project, provider="github", name=f"owner/{project.slug}")
        self.create_seer_project_repository(project=project, repository=repo)
        project.update_option("sentry:seer_nightshift_tweaks", {"enabled": True, **tweak_overrides})
        return project

    def _store_event_and_update_group(
        self,
        project: Project,
        fingerprint: object,
        *,
        timestamp: datetime | None = None,
        **group_attrs: object,
    ) -> Group:
        event = self.store_event(
            data={
                "fingerprint": [fingerprint],
                "timestamp": (timestamp or before_now(hours=1)).isoformat(),
                "environment": "production",
            },
            project_id=project.id,
        )
        assert event.group_id is not None
        Group.objects.filter(id=event.group_id).update(**group_attrs)
        return Group.objects.get(id=event.group_id)


@django_db_all
class TestBuildRunOptions(TestCase):
    """Precedence: manual_overrides > org overrides > defaults."""

    def test_defaults_only(self) -> None:
        with self.options({"seer.night_shift.issues_per_org": 8}):
            resolved = build_run_options(organization_id=self.organization.id)

        assert resolved["source"] == "cron"
        assert resolved["max_candidates"] == 8
        assert resolved["intelligence_level"] == "medium"
        assert resolved["reasoning_effort"] == "medium"

    def test_org_overrides_apply_over_defaults(self) -> None:
        with self.options(
            {
                "seer.night_shift.issues_per_org": 8,
                "seer.night_shift.org_tweaks": {str(self.organization.id): {"max_candidates": 15}},
            }
        ):
            resolved = build_run_options(organization_id=self.organization.id)

        assert resolved["max_candidates"] == 15
        # Unset org fields fall through to the global default.
        assert resolved["intelligence_level"] == "medium"
        assert resolved["reasoning_effort"] == "medium"

    def test_manual_overrides_win(self) -> None:
        with self.options(
            {"seer.night_shift.org_tweaks": {str(self.organization.id): {"max_candidates": 15}}}
        ):
            resolved = build_run_options(
                organization_id=self.organization.id,
                manual_overrides={"source": "manual", "max_candidates": 3},
            )

        assert resolved["source"] == "manual"
        assert resolved["max_candidates"] == 3


@pytest.mark.parametrize(
    "task,suffix",
    [
        (schedule_agentic_triage, "schedule_agentic_triage"),
        (run_agentic_triage_for_org, "run_agentic_triage_for_org"),
        (run_agentic_triage_execution, "run_agentic_triage_execution"),
    ],
)
def test_dispatch_keeps_names_known_to_old_workers(task: Task[..., Any], suffix: str) -> None:
    legacy_suffix = suffix.replace("agentic_triage", "night_shift")
    assert task.fullname == f"seer:sentry.tasks.seer.night_shift.{legacy_suffix}"
    assert seer_tasks.get(task.name) is task
    renamed = seer_tasks.get(f"sentry.tasks.seer.agentic_triage.{suffix}")
    assert unwrap(renamed) is unwrap(task)


class TestCurrentScheduleId:
    def test_resolves_most_recent_schedule_window(self) -> None:
        cron_expr = "0 10,22 * * *"
        assert [
            _current_schedule_id(datetime(2024, 7, 22, 22, 0, tzinfo=UTC), cron_expr),
            _current_schedule_id(datetime(2024, 7, 22, 22, 30, tzinfo=UTC), cron_expr),
            _current_schedule_id(datetime(2024, 7, 22, 23, 30, tzinfo=UTC), cron_expr),
            _current_schedule_id(datetime(2024, 7, 23, 1, 30, tzinfo=UTC), cron_expr),
            _current_schedule_id(datetime(2024, 7, 22, 9, 59, tzinfo=UTC), cron_expr),
            _current_schedule_id(datetime(2024, 7, 22, 10, 0, 5, tzinfo=UTC), cron_expr),
        ] == [
            "2024-07-22T22:00",
            "2024-07-22T22:00",
            "2024-07-22T22:00",
            "2024-07-22T22:00",
            "2024-07-21T22:00",
            "2024-07-22T10:00",
        ]

    def test_uses_configured_agentic_triage_schedule(self) -> None:
        schedule_entry = settings.TASKWORKER_SCHEDULES["seer-night-shift"]
        assert schedule_entry["task"] == "seer:sentry.tasks.seer.night_shift.schedule_night_shift"
        assert isinstance(schedule_entry["schedule"], crontab)
        assert _agentic_triage_cron_expr() == "0 10,22 * * *"
        entry = ScheduleEntry(
            key="seer-night-shift",
            task=schedule_agentic_triage,
            schedule=schedule_entry["schedule"],
        )
        assert entry.storage_key == (
            "seer-night-shift:seer:sentry.tasks.seer.night_shift.schedule_night_shift:0_10,22_*_*_*"
        )


@django_db_all
@override_settings(SENTRY_SELF_HOSTED=False)
class TestScheduleAgenticTriage(TestCase):
    def create_org_with_seer(self) -> Organization:
        """Create an org with a SeerProjectRepository so it survives the pre-filter."""
        org = self.create_organization()
        project = self.create_project(organization=org)
        repo = self.create_repo(project=project, provider="github", name=f"owner/{project.slug}")
        self.create_seer_project_repository(project=project, repository=repo)
        return org

    def test_eligible_orgs_empty_on_self_hosted(self) -> None:
        org = self.create_organization()
        with self.feature(
            {
                "organizations:seer-night-shift": [org.slug],
                "organizations:seat-based-seer-enabled": [org.slug],
            }
        ):
            assert _get_eligible_orgs_from_batch([org]) == [org]
            with override_settings(SENTRY_SELF_HOSTED=True):
                assert _get_eligible_orgs_from_batch([org]) == []

    def test_eligible_orgs_by_billing(self) -> None:
        seat_based = self.create_organization()
        token_billed = self.create_organization()
        free_cohort = self.create_organization()
        free_cohort.update_option("agentic-triage-free-cohort", True)
        no_seer = self.create_organization()
        all_orgs = [seat_based, token_billed, free_cohort, no_seer]

        with (
            self.options({"seer.night_shift.enable_for_legacy_orgs": False}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug for org in all_orgs],
                    "organizations:seat-based-seer-enabled": [seat_based.slug],
                    "organizations:token-billed-seer-enabled": [token_billed.slug],
                }
            ),
        ):
            assert _get_eligible_orgs_from_batch(all_orgs) == [
                seat_based,
                token_billed,
                free_cohort,
            ]

    def test_eligible_orgs_with_cohort_gating(self) -> None:
        legacy_cohort = self.create_organization()
        legacy_cohort.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "legacy")
        seat_cohort = self.create_organization()
        seat_cohort.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "seat")
        token_billed_without_cohort = self.create_organization()
        free_cohort = self.create_organization()
        free_cohort.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "free")
        free_cohort.update_option("agentic-triage-free-cohort", True)
        enterprise_seat = self.create_organization()
        enterprise_legacy = self.create_organization()
        all_orgs = [
            legacy_cohort,
            seat_cohort,
            token_billed_without_cohort,
            free_cohort,
            enterprise_seat,
            enterprise_legacy,
        ]
        token_billed = [legacy_cohort, seat_cohort, token_billed_without_cohort]

        with self.feature(
            {
                "organizations:seer-night-shift": [org.slug for org in all_orgs],
                "organizations:seer-agentic-triage-cohort-gating": [org.slug for org in all_orgs],
                "organizations:token-billed-seer-enabled": [org.slug for org in token_billed],
                "organizations:seat-based-seer-enabled": [enterprise_seat.slug],
            }
        ):
            with self.options({"seer.night_shift.enable_for_legacy_orgs": True}):
                assert _get_eligible_orgs_from_batch(all_orgs) == [
                    legacy_cohort,
                    seat_cohort,
                    free_cohort,
                    enterprise_seat,
                    enterprise_legacy,
                ]
            with self.options({"seer.night_shift.enable_for_legacy_orgs": False}):
                assert _get_eligible_orgs_from_batch(all_orgs) == [
                    legacy_cohort,
                    seat_cohort,
                    free_cohort,
                    enterprise_seat,
                ]

    def test_disabled_by_option(self) -> None:
        with (
            self.options({"seer.night_shift.enable": False}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_not_called()

    def test_dispatches_eligible_orgs(self) -> None:
        org = self.create_org_with_seer()

        with (
            freeze_time("2024-07-22 22:30:00Z"),
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
            patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_called_once()
            assert mock_worker.apply_async.call_args.kwargs["args"] == [org.id]
            assert mock_worker.apply_async.call_args.kwargs["kwargs"] == {
                "schedule_id": "2024-07-22T22:00"
            }
            assert mock_worker.apply_async.call_args.kwargs["headers"] == {
                "sentry-propagate-traces": False
            }
            log_extras = {
                call.args[0]: call.kwargs["extra"] for call in mock_logger.info.call_args_list
            }
            assert log_extras["night_shift.schedule_start"]["schedule_id"] == "2024-07-22T22:00"
            assert log_extras["night_shift.schedule_complete"]["schedule_id"] == "2024-07-22T22:00"

    def test_dispatches_with_run_options(self) -> None:
        org = self.create_org_with_seer()

        with (
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage(
                run_options={"source": "manual", "dry_run": True, "max_candidates": 3}
            )
            mock_worker.apply_async.assert_called_once()
            assert mock_worker.apply_async.call_args.kwargs["args"] == [org.id]
            assert mock_worker.apply_async.call_args.kwargs["kwargs"] == {
                "options": {"source": "manual", "dry_run": True, "max_candidates": 3},
            }

    def test_redelivery_dispatches_same_schedule_id(self) -> None:
        org = self.create_org_with_seer()

        with (
            freeze_time("2024-07-22 22:30:00Z"),
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            schedule_agentic_triage()

        assert [call.kwargs["kwargs"] for call in mock_worker.apply_async.call_args_list] == [
            {"schedule_id": "2024-07-22T22:00"},
            {"schedule_id": "2024-07-22T22:00"},
        ]

    def test_skips_orgs_without_seat_based_seer(self) -> None:
        org = self.create_org_with_seer()

        with (
            self.options(
                {
                    "seer.night_shift.enable": True,
                    "seer.night_shift.enable_for_legacy_orgs": False,
                }
            ),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    # seat-based-seer-enabled intentionally omitted
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_not_called()

    def test_dispatches_token_billed_orgs(self) -> None:
        org = self.create_org_with_seer()

        with (
            self.options(
                {
                    "seer.night_shift.enable": True,
                    "seer.night_shift.enable_for_legacy_orgs": False,
                }
            ),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:token-billed-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_called_once()
            assert mock_worker.apply_async.call_args.kwargs["args"] == [org.id]

    def test_dispatches_legacy_orgs_when_enabled(self) -> None:
        org = self.create_org_with_seer()

        with (
            self.options(
                {
                    "seer.night_shift.enable": True,
                    "seer.night_shift.enable_for_legacy_orgs": True,
                }
            ),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    # seat-based-seer-enabled intentionally omitted
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_called_once()
            assert mock_worker.apply_async.call_args.kwargs["args"] == [org.id]

    def test_skips_orgs_with_hidden_ai(self) -> None:
        org = self.create_org_with_seer()
        org.update_option("sentry:hide_ai_features", True)

        with (
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_not_called()

    def test_skips_orgs_with_code_generation_disabled(self) -> None:
        org = self.create_org_with_seer()
        org.update_option("sentry:enable_seer_coding", False)

        with (
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_not_called()

    def test_dispatches_free_cohort_orgs_without_seer_project_repository(self) -> None:
        org = self.create_organization()
        org.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "free")

        with (
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seer-agentic-triage-cohort-gating": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_called_once()
            assert mock_worker.apply_async.call_args.kwargs["args"] == [org.id]

    def test_skips_orgs_without_seer_project_repository(self) -> None:
        # Orgs that have never connected a Seer repo are pre-filtered before
        # the feature flag fanout — even if they happen to have all the flags.
        org = self.create_organization()

        with (
            self.options({"seer.night_shift.enable": True}),
            self.feature(
                {
                    "organizations:seer-night-shift": [org.slug],
                    "organizations:seat-based-seer-enabled": [org.slug],
                }
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_for_org"
            ) as mock_worker,
            patch(
                "sentry.tasks.seer.agentic_triage.cron.features.batch_has_for_organizations"
            ) as mock_batch_has,
        ):
            schedule_agentic_triage()
            mock_worker.apply_async.assert_not_called()
            mock_batch_has.assert_not_called()


@django_db_all
class TestGetEligibleProjects(AgenticTriageFixtures, TestCase):
    def test_filters_by_automation_and_repos(self) -> None:
        org = self.create_organization()

        # Eligible on every gate.
        eligible = self._make_eligible(self.create_project(organization=org))

        # Automation off (even with a connected repo), and never given a
        # stopping point (defaults to code_changes, not open_pr) — fails two
        # gates at once, so the resulting log call should list both reasons.
        off = self.create_project(organization=org)
        off.update_option("sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.OFF)
        off_repo = self.create_repo(project=off, provider="github", name="owner/off-repo")
        self.create_seer_project_repository(project=off, repository=off_repo)

        # No connected repo.
        self.create_project(organization=org)

        no_open_prs = self._make_eligible(self.create_project(organization=org))
        no_open_prs.update_option("sentry:seer_open_prs", False)

        with patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger:
            result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [eligible]
        assert result[0].tweaks.enabled is True

        off_extra = next(
            call.kwargs["extra"]
            for call in mock_logger.info.call_args_list
            if call.kwargs["extra"]["project_id"] == off.id
        )
        assert off_extra["reasons"] == ["automation_tuning_off", "not_pr_producing"]

    def test_carries_each_projects_connected_repos(self) -> None:
        org = self.create_organization()
        a = self._make_eligible(self.create_project(organization=org, slug="a"))
        b = self._make_eligible(self.create_project(organization=org, slug="b"))
        extra = self.create_repo(project=b, provider="github", name="owner/b-extra")
        self.create_seer_project_repository(project=b, repository=extra)

        result = _get_eligible_projects(org, "manual")

        repos_by_slug = {ep.project.slug: sorted(ep.connected_repos) for ep in result}
        assert repos_by_slug[a.slug] == ["owner/a"]
        assert repos_by_slug[b.slug] == ["owner/b", "owner/b-extra"]

    def test_carries_each_projects_automation_tuning(self) -> None:
        org = self.create_organization()
        low = self._make_eligible(self.create_project(organization=org, slug="low"))
        low.update_option("sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.LOW)
        always = self._make_eligible(self.create_project(organization=org, slug="always"))
        always.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.ALWAYS
        )

        result = _get_eligible_projects(org, "manual")

        tuning_by_slug = {ep.project.slug: ep.automation_tuning for ep in result}
        assert tuning_by_slug[low.slug] == AutofixAutomationTuningSettings.LOW
        assert tuning_by_slug[always.slug] == AutofixAutomationTuningSettings.ALWAYS

    def test_cron_filters_disabled_tweaks_manual_keeps_them(self) -> None:
        org = self.create_organization()
        for slug, enabled in (("on", True), ("off", False)):
            self._make_eligible(self.create_project(organization=org, slug=slug), enabled=enabled)

        cron_result = _get_eligible_projects(org, "cron")
        manual_result = _get_eligible_projects(org, "manual")

        assert [ep.project.slug for ep in cron_result] == ["on"]
        assert sorted(ep.project.slug for ep in manual_result) == ["off", "on"]

    def test_drops_projects_that_cannot_open_prs(self) -> None:
        org = self.create_organization()
        opens_pr = self._make_eligible(
            self.create_project(organization=org),
            stopping_point=AutofixStoppingPoint.OPEN_PR.value,
        )
        self._make_eligible(
            self.create_project(organization=org),
            stopping_point=AutofixStoppingPoint.CODE_CHANGES.value,
        )
        self._make_eligible(
            self.create_project(organization=org),
            stopping_point=AutofixStoppingPoint.ROOT_CAUSE.value,
        )

        result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [opens_pr]

    def test_cron_respects_org_allowed_project_slugs_manual_ignores(self) -> None:
        org = self.create_organization()
        for slug in ("keep", "drop"):
            self._make_eligible(self.create_project(organization=org, slug=slug))

        with self.options(
            {"seer.night_shift.org_tweaks": {str(org.id): {"allowed_project_slugs": ["keep"]}}}
        ):
            cron_result = _get_eligible_projects(org, "cron")
            manual_result = _get_eligible_projects(org, "manual")

        assert [ep.project.slug for ep in cron_result] == ["keep"]
        assert sorted(ep.project.slug for ep in manual_result) == ["drop", "keep"]

    def test_skips_project_missing_from_preferences_lookup(self) -> None:
        """project_map and preferences come from separate queries, so a
        project absent from the preferences result (e.g. deleted in the gap
        between the two queries) must be skipped, not raise a KeyError."""
        org = self.create_organization()
        present = self._make_eligible(self.create_project(organization=org))
        missing = self._make_eligible(self.create_project(organization=org))

        real_preferences = bulk_read_preferences_from_sentry_db(org.id, [present.id, missing.id])
        stale_preferences = {
            pid: pref for pid, pref in real_preferences.items() if pid != missing.id
        }

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.bulk_read_preferences_from_sentry_db",
            return_value=stale_preferences,
        ):
            result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [present]

    def test_filters_projects_at_autofix_rate_limit(self) -> None:
        """A project already at its autotriggered-autofix rate limit shouldn't
        be triaged — the eventual autofix trigger would be rate limited anyway."""
        org = self.create_organization()
        under_limit = self._make_eligible(self.create_project(organization=org, slug="under"))
        at_limit = self._make_eligible(self.create_project(organization=org, slug="at-limit"))

        def fake_rate_limited(project: Project) -> bool:
            return project.id == at_limit.id

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.is_seer_autotriggered_autofix_rate_limited",
                side_effect=fake_rate_limited,
            ),
            patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger,
        ):
            result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [under_limit]

        at_limit_extra = next(
            call.kwargs["extra"]
            for call in mock_logger.info.call_args_list
            if call.kwargs["extra"]["project_id"] == at_limit.id
        )
        assert at_limit_extra["reasons"] == ["autofix_rate_limited"]

    def test_seat_based_orgs_skip_the_rate_limit_check(self) -> None:
        org = self.create_organization()
        at_limit = self._make_eligible(self.create_project(organization=org))

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.is_seer_autotriggered_autofix_rate_limited",
                return_value=True,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.is_seer_seat_or_token_billed_enabled",
                return_value=True,
            ),
        ):
            result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [at_limit]

    def test_seat_based_orgs_get_no_automation_tuning(self) -> None:
        org = self.create_organization()
        project = self._make_eligible(self.create_project(organization=org))
        project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.LOW
        )

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.is_seer_seat_or_token_billed_enabled",
            return_value=True,
        ):
            result = _get_eligible_projects(org, "manual")

        assert result[0].automation_tuning is None

    def test_token_billed_orgs_are_not_legacy(self) -> None:
        org = self.create_organization()
        project = self._make_eligible(self.create_project(organization=org))
        project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.LOW
        )
        # Token-billed orgs use the project's linked repos.
        integration = self.create_integration(
            organization=org, provider="github", external_id="github:1"
        )
        linked_repo = self.create_repo(
            project=project,
            provider="integrations:github",
            integration_id=integration.id,
            external_id="1",
            name="owner/linked",
        )
        self.create_project_repository(project=project, repository=linked_repo)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.is_seer_autotriggered_autofix_rate_limited",
                return_value=True,
            ),
            self.feature("organizations:token-billed-seer-enabled"),
        ):
            result = _get_eligible_projects(org, "manual")

        assert [ep.project for ep in result] == [project]
        assert result[0].automation_tuning is None


@override_settings(SENTRY_SELF_HOSTED=False)
@django_db_all
class TestRunAgenticTriageForOrg(AgenticTriageFixtures, TestCase, SnubaTestCase):
    reset_snuba_data = False

    def test_skips_org_run_when_globally_disabled(self) -> None:
        org = self.create_organization()

        with self.options({"seer.night_shift.enable": False}):
            run_id = run_agentic_triage_for_org(org.id)

        assert run_id is None
        assert not SeerWorkflowRun.objects.filter(organization=org).exists()

    def test_skips_org_run_when_feature_disabled(self) -> None:
        org = self.create_organization()

        with self.feature({"organizations:seer-night-shift": False}):
            run_id = run_agentic_triage_for_org(org.id)

        assert run_id is None
        assert not SeerWorkflowRun.objects.filter(organization=org).exists()

    def test_nonexistent_org(self) -> None:
        with patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger:
            run_agentic_triage_for_org(999999999)
            mock_logger.info.assert_not_called()

    def test_incomplete_schedule_id_resumes_execution(self) -> None:
        org = self.create_organization()

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
        ) as mock_execute:
            first_run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")
            second_run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        assert first_run_id is not None
        assert first_run_id == second_run_id
        assert SeerWorkflowRun.objects.filter(organization=org).count() == 1
        assert SeerWorkflowRun.objects.get(id=first_run_id).trigger_key == "2024-07-22T22:00"
        assert mock_execute.call_count == 2

    def test_completed_schedule_id_returns_same_run_without_quota(self) -> None:
        org = self.create_organization()
        schedule_id = "2024-07-22T22:00"

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                side_effect=[True, False],
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execute,
        ):
            first_run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)
            assert first_run_id is not None
            _complete_run(SeerWorkflowRun.objects.get(id=first_run_id))
            second_run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        assert second_run_id == first_run_id
        assert SeerWorkflowRun.objects.filter(organization=org).count() == 1
        mock_execute.assert_called_once()

    def test_completed_run_ignores_stale_extras_update(self) -> None:
        org = self.create_organization()

        with patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"):
            run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        assert run_id is not None
        run = SeerWorkflowRun.objects.get(id=run_id)
        _record_run_error(run, SeerAgenticTriageRunErrorType.UNKNOWN, "transient failure")
        _complete_run(run)
        _update_run_extras(run, {"num_candidates": 1})

        run.refresh_from_db()
        assert run.extras.get("error_message") is None
        assert run.extras.get("error_type") is None
        assert "num_candidates" not in run.extras

    def test_extras_update_refreshes_run_instance(self) -> None:
        org = self.create_organization()

        with patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"):
            run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        assert run_id is not None
        run = SeerWorkflowRun.objects.get(id=run_id)
        _update_run_extras(run, {"num_candidates": 1})

        assert run.extras["num_candidates"] == 1

    def test_different_schedule_ids_create_separate_runs(self) -> None:
        org = self.create_organization()

        with patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"):
            run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")
            run_agentic_triage_for_org(org.id, schedule_id="2024-07-23T10:00")

        assert SeerWorkflowRun.objects.filter(organization=org).count() == 2

    def test_null_schedule_id_preserves_manual_semantics(self) -> None:
        org = self.create_organization()

        with patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"):
            run_agentic_triage_for_org(org.id)
            run_agentic_triage_for_org(org.id)

        assert (
            SeerWorkflowRun.objects.filter(organization=org, trigger_key__isnull=True).count() == 2
        )

    def test_no_eligible_projects(self) -> None:
        org = self.create_organization()
        self.create_project(organization=org)

        with (
            patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger,
        ):
            run_agentic_triage_for_org(org.id)
            info_events = [call.args[0] for call in mock_logger.info.call_args_list]
            assert "night_shift.no_eligible_projects" in info_events

        run = SeerWorkflowRun.objects.get(organization=org)
        assert run.extras.get("error_message") is None
        assert not SeerAgenticTriageRunResult.objects.filter(run=run).exists()

    def test_eligible_projects_error_resumes_same_schedule_run(self) -> None:
        org = self.create_organization()
        self.create_project(organization=org)
        schedule_id = "2024-07-22T22:00"

        with patch(
            "sentry.tasks.seer.agentic_triage.cron._get_eligible_projects",
            side_effect=RuntimeError("boom"),
        ):
            run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        run = SeerWorkflowRun.objects.get(organization=org)
        assert run.extras["error_message"] == "Failed to get eligible projects"
        assert (
            run.extras["error_type"] == SeerAgenticTriageRunErrorType.ELIGIBLE_PROJECTS_FAILED.value
        )
        assert run.date_completed is None

        run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        resumed_run = SeerWorkflowRun.objects.get(id=run.id)
        assert resumed_run.date_completed is not None
        assert resumed_run.extras.get("error_message") is None
        assert not SeerAgenticTriageRunResult.objects.filter(run=resumed_run).exists()

    def test_filters_recently_skipped_groups(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)

        skipped_group = self._store_event_and_update_group(
            project, "already-skipped", seer_fixability_score=0.9, times_seen=5
        )
        other_group = self._store_event_and_update_group(
            project, "fresh", seer_fixability_score=0.9, times_seen=5
        )

        mark_skipped(skipped_group.id)
        try:
            run_agentic_triage_for_org(org.id)
        finally:
            redis_clusters.get("default").delete(skip_cache_key(skipped_group.id))

        _, body = _dispatched_feature_body(org)
        candidate_ids = [c["group_id"] for c in body["payload"]["candidates"]]
        assert candidate_ids == [other_group.id]

    def test_no_seer_quota_does_not_create_run(self) -> None:
        org = self.create_organization()
        schedule_id = "2024-07-22T22:00"

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=False,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        assert run_id is None
        assert not SeerWorkflowRun.objects.filter(organization=org).exists()
        mock_execution.assert_not_called()

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=True,
            ),
            patch("sentry.tasks.seer.agentic_triage.cron._get_eligible_projects", return_value=[]),
        ):
            run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        assert run_id is not None
        assert SeerWorkflowRun.objects.filter(id=run_id, organization=org).exists()

    def test_no_seer_quota_does_not_resume_incomplete_run_without_executions(self) -> None:
        org = self.create_organization()
        schedule_id = "2024-07-22T22:00"

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                side_effect=[True, False],
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            first_run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)
            second_run_id = run_agentic_triage_for_org(org.id, schedule_id=schedule_id)

        assert first_run_id is not None
        assert second_run_id is None
        run = SeerWorkflowRun.objects.get(id=first_run_id)
        assert run.date_completed is None
        assert not run.executions.exists()
        assert SeerWorkflowRun.objects.filter(organization=org).count() == 1
        mock_execution.assert_called_once()

    def test_free_cohort_skips_quota_check(self) -> None:
        org = self.create_organization()

        with (
            patch("sentry.tasks.seer.agentic_triage.cron.is_free_cohort_org", return_value=True),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota"
            ) as mock_quota,
            patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"),
        ):
            run_id = run_agentic_triage_for_org(org.id)

        assert run_id is not None
        mock_quota.assert_not_called()

    def _create_prior_run(
        self, org: Organization, *, date_added: datetime, trigger_key: str | None
    ) -> None:
        run = SeerWorkflowRun.objects.create(
            organization=org,
            workflow_config=SeerWorkflowConfig.get_or_create_for_strategy(
                organization_id=org.id, strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE
            ),
            trigger_key=trigger_key,
        )
        SeerWorkflowRun.objects.filter(id=run.id).update(date_added=date_added)

    def test_token_billed_org_without_prior_runs_is_not_scheduled(self) -> None:
        org = self.create_organization()
        window_start = TOKEN_BILLING_CUTOFF - TOKEN_BILLING_PRIOR_RUN_WINDOW
        self._create_prior_run(
            org, date_added=window_start - timedelta(days=1), trigger_key="old-schedule"
        )
        self._create_prior_run(org, date_added=window_start + timedelta(days=1), trigger_key=None)
        self._create_prior_run(
            org, date_added=TOKEN_BILLING_CUTOFF + timedelta(days=1), trigger_key="after-cutoff"
        )

        with (
            self.feature("organizations:token-billed-seer-enabled"),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=True,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        assert run_id is None
        assert not SeerWorkflowRun.objects.filter(trigger_key="2024-07-22T22:00").exists()
        mock_execution.assert_not_called()

    def test_token_billed_org_with_prior_scheduled_run_keeps_running(self) -> None:
        org = self.create_organization()
        self._create_prior_run(
            org,
            date_added=TOKEN_BILLING_CUTOFF - timedelta(days=1),
            trigger_key="2024-07-21T22:00",
        )

        with (
            self.feature("organizations:token-billed-seer-enabled"),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=True,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        assert run_id is not None
        mock_execution.assert_called_once()

    def test_token_billed_manual_run_skips_prior_run_check(self) -> None:
        org = self.create_organization()

        with (
            self.feature("organizations:token-billed-seer-enabled"),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=True,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            run_id = run_agentic_triage_for_org(org.id, options={"source": "manual"})

        assert run_id is not None
        mock_execution.assert_called_once()

    def _run_scheduled(
        self, org: Organization, *, has_quota: bool = True
    ) -> tuple[int | None, Mock, Mock]:
        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=has_quota,
            ) as mock_quota,
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execution,
        ):
            run_id = run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")
        return run_id, mock_quota, mock_execution

    def test_cohort_gating_runs_token_billed_cohort_orgs_without_prior_runs(self) -> None:
        org = self.create_organization()
        org.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "seat")

        with self.feature(
            [
                "organizations:seer-agentic-triage-cohort-gating",
                "organizations:token-billed-seer-enabled",
            ]
        ):
            run_id, mock_quota, mock_execution = self._run_scheduled(org)

        assert run_id is not None
        mock_quota.assert_not_called()
        mock_execution.assert_called_once()

    def test_cohort_gating_skips_token_billed_orgs_without_cohort(self) -> None:
        org = self.create_organization()
        self._create_prior_run(
            org,
            date_added=TOKEN_BILLING_CUTOFF - timedelta(days=1),
            trigger_key="2024-07-21T22:00",
        )

        with self.feature(
            [
                "organizations:seer-agentic-triage-cohort-gating",
                "organizations:token-billed-seer-enabled",
            ]
        ):
            run_id, _, mock_execution = self._run_scheduled(org)

        assert run_id is None
        mock_execution.assert_not_called()

    def test_cohort_gating_keeps_quota_path_for_orgs_not_token_billed(self) -> None:
        org = self.create_organization()

        with self.feature("organizations:seer-agentic-triage-cohort-gating"):
            run_id, mock_quota, mock_execution = self._run_scheduled(org)

        assert run_id is not None
        mock_quota.assert_called_once()
        mock_execution.assert_called_once()

    def test_cohort_gating_runs_free_cohort_without_quota(self) -> None:
        org = self.create_organization()
        org.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "free")

        with self.feature("organizations:seer-agentic-triage-cohort-gating"):
            run_id, mock_quota, mock_execution = self._run_scheduled(org, has_quota=False)

        assert run_id is not None
        mock_quota.assert_not_called()
        mock_execution.assert_called_once()

    def test_cohort_gating_ignores_legacy_free_cohort_option(self) -> None:
        org = self.create_organization()
        org.update_option("agentic-triage-free-cohort", True)

        with self.feature("organizations:seer-agentic-triage-cohort-gating"):
            run_id, mock_quota, mock_execution = self._run_scheduled(org, has_quota=False)

        assert run_id is None
        mock_quota.assert_called_once()
        mock_execution.assert_not_called()

    def test_cohort_gating_shadow_records_disagreement(self) -> None:
        org = self.create_organization()
        org.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "legacy")

        with (
            self.feature("organizations:token-billed-seer-enabled"),
            patch("sentry.tasks.seer.agentic_triage.cron.sentry_sdk.metrics.count") as mock_count,
        ):
            run_id, _, mock_execution = self._run_scheduled(org)

        assert run_id is None
        mock_execution.assert_not_called()
        mock_count.assert_any_call(
            "night_shift.cohort_gating.shadow",
            1,
            attributes={"admitted": False, "admitted_by_cohort": True, "cohort": "legacy"},
        )

    def test_cohort_gating_shadow_not_recorded_for_manual_runs(self) -> None:
        org = self.create_organization()

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=True,
            ),
            patch("sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"),
            patch("sentry.tasks.seer.agentic_triage.cron.sentry_sdk.metrics.count") as mock_count,
        ):
            run_agentic_triage_for_org(org.id, options={"source": "manual"})

        assert not any(
            call.args[0] == "night_shift.cohort_gating.shadow" for call in mock_count.call_args_list
        )

    def test_max_candidates_defaults_to_global_option(self) -> None:
        org = self.create_organization()
        low = self.create_project(organization=org, slug="low")
        high = self.create_project(organization=org, slug="high")
        self._make_eligible(low, max_candidates=3)
        self._make_eligible(high, max_candidates=11)

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
            return_value=[],
        ) as mock_score:
            run_agentic_triage_for_org(org.id)

        mock_score.assert_called_once()
        assert mock_score.call_args.args[1] == 10

    def test_explicit_max_candidates_overrides_tweaks(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project, max_candidates=50)

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
            return_value=[],
        ) as mock_score:
            run_agentic_triage_for_org(org.id, options={"max_candidates": 7})

        mock_score.assert_called_once()
        assert mock_score.call_args.args[1] == 7

    def test_org_tweaks_override_global_default(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project, max_candidates=50)

        with (
            self.options({"seer.night_shift.org_tweaks": {str(org.id): {"max_candidates": 25}}}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=[],
            ) as mock_score,
        ):
            run_agentic_triage_for_org(org.id)

        mock_score.assert_called_once()
        assert mock_score.call_args.args[1] == 25

    def test_explicit_options_override_org_tweaks(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project, max_candidates=50)

        with (
            self.options({"seer.night_shift.org_tweaks": {str(org.id): {"max_candidates": 25}}}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=[],
            ) as mock_score,
        ):
            run_agentic_triage_for_org(org.id, options={"max_candidates": 7})

        mock_score.assert_called_once()
        assert mock_score.call_args.args[1] == 7

    def test_scheduler_skips_projects_with_tweaks_disabled(self) -> None:
        org = self.create_organization()
        enabled = self.create_project(organization=org, slug="on")
        disabled = self.create_project(organization=org, slug="off")
        self._make_eligible(enabled)
        self._make_eligible(disabled, enabled=False)

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
            return_value=[],
        ) as mock_score:
            run_agentic_triage_for_org(org.id)

        mock_score.assert_called_once()
        assert [p.id for p in mock_score.call_args.args[0]] == [enabled.id]


@override_settings(SENTRY_SELF_HOSTED=False)
@django_db_all
class TestRunAgenticTriageFeatureDelivery(AgenticTriageFixtures, TestCase, SnubaTestCase):
    """Coverage for the dispatch path, which hands triage off to Seer's
    feature-run endpoint. Seer pushes verdicts back via deliver_feature_result."""

    reset_snuba_data = False

    def _shard_group_ids(self, shard: SeerWorkflowRunExecution) -> list[int]:
        outbox = CellOutbox.objects.get(
            category=OutboxCategory.SEER_RUN_CREATE, object_identifier=shard.seer_run_id
        )
        assert outbox.payload is not None
        return [c["group_id"] for c in outbox.payload["body"]["payload"]["candidates"]]

    def test_chunking_preserves_order_across_even_shards(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        groups = [self.create_group(project=project) for _ in range(4)]
        scored = [ScoredCandidate(group=g, fixability=0.9) for g in groups]

        with (
            self.options({"seer.night_shift.shard_size": 2}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=scored,
            ),
        ):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        shards = list(SeerWorkflowRunExecution.objects.filter(run=run).order_by("id"))
        # 4 candidates @ size 2 -> two even shards, fixability order preserved.
        assert [self._shard_group_ids(s) for s in shards] == [
            [groups[0].id, groups[1].id],
            [groups[2].id, groups[3].id],
        ]

    def test_chunking_single_shard_when_size_exceeds_count(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        groups = [self.create_group(project=project) for _ in range(3)]
        scored = [ScoredCandidate(group=g, fixability=0.9) for g in groups]

        with (
            self.options({"seer.night_shift.shard_size": 10}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=scored,
            ),
        ):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        shards = list(SeerWorkflowRunExecution.objects.filter(run=run))
        assert len(shards) == 1
        assert self._shard_group_ids(shards[0]) == [g.id for g in groups]

    def test_non_positive_shard_size_clamps_to_one(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        groups = [self.create_group(project=project) for _ in range(3)]
        scored = [ScoredCandidate(group=g, fixability=0.9) for g in groups]

        with (
            self.options({"seer.night_shift.shard_size": 0}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=scored,
            ),
        ):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        shards = list(SeerWorkflowRunExecution.objects.filter(run=run))
        assert len(shards) == 3

    def test_dispatches_candidates_to_seer_feature(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)

        group = self._store_event_and_update_group(
            project, "fixable", seer_fixability_score=0.9, times_seen=5, priority=75
        )

        with patch("sentry.seer.agentic_triage.delivery.trigger_autofix_agent") as mock_autofix:
            run_agentic_triage_for_org(org.id)

        # Autofix is fired by Seer's pushed-back verdicts, not in-process.
        mock_autofix.assert_not_called()

        run = SeerWorkflowRun.objects.get(organization=org)
        shard = run.executions.get()

        seer_run, body = _dispatched_feature_body(org)
        assert seer_run.id == shard.seer_run_id
        assert seer_run.type == SeerRunType.FEATURE_RUN
        assert body["feature_id"] == "night_shift"
        assert [c["group_id"] for c in body["payload"]["candidates"]] == [group.id]
        assert body["payload"]["candidates"][0]["priority"] == "high"
        assert body["payload"]["candidates"][0]["connected_repos"] == [f"owner/{project.slug}"]

        outbox = CellOutbox.objects.get(
            category=OutboxCategory.SEER_RUN_CREATE, object_identifier=seer_run.id
        )
        assert outbox.payload is not None
        assert outbox.payload["viewer_context"] == {"organization_id": org.id}

        assert seer_run.mirror_status == SeerRunMirrorStatus.PENDING
        assert seer_run.seer_run_state_id is None
        assert run.extras.get("error_message") is None
        # Verdicts and autofix are Seer's responsibility now; no result rows here.
        assert not SeerAgenticTriageRunResult.objects.filter(run=run).exists()

    def test_payload_carries_automation_tuning_for_legacy_orgs(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        project.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.HIGH
        )
        self._store_event_and_update_group(project, "fixable", seer_fixability_score=0.9)

        run_agentic_triage_for_org(org.id)

        _, body = _dispatched_feature_body(org)
        assert body["payload"]["candidates"][0]["automation_tuning"] == "high"

    def test_payload_omits_automation_tuning_for_seat_based_orgs(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        self._store_event_and_update_group(project, "fixable", seer_fixability_score=0.9)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.is_seer_seat_or_token_billed_enabled",
                return_value=True,
            ),
        ):
            run_agentic_triage_for_org(org.id)

        _, body = _dispatched_feature_body(org)
        assert body["payload"]["candidates"][0]["automation_tuning"] is None

    def test_payload_carries_per_project_automation_tuning_within_one_org(self) -> None:
        org = self.create_organization()
        low = self._make_eligible(self.create_project(organization=org, slug="low"))
        low.update_option("sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.LOW)
        always = self._make_eligible(self.create_project(organization=org, slug="always"))
        always.update_option(
            "sentry:autofix_automation_tuning", AutofixAutomationTuningSettings.ALWAYS
        )
        low_group = self._store_event_and_update_group(
            low, "low-fixable", seer_fixability_score=0.9
        )
        always_group = self._store_event_and_update_group(
            always, "always-fixable", seer_fixability_score=0.9
        )

        run_agentic_triage_for_org(org.id)

        _, body = _dispatched_feature_body(org)
        tuning_by_group_id = {
            c["group_id"]: c["automation_tuning"] for c in body["payload"]["candidates"]
        }
        assert tuning_by_group_id[low_group.id] == "low"
        assert tuning_by_group_id[always_group.id] == "always"

    def test_allowed_project_slugs_gives_each_project_its_own_quota(self) -> None:
        org = self.create_organization()
        noisy = self._make_eligible(self.create_project(organization=org, slug="noisy"))
        quiet = self._make_eligible(self.create_project(organization=org, slug="quiet"))

        for i in range(3):
            self._store_event_and_update_group(
                noisy, f"noisy-{i}", seer_fixability_score=0.9, times_seen=5
            )
        quiet_issue = self._store_event_and_update_group(
            quiet, "quiet-issue", seer_fixability_score=0.5, times_seen=1
        )

        with (
            self.options(
                {
                    "seer.night_shift.org_tweaks": {
                        str(org.id): {
                            "max_candidates": 1,
                            "allowed_project_slugs": ["noisy", "quiet"],
                        }
                    }
                }
            ),
        ):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        shard = run.executions.get()
        candidate_group_ids = self._shard_group_ids(shard)

        # max_candidates=1 would only leave room for one of noisy's higher-scored
        # issues under the combined strategy; per-project quotas give quiet a
        # guaranteed slot too.
        assert len(candidate_group_ids) == 2
        assert quiet_issue.id in candidate_group_ids

    def test_shards_candidates_across_feature_runs(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)

        groups = [
            self._store_event_and_update_group(
                project, f"fixable-{i}", seer_fixability_score=0.9, times_seen=5 + i
            )
            for i in range(3)
        ]

        with self.options({"seer.night_shift.shard_size": 2}):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        # 3 candidates, shard size 2 -> 2 shards (2 + 1).
        shards = list(SeerWorkflowRunExecution.objects.filter(run=run).order_by("id"))
        assert len(shards) == 2
        assert SeerRun.objects.filter(organization=org, type=SeerRunType.FEATURE_RUN).count() == 2
        assert set(
            SeerRun.objects.filter(organization=org, type=SeerRunType.FEATURE_RUN).values_list(
                "referrer", flat=True
            )
        ) == {"night_shift"}

        shard_sizes = []
        dispatched_group_ids: list[int] = []
        for shard in shards:
            outbox = CellOutbox.objects.get(
                category=OutboxCategory.SEER_RUN_CREATE, object_identifier=shard.seer_run_id
            )
            assert outbox.payload is not None
            candidates = outbox.payload["body"]["payload"]["candidates"]
            shard_sizes.append(len(candidates))
            dispatched_group_ids.extend(c["group_id"] for c in candidates)

        assert sorted(shard_sizes) == [1, 2]
        assert sorted(dispatched_group_ids) == sorted(g.id for g in groups)
        assert run.extras.get("error_message") is None

    def test_partial_shard_failure_resumes_without_duplicate_runs(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        groups = [self.create_group(project=project) for _ in range(2)]
        scored = [ScoredCandidate(group=group, fixability=0.9) for group in groups]
        real_start_feature_run = SeerAgentClient.start_feature_run
        calls = 0

        def fail_second_dispatch(client: SeerAgentClient, *args: Any, **kwargs: Any) -> SeerRun:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("boom")
            return real_start_feature_run(client, *args, **kwargs)

        with (
            self.options({"seer.night_shift.shard_size": 1}),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
                return_value=scored,
            ) as mock_score,
            patch.object(
                SeerAgentClient,
                "start_feature_run",
                autospec=True,
                side_effect=fail_second_dispatch,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                side_effect=[True, False, False],
            ) as mock_quota,
        ):
            run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

            run = SeerWorkflowRun.objects.get(organization=org)
            assert run.date_completed is None
            assert run.executions.filter(seer_run__isnull=True).count() == 1
            assert (
                SeerRun.objects.filter(organization=org, type=SeerRunType.FEATURE_RUN).count() == 1
            )

            run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")
            resumed_run = SeerWorkflowRun.objects.get(id=run.id)
            assert resumed_run.date_completed is not None
            assert resumed_run.extras.get("error_message") is None
            assert resumed_run.executions.filter(seer_run__isnull=True).count() == 0
            assert (
                SeerRun.objects.filter(organization=org, type=SeerRunType.FEATURE_RUN).count() == 2
            )

            run_agentic_triage_for_org(org.id, schedule_id="2024-07-22T22:00")

        mock_score.assert_called_once()
        assert mock_quota.call_count == 3
        assert SeerRun.objects.filter(organization=org, type=SeerRunType.FEATURE_RUN).count() == 2

    def test_no_candidates_skips_dispatch(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)

        run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        assert not run.executions.exists()
        # No SeerRun for the org -> no outbox either (created in one transaction).
        assert not SeerRun.objects.filter(organization=org).exists()

    def test_no_seer_access_keeps_shard_plan_for_resume(self) -> None:
        org = self.create_organization()
        org.update_option("sentry:hide_ai_features", True)
        project = self.create_project(organization=org)
        self._make_eligible(project)
        self._store_event_and_update_group(
            project, "fixable", seer_fixability_score=0.9, times_seen=5
        )

        with patch("sentry.tasks.seer.agentic_triage.cron.logger") as mock_logger:
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        assert run.executions.filter(seer_run__isnull=True).count() == 1
        assert run.date_completed is None
        assert run.extras["error_message"] == "Organization does not have Seer access"
        assert run.extras["error_type"] == SeerAgenticTriageRunErrorType.NO_SEER_ACCESS.value
        assert not SeerRun.objects.filter(organization=org).exists()
        incomplete_log = next(
            call.kwargs["extra"]
            for call in mock_logger.info.call_args_list
            if call.args[0] == "night_shift.shard_dispatch_incomplete"
        )
        assert incomplete_log["reason"] == "no_seer_access"

    def test_dispatch_failure_records_error(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        self._store_event_and_update_group(
            project, "fixable", seer_fixability_score=0.9, times_seen=5
        )

        with (
            patch(
                "sentry.seer.agent.client.SeerAgentClient.start_feature_run",
                side_effect=RuntimeError("boom"),
            ),
        ):
            run_agentic_triage_for_org(org.id)

        run = SeerWorkflowRun.objects.get(organization=org)
        assert run.executions.filter(seer_run__isnull=True).count() == 1
        assert run.date_completed is None
        assert run.extras["error_message"] == "Failed to dispatch 1 of 1 triage shards"
        assert run.extras["error_type"] == SeerAgenticTriageRunErrorType.SHARD_DISPATCH_FAILED.value

    def test_outbox_drain_mirrors_run_against_seer(self) -> None:
        org = self.create_organization()
        project = self.create_project(organization=org)
        self._make_eligible(project)
        self._store_event_and_update_group(
            project, "fixable", seer_fixability_score=0.9, times_seen=5
        )

        run_agentic_triage_for_org(org.id)

        seer_run = SeerRun.objects.get(organization=org, type=SeerRunType.FEATURE_RUN)
        assert seer_run.mirror_status == SeerRunMirrorStatus.PENDING

        with patch(
            "sentry.receivers.outbox.cell.make_feature_run_request",
            return_value=Mock(status=200, json=Mock(return_value={"run_id": 4242})),
        ) as mock_request:
            with outbox_runner():
                pass

        mock_request.assert_called_once()
        sent_body = mock_request.call_args.args[0]
        assert sent_body["feature_id"] == "night_shift"
        assert sent_body["external_idempotency_key"] == str(seer_run.uuid)

        seer_run.refresh_from_db()
        assert seer_run.seer_run_state_id == 4242
        assert seer_run.mirror_status == SeerRunMirrorStatus.LIVE


@django_db_all
class TestRunAgenticTriageForOrgManualPath(AgenticTriageFixtures, TestCase):
    """Manual-path coverage for run_agentic_triage_for_org — invoked from the
    admin trigger with source="manual"."""

    def test_inactive_org_skipped(self) -> None:
        org = self.create_organization()
        org.update(status=OrganizationStatus.PENDING_DELETION)

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
        ) as mock_execute:
            run_agentic_triage_for_org(org.id, options={"source": "manual"})
            mock_execute.assert_not_called()
            mock_execute.apply_async.assert_not_called()

    def test_delegates_to_shared_pipeline(self) -> None:
        org = self.create_organization()

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution",
        ) as mock_execute:
            result = run_agentic_triage_for_org(
                org.id,
                options={"source": "manual", "dry_run": True, "max_candidates": 3},
            )

        mock_execute.assert_called_once()
        # Sync invocation passes run_id as the positional arg and options as a kwarg.
        run_id = mock_execute.call_args.args[0]
        assert result == run_id
        run = SeerWorkflowRun.objects.get(id=run_id)
        assert run.organization_id == org.id
        assert run.workflow_config is not None
        assert run.workflow_config.strategy == SeerWorkflowStrategy.AGENTIC_TRIAGE
        kwargs = mock_execute.call_args.kwargs
        assert kwargs["options"] == {
            "source": "manual",
            "max_candidates": 3,
            "dry_run": True,
            "single_run": False,
            "intelligence_level": "medium",
            "reasoning_effort": "medium",
            "extra_triage_instructions": "",
        }

    def test_enqueues_execution_when_requested(self) -> None:
        org = self.create_organization()

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
        ) as mock_execute:
            run_id = run_agentic_triage_for_org(
                org.id,
                options={"source": "manual"},
                execute_in_task=True,
            )

        assert run_id is not None
        run = SeerWorkflowRun.objects.get(id=run_id)
        mock_execute.assert_not_called()
        mock_execute.apply_async.assert_called_once_with(
            args=[run_id],
            kwargs={"options": run.extras["options"]},
        )

    def test_no_seer_quota_records_failed_run(self) -> None:
        org = self.create_organization()

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.cron.quotas.backend.check_seer_quota",
                return_value=False,
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.cron.run_agentic_triage_execution"
            ) as mock_execute,
        ):
            run_id = run_agentic_triage_for_org(org.id, options={"source": "manual"})

        assert run_id is not None
        run = SeerWorkflowRun.objects.get(id=run_id)
        assert run.extras["error_message"] == "No Seer quota available"
        assert run.extras["error_type"] == SeerAgenticTriageRunErrorType.NO_QUOTA.value
        mock_execute.assert_not_called()

    def test_extras_contain_options(self) -> None:
        org = self.create_organization()

        run_agentic_triage_for_org(
            org.id,
            options={"source": "manual", "dry_run": True, "max_candidates": 5},
        )

        run = SeerWorkflowRun.objects.get(organization=org)
        assert run.extras == {
            "options": {
                "source": "manual",
                "max_candidates": 5,
                "dry_run": True,
                "single_run": False,
                "intelligence_level": "medium",
                "reasoning_effort": "medium",
                "extra_triage_instructions": "",
            },
            "num_eligible_projects": 0,
        }

    def test_manual_runs_even_when_project_tweak_is_disabled(self) -> None:
        org = self.create_organization()
        project = self._make_eligible(self.create_project(organization=org), enabled=False)

        with patch(
            "sentry.tasks.seer.agentic_triage.cron.fixability_score_strategy",
            return_value=[],
        ) as mock_score:
            run_agentic_triage_for_org(org.id, options={"source": "manual"})

        mock_score.assert_called_once()
        assert [p.id for p in mock_score.call_args.args[0]] == [project.id]


@django_db_all
class TestFixabilityScoreStrategy(AgenticTriageFixtures, TestCase, SnubaTestCase):
    reset_snuba_data = False

    def test_ranks_scored_above_threshold_first_then_unscored(self) -> None:
        project = self.create_project()
        high = self._store_event_and_update_group(
            project, "high", seer_fixability_score=0.9, times_seen=5, priority=75
        )
        medium = self._store_event_and_update_group(
            project, "medium", seer_fixability_score=0.5, times_seen=50
        )
        self._store_event_and_update_group(
            project, "low", seer_fixability_score=0.2, times_seen=500
        )
        null = self._store_event_and_update_group(
            project, "null", seer_fixability_score=None, times_seen=100
        )

        result = fixability_score_strategy([project], max_candidates=10)

        result_ids = [c.group.id for c in result]

        assert result[0].group.id == high.id
        assert result[0].fixability == 0.9
        assert result[0].times_seen == 5
        assert medium.id in result_ids
        assert null.id in result_ids
        # Low-scored issue (below threshold) is excluded entirely
        assert len(result) == 3

    def test_requires_recent_occurrence(self) -> None:
        project = self.create_project()
        recent = self._store_event_and_update_group(
            project, "recent", timestamp=before_now(days=13)
        )
        self._store_event_and_update_group(
            project,
            "old",
            timestamp=before_now(days=15),
        )

        result = fixability_score_strategy([project], max_candidates=10)

        assert [candidate.group.id for candidate in result] == [recent.id]

    def test_includes_low_value_span_issues_in_search(self) -> None:
        project = self.create_project()
        error_group = self.create_group(project=project)
        lvs_group = self.create_group(project=project, type=LowValueSpanConfigurationType.type_id)

        with patch(
            "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
            return_value={},
        ):
            result = fixability_score_strategy([project], max_candidates=10)

        assert {c.group.id for c in result} == {error_group.id, lvs_group.id}

    def test_per_project_fetch_limit_scales_with_max_candidates(self) -> None:
        project = self.create_project()
        for _ in range(20):
            self.create_group(project=project)

        with patch(
            "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
            return_value={},
        ) as mock_factors:
            fixability_score_strategy_per_project([project], max_candidates=5)

        # fetch_limit = max_candidates * AGENTIC_TRIAGE_PER_PROJECT_FETCH_MULTIPLIER
        assert len(mock_factors.call_args.args[0]) == 15

    def test_per_project_fetch_limit_caps_at_global_fetch_limit(self) -> None:
        project = self.create_project()
        for _ in range(10):
            self.create_group(project=project)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.AGENTIC_TRIAGE_ISSUE_FETCH_LIMIT", 4
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
                return_value={},
            ) as mock_factors,
        ):
            fixability_score_strategy_per_project([project], max_candidates=40)

        assert len(mock_factors.call_args.args[0]) == 4

    def test_paginates_when_first_page_mostly_skipped(self) -> None:
        project = self.create_project()
        # Ordered by -last_seen: page1 fills the first page, page2 spills over.
        page1 = [
            self.create_group(project=project, last_seen=before_now(minutes=i + 2))
            for i in range(6)
        ]
        page2 = [self.create_group(project=project, last_seen=before_now(minutes=20))]
        for group in page1[1:]:
            mark_skipped(group.id)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
                return_value={},
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.recently_skipped",
                wraps=recently_skipped,
            ) as mock_skipped,
        ):
            # max_candidates=2 -> fetch_limit of 6 per page.
            result = fixability_score_strategy_per_project([project], max_candidates=2)

        # recently_skipped is called once per fetched page.
        assert mock_skipped.call_count == 2
        assert {c.group.id for c in result} == {page1[0].id, page2[0].id}

    def test_stops_paginating_once_a_page_worth_of_candidates(self) -> None:
        project = self.create_project()
        for _ in range(6):
            self.create_group(project=project)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
                return_value={},
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.recently_skipped",
                wraps=recently_skipped,
            ) as mock_skipped,
        ):
            result = fixability_score_strategy_per_project([project], max_candidates=2)

        assert mock_skipped.call_count == 1
        assert len(result) == 2

    def test_stops_at_a_page_of_non_skipped_even_when_all_dropped(self) -> None:
        # A full page of non-skipped candidates is enough to stop, even when the
        # fixability re-rank later drops every issue as below-threshold — we page
        # past skips, not past low fixability.
        project = self.create_project()
        for _ in range(6):
            self.create_group(project=project, seer_fixability_score=0.0)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
                return_value={},
            ),
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.recently_skipped",
                wraps=recently_skipped,
            ) as mock_skipped,
        ):
            result = fixability_score_strategy_per_project([project], max_candidates=2)

        assert mock_skipped.call_count == 1
        assert result == []

    def test_pagination_is_bounded(self) -> None:
        project = self.create_project()
        groups = [
            self.create_group(project=project)
            for _ in range(AGENTIC_TRIAGE_MAX_SEARCH_PAGES * 3 + 1)
        ]
        for group in groups:
            mark_skipped(group.id)

        with (
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.agentic_triage_snuba_factors",
                return_value={},
            ) as mock_factors,
            patch(
                "sentry.tasks.seer.agentic_triage.simple_triage.recently_skipped",
                wraps=recently_skipped,
            ) as mock_skipped,
        ):
            # max_candidates=1 -> fetch_limit of 3 per page.
            result = fixability_score_strategy_per_project([project], max_candidates=1)

        assert mock_skipped.call_count == AGENTIC_TRIAGE_MAX_SEARCH_PAGES
        assert result == []
        mock_factors.assert_not_called()


class TestAgenticTriageSnubaFactors(TestCase, SnubaTestCase):
    reset_snuba_data = False

    def _store_event(
        self, project: Project, fingerprint: str, environment: str, age: timedelta
    ) -> int:
        event = self.store_event(
            data={
                "fingerprint": [fingerprint],
                "timestamp": (timezone.now() - age).isoformat(),
                "environment": environment,
            },
            project_id=project.id,
        )
        assert event.group_id is not None
        return event.group_id

    def _event_counts(
        self, project: Project, group_ids: list[int], **kwargs: Any
    ) -> dict[int, float]:
        factors = agentic_triage_snuba_factors(
            group_ids,
            [project.id],
            project.organization_id,
            referrer=Referrer.SEER_AGENTIC_TRIAGE_FIXABILITY_SCORE_STRATEGY,
            **kwargs,
        )
        return {
            group_id: group_factors["event_count"] for group_id, group_factors in factors.items()
        }

    def test_environments_limit_the_events_counted(self) -> None:
        project = self.create_project()
        age = timedelta(hours=1)
        mixed = self._store_event(project, "mixed", "production", age)
        self._store_event(project, "mixed", "production", age)
        self._store_event(project, "mixed", "staging", age)
        staging_only = self._store_event(project, "staging-only", "staging", age)
        group_ids = [mixed, staging_only]

        assert self._event_counts(project, group_ids) == {mixed: 3, staging_only: 1}
        assert self._event_counts(project, group_ids, environments=[]) == {
            mixed: 3,
            staging_only: 1,
        }
        assert self._event_counts(project, group_ids, environments=["production"]) == {mixed: 2}
        assert self._event_counts(project, group_ids, environments=["production", "staging"]) == {
            mixed: 3,
            staging_only: 1,
        }

    def test_max_lookback_only_shortens_the_window(self) -> None:
        project = self.create_project()
        group_id = self._store_event(project, "issue", "production", timedelta(hours=1))
        self._store_event(project, "issue", "production", timedelta(hours=30))
        # Outside the default 2-day window.
        self._store_event(project, "issue", "production", timedelta(days=3))

        assert self._event_counts(project, [group_id]) == {group_id: 2}
        assert self._event_counts(project, [group_id], max_lookback=timedelta(hours=6)) == {
            group_id: 1
        }
        assert self._event_counts(project, [group_id], max_lookback=timedelta(days=30)) == {
            group_id: 2
        }


class TestTriageActionFromFixabilityScore:
    def test_bucket_boundaries(self) -> None:
        cases = [
            (0.0, TriageAction.SKIP),
            (0.39, TriageAction.SKIP),
            (0.40, TriageAction.ROOT_CAUSE_ONLY),
            (0.65, TriageAction.ROOT_CAUSE_ONLY),
            (0.66, TriageAction.AUTOFIX),
            (0.95, TriageAction.AUTOFIX),
        ]
        for score, expected in cases:
            assert TriageAction.from_fixability_score(score) == expected
