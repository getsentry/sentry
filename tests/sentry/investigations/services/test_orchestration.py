from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.constants import ObjectStatus
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.investigations.models import (
    InvestigationOrchestrationRun,
)
from sentry.investigations.services.breached_metrics import resolve_investigation_source
from sentry.investigations.services.orchestration import (
    AnomalyInput,
    agentic_breached_metric_source_key,
    create_agentic_breached_metric_investigation,
    create_agentic_manual_investigation,
    rebuild_orchestration_source,
    start_detector_investigation_workflow,
)
from sentry.issues.action_log import action_context_scope
from sentry.issues.action_log.types import (
    ActionSource,
    GroupActionActor,
    GroupActionType,
    GroupActorType,
    InvestigationStartedAction,
)
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookStatus
from sentry.notebooks.services.notebooks import NotebookValidationError
from sentry.service_accounts.models import ServiceAccountReplica
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import cell_silo_test
from sentry.viewer_context import Actor, ActorId, ActorType, get_viewer_context
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import DetectorPriorityLevel

ANOMALY_INPUT: AnomalyInput = {
    "type": "anomaly",
    "detectorId": 1,
    "projectIds": [1],
    "environment": None,
    "groupKey": "errors",
    "urgency": "high",
    "detectedAt": "2025-01-01T12:00:00+00:00",
    "evidence": {
        "signal": Signal.ERRORS,
        "change_type": ChangeType.SPIKE,
        "started_at": "2025-01-01T11:57:00",
        "metric": Metric.COUNT,
        "series": {"dataset": "errors", "aggregate": "count()", "query": ""},
    },
}


class BreachedMetricInvestigationTestCase(TestCase):
    """Starts a breached-metric investigation on a static metric monitor."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.feature("organizations:investigations"))
        group = self.create_group(project=self.project, type=MetricIssue.type_id)
        open_period = GroupOpenPeriod.objects.get(group=group, date_ended__isnull=True)
        ended_at = timezone.now() - timedelta(hours=1)
        open_period.update(date_started=ended_at - timedelta(hours=2), date_ended=ended_at)
        self.snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="level:error",
            aggregate="count()",
            time_window=timedelta(minutes=5),
            resolution=timedelta(minutes=1),
            environment=None,
        )
        subscription = create_snuba_subscription(
            project=self.project, subscription_type="incidents", snuba_query=self.snuba_query
        )
        condition_group = self.create_data_condition_group(organization=self.organization)
        self.create_data_condition(
            condition_group=condition_group,
            type=Condition.GREATER,
            comparison=500,
            condition_result=DetectorPriorityLevel.HIGH,
        )
        self.detector = self.create_detector(
            project=self.project,
            type=MetricIssue.slug,
            config={"detection_type": "static"},
            workflow_condition_group=condition_group,
        )
        self.create_data_source_detector(
            data_source=self.create_data_source(
                organization=self.organization,
                source_id=str(subscription.id),
                type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
            ),
            detector=self.detector,
        )
        self.create_detector_group(detector=self.detector, group=group)
        self.group = group
        self.open_period = open_period
        self.investigation, _ = self.launch()

    def launch(self) -> tuple[Notebook, bool]:
        return create_agentic_breached_metric_investigation(
            organization=self.organization,
            creator=ActorId(ActorType.USER, self.user.id),
            title=None,
            resolved_source=resolve_investigation_source(
                organization=self.organization,
                source={
                    "type": "metric_open_period",
                    "ref": {
                        "groupId": str(self.group.id),
                        "openPeriodId": str(self.open_period.id),
                    },
                },
                accessible_project_ids={self.project.id},
            ),
            project_ids=[self.project.id],
            filters={},
        )

    def started_source(self, investigation: Notebook) -> dict[str, Any]:
        return InvestigationOrchestrationRun.objects.get(investigation=investigation).source


def test_source_key_is_the_readable_open_period_ref() -> None:
    assert (
        agentic_breached_metric_source_key(
            {"type": "metric_open_period", "ref": {"groupId": "12", "openPeriodId": "34"}}
        )
        == "metric_open_period:12:34"
    )
    assert (
        agentic_breached_metric_source_key(
            {"type": "metric_open_period", "ref": {"groupId": 12, "openPeriodId": 34}}
        )
        == "metric_open_period:12:34"
    )


class AgenticBreachedMetricInvestigationTest(BreachedMetricInvestigationTestCase):
    def test_stores_the_readable_source_key(self) -> None:
        assert (
            self.investigation.source_key
            == f"metric_open_period:{self.group.id}:{self.open_period.id}"
        )
        assert self.investigation.source_revision == 1

    def test_reuses_the_active_notebook_for_the_same_source(self) -> None:
        investigation, created = self.launch()

        assert not created
        assert investigation.id == self.investigation.id

    def test_starts_a_new_revision_once_the_active_one_is_archived(self) -> None:
        self.investigation.update(status=NotebookStatus.ARCHIVED)

        investigation, created = self.launch()

        assert created
        assert investigation.source_key == self.investigation.source_key
        assert investigation.source_revision == 2


class InvestigationStartedActionTest(BreachedMetricInvestigationTestCase):
    def launch_from_the_issue(self, *, issue_links: bool = True) -> tuple[Notebook, bool]:
        with (
            self.feature(
                {
                    "organizations:investigations-issue-links": issue_links,
                    "projects:issue-action-log-write-to-db": True,
                }
            ),
            action_context_scope(ActionSource.WEB, GroupActionActor.user(self.user.id)),
            outbox_runner(),
        ):
            return self.launch()

    def started_entries(self) -> list[GroupActionLogEntry]:
        return list(
            GroupActionLogEntry.objects.filter(
                group_id=self.group.id, type=GroupActionType.INVESTIGATION_STARTED
            )
        )

    def test_records_a_new_investigation_on_the_issue(self) -> None:
        self.investigation.update(status=NotebookStatus.ARCHIVED)

        investigation, created = self.launch_from_the_issue()

        assert created
        [entry] = self.started_entries()
        assert entry.action == InvestigationStartedAction(notebook_id=investigation.id)
        assert entry.project_id == self.project.id
        assert entry.source == ActionSource.WEB
        assert (entry.actor_type, entry.actor_id) == (GroupActorType.USER, self.user.id)
        assert entry.idempotency_key == f"investigation_started:{investigation.id}"

    def test_reusing_the_active_investigation_records_nothing(self) -> None:
        _, created = self.launch_from_the_issue()

        assert not created
        assert self.started_entries() == []

    def test_flag_off_records_nothing(self) -> None:
        self.investigation.update(status=NotebookStatus.ARCHIVED)

        _, created = self.launch_from_the_issue(issue_links=False)

        assert created
        assert self.started_entries() == []


class RebuildOrchestrationSourceTest(BreachedMetricInvestigationTestCase):
    def test_matches_the_source_the_run_started_with(self) -> None:
        assert rebuild_orchestration_source(self.investigation) == self.started_source(
            self.investigation
        )

    def test_reads_the_monitor_as_it_is_now(self) -> None:
        self.snuba_query.update(time_window=900)

        rebuilt = rebuild_orchestration_source(self.investigation)

        assert rebuilt is not None
        started = self.started_source(self.investigation)
        monitor = {**started["monitor"], "timeWindowSeconds": 900}
        assert rebuilt["monitor"] == monitor
        assert rebuilt["seed"]["sentrySource"]["snapshot"]["monitor"] == monitor
        unchanged = set(started) - {"monitor", "seed"}
        assert {key: rebuilt[key] for key in unchanged} == {key: started[key] for key in unchanged}

    def test_is_none_once_the_monitor_is_gone(self) -> None:
        Detector.objects.filter(id=self.detector.id).update(status=ObjectStatus.PENDING_DELETION)

        assert rebuild_orchestration_source(self.investigation) is None

    def test_a_manual_source_is_rebuilt_from_the_investigation(self) -> None:
        investigation, run = create_agentic_manual_investigation(
            organization=self.organization,
            creator=ActorId(ActorType.USER, self.user.id),
            title=None,
            source={"type": "manual", "prompt": "Investigate latency"},
            project_ids=[self.project.id],
            filters={},
        )

        assert rebuild_orchestration_source(investigation) == run.source


@cell_silo_test
class ServiceAccountCreationTest(BreachedMetricInvestigationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.feature("organizations:service-accounts"))
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.creator = self.account_creator(id=910001, project_ids=[self.project.id])

    def account_creator(self, organization: Organization | None = None, **kwargs: Any) -> ActorId:
        with outbox_runner():
            account = self.create_service_account(
                organization=organization or self.organization, **kwargs
            )
        return ActorId(ActorType.SERVICE_ACCOUNT, account.id)

    @mock.patch("sentry.tasks.seer.investigation.dispatch_investigation_orchestration_create.delay")
    def test_account_creation_dispatches_with_saved_creator(self, dispatch: mock.Mock) -> None:
        with self.capture_on_commit_callbacks(execute=True):
            investigation, run = create_agentic_manual_investigation(
                organization=self.organization,
                creator=self.creator,
                title=None,
                source={"type": "manual"},
                project_ids=[self.project.id],
                filters={},
            )
        assert investigation.creator_actor == self.creator
        assert investigation.created_by_id is None
        assert run.investigation_id == investigation.id
        dispatch.assert_called_once_with(run.id)

    @mock.patch("sentry.tasks.seer.investigation.dispatch_investigation_orchestration_create.delay")
    def test_metric_reuse_preserves_creator_and_checks_current_access(
        self, dispatch: mock.Mock
    ) -> None:
        assert self.creator.id is not None
        source = resolve_investigation_source(
            organization=self.organization,
            source={"type": "metric_open_period", "ref": self.investigation.source["ref"]},
            accessible_project_ids={self.project.id},
        )
        arguments: dict[str, Any] = dict(
            organization=self.organization,
            title=None,
            resolved_source=source,
            project_ids=[self.project.id],
            filters={},
        )
        with self.feature("organizations:investigations"):
            for creator, error in (
                (ActorId(ActorType.USER, self.user.id), NotebookValidationError),
                (self.creator, PermissionDenied),
            ):
                with self.subTest(creator=creator), pytest.raises(error):
                    create_agentic_breached_metric_investigation(
                        creator=creator, **{**arguments, "project_ids": []}
                    )
            dispatch.assert_not_called()

            self.investigation.update(status=NotebookStatus.ARCHIVED)
            with self.capture_on_commit_callbacks(execute=True):
                investigation, created = create_agentic_breached_metric_investigation(
                    creator=self.creator, **arguments
                )
            assert created
            assert investigation.creator_actor == self.creator
            dispatch.assert_called_once_with(investigation.orchestration_run.id)

            reused, created = create_agentic_breached_metric_investigation(
                creator=self.creator, **arguments
            )
            assert not created
            assert reused.id == investigation.id

            reused, created = create_agentic_breached_metric_investigation(
                creator=ActorId(ActorType.USER, self.user.id), **arguments
            )
            assert not created
            assert reused.id == investigation.id
            assert reused.creator_actor == self.creator
            ServiceAccountReplica.objects.filter(service_account_id=self.creator.id).update(
                is_active=False
            )
            with pytest.raises(PermissionDenied):
                create_agentic_breached_metric_investigation(creator=self.creator, **arguments)
            dispatch.assert_called_once_with(investigation.orchestration_run.id)

    @mock.patch("sentry.tasks.seer.investigation.dispatch_investigation_orchestration_create.delay")
    def test_invalid_creators_and_access_have_no_side_effects(self, dispatch: mock.Mock) -> None:
        other_organization = self.create_organization()
        foreign_creator = self.account_creator(organization=other_organization)
        unprivileged_creator = self.account_creator(name="no-access", scope_list=["event:read"])
        inactive_project = self.create_project(
            organization=self.organization, status=ObjectStatus.PENDING_DELETION
        )
        unlinked_project = self.create_project(organization=self.organization)
        inactive_user = self.create_user(is_active=False)
        self.create_member(organization=self.organization, user=inactive_user)
        arguments: dict[str, Any] = dict(
            organization=self.organization,
            creator=self.creator,
            title=None,
            resolved_source=resolve_investigation_source(
                organization=self.organization,
                source={"type": "metric_open_period", "ref": self.investigation.source["ref"]},
                accessible_project_ids={self.project.id},
            ),
            project_ids=[self.project.id],
            filters={},
        )
        cases: list[tuple[dict[str, Any], type[Exception]]] = [
            ({"creator": ActorId(ActorType.SYSTEM, None)}, NotebookValidationError),
            ({"creator": ActorId(ActorType.USER, True)}, NotebookValidationError),
            ({"creator": foreign_creator}, PermissionDenied),
            ({"creator": unprivileged_creator}, PermissionDenied),
            ({"project_ids": [unlinked_project.id]}, PermissionDenied),
            ({"creator": ActorId(ActorType.USER, self.create_user().id)}, PermissionDenied),
            ({"creator": ActorId(ActorType.USER, inactive_user.id)}, PermissionDenied),
            ({"project_ids": [inactive_project.id]}, NotebookValidationError),
            (
                {
                    "creator": ActorId(ActorType.USER, self.user.id),
                    "project_ids": [inactive_project.id],
                },
                NotebookValidationError,
            ),
        ]
        before = (Notebook.objects.count(), InvestigationOrchestrationRun.objects.count())
        with self.feature("organizations:investigations"):
            for overrides, error in cases:
                with self.subTest(overrides=overrides), pytest.raises(error):
                    create_agentic_breached_metric_investigation(**{**arguments, **overrides})
            assert (
                Notebook.objects.count(),
                InvestigationOrchestrationRun.objects.count(),
            ) == before
            dispatch.assert_not_called()

    @mock.patch("sentry.tasks.seer.investigation.dispatch_investigation_orchestration_create.delay")
    def test_both_creators_require_feature_and_open_membership(self, dispatch: mock.Mock) -> None:
        before = (Notebook.objects.count(), InvestigationOrchestrationRun.objects.count())
        source = resolve_investigation_source(
            organization=self.organization,
            source={"type": "metric_open_period", "ref": self.investigation.source["ref"]},
            accessible_project_ids={self.project.id},
        )
        for enabled, open_membership in ((False, True), (True, False)):
            self.organization.flags.allow_joinleave = open_membership
            self.organization.save()
            with self.feature({"organizations:investigations": enabled}):
                for creator in (ActorId(ActorType.USER, self.user.id), self.creator):
                    with (
                        self.subTest(creator=creator, enabled=enabled),
                        pytest.raises(PermissionDenied),
                    ):
                        create_agentic_breached_metric_investigation(
                            organization=self.organization,
                            creator=creator,
                            title=None,
                            resolved_source=source,
                            project_ids=[self.project.id],
                            filters={},
                        )
        assert (
            Notebook.objects.count(),
            InvestigationOrchestrationRun.objects.count(),
        ) == before
        dispatch.assert_not_called()

    def start_workflow(self, status: int) -> bool:
        assert self.creator.id is not None

        def seer(*args: Any, **kwargs: Any) -> Response:
            viewer = get_viewer_context()
            assert viewer is not None
            assert viewer.actor == Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=self.creator.id)
            return Response({"detail": "Unknown workflow"}, status=status)

        with mock.patch(
            "sentry.investigations.services.orchestration.forward_workflow_request",
            side_effect=seer,
        ) as forward:
            started = start_detector_investigation_workflow(
                organization=self.organization,
                service_account_id=self.creator.id,
                project_ids=[self.project.id],
                workflow="anomaly_verification",
                input=ANOMALY_INPUT,
                request_id="trigger",
            )
        forward.assert_called_once_with(
            "POST",
            "/runs",
            operation="runs",
            data={
                "workflow": "anomaly_verification",
                "requestId": "trigger",
                "input": ANOMALY_INPUT,
            },
        )
        return started

    def test_detector_workflow_starts_as_the_service_account(self) -> None:
        assert self.start_workflow(200)

    def test_detector_workflow_seer_rejects(self) -> None:
        assert not self.start_workflow(404)

    def test_detector_workflow_retries_when_seer_fails(self) -> None:
        with pytest.raises(RuntimeError):
            self.start_workflow(502)

    def test_detector_workflow_needs_a_usable_service_account(self) -> None:
        other = self.account_creator(id=910002, name="no-projects", project_ids=[])
        assert other.id is not None
        with (
            mock.patch(
                "sentry.investigations.services.orchestration.forward_workflow_request"
            ) as forward,
            pytest.raises(PermissionDenied),
        ):
            start_detector_investigation_workflow(
                organization=self.organization,
                service_account_id=other.id,
                project_ids=[self.project.id],
                workflow="anomaly_verification",
                input=ANOMALY_INPUT,
                request_id="trigger",
            )
        forward.assert_not_called()
