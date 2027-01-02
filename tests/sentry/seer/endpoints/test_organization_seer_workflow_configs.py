from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.db import connections, router
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.response import Response

from sentry import audit_log
from sentry.auth.access import from_request
from sentry.constants import ObjectStatus
from sentry.db.models.fields.bounded import I64_MAX
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.integrations.slack.actions.form import SlackNotifyServiceForm
from sentry.integrations.slack.utils.channel import SlackChannelIdData
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.project import Project
from sentry.seer.endpoints.organization_seer_workflow_configs import (
    OrganizationSeerWorkflowConfigDetailsEndpoint,
    _with_no_access_monitor_ids,
    _with_no_access_project_ids,
    serialize_workflow_configs,
)
from sentry.seer.models.workflow import (
    MAX_WORKFLOW_CONFIGS_PER_ORG,
    SeerWorkflowConfig,
    SeerWorkflowConfigProject,
    SeerWorkflowRun,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.seer.workflows.base import (
    AllProjects,
    AutomationDefinition,
    ConfigUpdate,
    ConnectedMonitor,
    IssueTrigger,
    SeerServiceAccountGrant,
    SelectedMonitors,
    WorkflowUpdateError,
)
from sentry.seer.workflows.triggered import TriggeredDefinition
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.service_accounts.models import (
    ServiceAccount,
    ServiceAccountProject,
    ServiceAccountToken,
)
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers import parse_link_header
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import assume_test_silo_mode
from sentry.users.models.user import User
from sentry.utils import json
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context
from sentry.workflow_engine.models import Detector, DetectorWorkflow, Workflow

GRANT = SeerServiceAccountGrant(scopes=["event:read"])
PROMPT = {"prompt": "Check checkout latency"}


@override_settings(SENTRY_SELF_HOSTED=False)
@with_feature("organizations:seer-automations")
class OrganizationSeerWorkflowConfigsTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-workflow-configs"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_feature_disabled_does_not_seed_defaults(self) -> None:
        with self.feature({"organizations:seer-automations": False}):
            self.get_error_response(self.organization.slug, status_code=404)

        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_empty_organization_does_not_seed_defaults(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert 'rel="next"' in response.headers["Link"]
        assert response.data == {"configs": []}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_lists_config_whose_backing_workflow_was_deleted_as_disabled(self) -> None:
        config = self.create_config(enabled=True)
        Workflow.objects.filter(id=config.backing_workflow_id).delete()

        response = self.get_success_response(self.organization.slug)

        [item] = response.data["configs"]
        assert item["id"] == str(config.id)
        assert item["enabled"] is False
        assert "name" not in item

    def test_lists_cron_schedules(self) -> None:
        scheduled = self.create_config(
            extras={
                "trigger_settings": {
                    "cron_schedules": [
                        {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
                        {"crontab": "0 12 * * *", "timezone": None},
                        {"crontab": "0 18 * * 5"},
                    ]
                }
            }
        )
        unscheduled = self.create_config()

        response = self.get_success_response(self.organization.slug)

        cron_schedules = {item["id"]: item["cronSchedules"] for item in response.data["configs"]}
        assert cron_schedules[str(scheduled.id)] == [
            {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
            {"crontab": "0 12 * * *", "timezone": "UTC"},
            {"crontab": "0 18 * * 5", "timezone": "UTC"},
        ]
        assert cron_schedules[str(unscheduled.id)] is None

    @freeze_time("2024-03-09 12:00:00")
    def test_lists_next_fire_at_for_cron_schedules(self) -> None:
        scheduled = self.create_config(
            extras={
                "trigger_settings": {
                    "cron_schedules": [{"crontab": "0 9 * * *", "timezone": "America/New_York"}]
                }
            }
        )
        with SeerWorkflow(
            config_id=scheduled.id, organization_id=scheduled.organization_id
        ).update_config() as update:
            update.set_enabled(True)
        unscheduled = self.create_config()

        response = self.get_success_response(self.organization.slug)

        next_fires = {item["id"]: item["nextFireAt"] for item in response.data["configs"]}
        assert next_fires[str(unscheduled.id)] is None
        # 09:00 in New York is 14:00 UTC.
        assert next_fires[str(scheduled.id)] == datetime(2024, 3, 9, 14, 0, tzinfo=UTC)

    def test_lists_saved_configs_for_organization(self) -> None:
        project = self.create_project()
        config = self.create_config(
            enabled=False,
            version=4,
            filters={"environments": ["production"], "min_event_count": 10},
            output_policy={"review_mode": "manual"},
            extras={"seeded_default": "scheduled_investigation"},
        )
        Factories.create_seer_workflow_config_project(config, project)
        empty = self.create_config()
        Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE
        )
        Factories.create_seer_workflow_config(
            self.create_organization(owner=self.user),
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
        )

        response = self.get_success_response(self.organization.slug)

        assert [item["id"] for item in response.data["configs"]] == [str(config.id), str(empty.id)]
        assert response.data["configs"][0] == {
            "id": str(config.id),
            "strategy": "scheduled_investigation",
            "enabled": False,
            "version": 4,
            "projects": [project.id],
            "projectIds": [project.id],
            "monitorIds": [],
            "serviceAccount": None,
            "environments": ["production"],
            "filters": {"minEventCount": 10},
            "slackChannel": None,
            "outputPolicy": {"review_mode": "manual"},
            "seededDefault": "scheduled_investigation",
            "actionSettings": {},
            "cronSchedules": None,
            "triggers": None,
            "nextFireAt": None,
            "dateAdded": config.date_added,
            "dateUpdated": config.date_updated,
            "name": "Seer automation",
        }
        assert response.data["configs"][1]["projects"] == []

    def test_id_filter_is_scoped_and_applies_before_pagination(self) -> None:
        self.create_config()
        first = self.create_config()
        second = self.create_config()
        foreign = Factories.create_seer_workflow_config(
            self.create_organization(owner=self.user),
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
        )
        legacy = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE
        )
        response = self.get_success_response(
            self.organization.slug,
            id=[second.id, first.id, first.id, foreign.id, legacy.id, I64_MAX],
            per_page=1,
        )
        assert [config["id"] for config in response.data["configs"]] == [str(first.id)]
        next_url = next(
            url
            for url, link in parse_link_header(response.headers["Link"]).items()
            if link["rel"] == "next"
        )
        next_page = self.client.get(next_url)
        assert next_page.status_code == 200
        assert [config["id"] for config in next_page.data["configs"]] == [str(second.id)]
        assert (
            next(
                link
                for link in parse_link_header(next_page.headers["Link"]).values()
                if link["rel"] == "next"
            )["results"]
            == "false"
        )

        unavailable = self.get_success_response(
            self.organization.slug, id=[foreign.id, legacy.id, I64_MAX]
        )
        assert unavailable.data == {"configs": []}

    def test_invalid_config_ids(self) -> None:
        config = self.create_config()
        for invalid_id in ("invalid", "-1", str(I64_MAX + 1)):
            response = self.get_error_response(
                self.organization.slug, id=[config.id, invalid_id], status_code=400
            )
            assert "id" in response.data["detail"]

    def test_last_run_uses_each_configs_latest_invocation(self) -> None:
        config = self.create_config()
        other_config = self.create_config()
        empty_config = self.create_config()
        now = timezone.now()
        Factories.create_seer_workflow_run(
            self.organization, workflow_config=config, date_added=now - timedelta(days=2)
        )
        latest = Factories.create_seer_workflow_run(
            self.organization,
            workflow_config=config,
            date_added=now - timedelta(days=1),
            status=SeerWorkflowRunStatus.RUNNING,
        )
        other_run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=other_config, date_added=now
        )
        Factories.create_seer_workflow_run(
            self.create_organization(), workflow_config=config, date_added=now
        )

        response = self.get_success_response(self.organization.slug)
        assert {item["id"]: item.get("dateLastRun") for item in response.data["configs"]} == {
            str(config.id): latest.date_added,
            str(other_config.id): other_run.date_added,
            str(empty_config.id): None,
        }
        assert "dateLastRun" not in response.data["configs"][2]
        assert response.data["configs"][0]["lastRunStatus"] == "running"
        assert response.data["configs"][1]["lastRunStatus"] is None
        assert "lastRunStatus" not in response.data["configs"][2]

        assert (
            datetime.fromisoformat(json.loads(response.content)["configs"][0]["dateLastRun"])
            == latest.date_added
        )
        filtered = self.get_success_response(self.organization.slug, id=config.id)
        assert filtered.data["configs"] == [response.data["configs"][0]]

    def test_last_run_only_includes_visible_history(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        config = self.create_config()
        hidden_config = self.create_config()
        visible_run = Factories.create_seer_workflow_run(
            self.organization,
            workflow_config=config,
            date_added=timezone.now() - timedelta(hours=1),
            extras={"snapshot": {"project_ids": [accessible.id]}},
        )
        for project_ids in ([hidden.id], [accessible.id, hidden.id]):
            Factories.create_seer_workflow_run(
                self.organization,
                workflow_config=config,
                extras={"snapshot": {"project_ids": project_ids}},
            )
        Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        Factories.create_seer_workflow_run(
            self.organization,
            workflow_config=hidden_config,
            extras={"snapshot": {"project_ids": [hidden.id]}},
        )
        Factories.create_seer_workflow_config_project(config, hidden)
        self.login_as(member)

        response = self.get_success_response(self.organization.slug)
        assert response.data["configs"][0]["dateLastRun"] == visible_run.date_added
        assert response.data["configs"][0]["lastRunStatus"] == visible_run.status
        assert "dateLastRun" not in response.data["configs"][1]
        assert "lastRunStatus" not in response.data["configs"][1]

    def test_serialization_batches_database_reads(self) -> None:
        configs = [self.create_config() for _ in range(3)]
        runs = [
            Factories.create_seer_workflow_run(self.organization, workflow_config=config)
            for config in configs
        ]
        project_id = self.project.id
        using = router.db_for_read(SeerWorkflowConfig)
        with CaptureQueriesContext(connections[using]) as queries:
            result = serialize_workflow_configs(
                configs, accessible_project_ids=[project_id], has_global_access=True
            )

        assert len(queries) == 4
        assert [config["dateLastRun"] for config in result["configs"]] == [
            run.date_added for run in runs
        ]

    def test_scope_only_includes_accessible_active_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        inactive = self.create_project(teams=[team], status=ObjectStatus.PENDING_DELETION)
        foreign = self.create_project(organization=self.create_organization())
        selected = self.create_config()
        for project in (accessible, hidden, inactive, foreign):
            Factories.create_seer_workflow_config_project(selected, project)
        self.login_as(member)

        response = self.get_success_response(self.organization.slug)

        assert len(response.data["configs"]) == 1
        assert response.data["configs"][0]["projects"] == [accessible.id]

    def test_breached_metric_lists_connected_monitors_and_their_projects(self) -> None:
        first_project, second_project = self.create_project(), self.create_project()
        monitors = [
            self.create_detector(project=first_project, type=MetricIssue.slug),
            self.create_detector(project=first_project, type=MetricIssue.slug),
            self.create_detector(project=second_project, type=MetricIssue.slug),
        ]
        disabled = self.create_detector(project=self.create_project(), type=MetricIssue.slug)
        metric = SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            scope=SelectedMonitors((*(m.id for m in monitors), disabled.id)),
            service_account_grant=GRANT,
        )
        disabled.update(status=ObjectStatus.DISABLED)
        triage = self.create_config()

        response = self.get_success_response(self.organization.slug)

        configs = {item["id"]: item for item in response.data["configs"]}
        assert configs[str(metric.config_id)]["monitorIds"] == sorted(m.id for m in monitors)
        assert configs[str(metric.config_id)]["projects"] == sorted(
            [first_project.id, second_project.id]
        )
        assert configs[str(triage.id)]["monitorIds"] == []

    def test_project_filter_keeps_configs_covering_the_project(self) -> None:
        project, other_project = self.create_project(), self.create_project()
        selected = self.create_config()
        Factories.create_seer_workflow_config_project(selected, project)
        Factories.create_seer_workflow_config_project(selected, other_project)
        all_projects = self.create_config(filters={"all_projects": True})
        metric = SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            scope=SelectedMonitors(
                (self.create_detector(project=project, type=MetricIssue.slug).id,)
            ),
            service_account_grant=GRANT,
        )
        elsewhere = self.create_config()
        Factories.create_seer_workflow_config_project(elsewhere, other_project)
        self.create_config()

        response = self.get_success_response(self.organization.slug, project=[project.id])

        assert [item["id"] for item in response.data["configs"]] == [
            str(selected.id),
            str(all_projects.id),
            str(metric.config_id),
        ]
        assert response.data["configs"][0]["projects"] == [project.id, other_project.id]

    def test_filters_by_strategy_creator_and_name(self) -> None:
        mine = self.create_config()
        Workflow.objects.filter(id=mine.backing_workflow_id).update(
            name="Checkout digest", created_by_id=self.user.id
        )
        theirs = self.create_config()
        Workflow.objects.filter(id=theirs.backing_workflow_id).update(
            name="Checkout triage", created_by_id=self.create_user().id
        )
        metric = SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            scope=SelectedMonitors(
                (self.create_detector(project=self.project, type=MetricIssue.slug).id,)
            ),
            name="Checkout latency",
            created_by_id=self.user.id,
            service_account_grant=GRANT,
        )

        def listed(**params: Any) -> list[str]:
            response = self.get_success_response(self.organization.slug, **params)
            return [item["id"] for item in response.data["configs"]]

        assert listed(strategy=["breached_metric_investigation"]) == [str(metric.config_id)]
        assert listed(createdBy=[self.user.id]) == [str(mine.id), str(metric.config_id)]
        assert listed(query="checkout t") == [str(theirs.id)]
        assert listed(
            query="checkout", createdBy=[self.user.id], strategy=["scheduled_investigation"]
        ) == [str(mine.id)]
        self.get_error_response(self.organization.slug, createdBy=["nope"], status_code=400)

    def test_filters_by_last_run(self) -> None:
        recent, old, never = self.create_config(), self.create_config(), self.create_config()
        Factories.create_seer_workflow_run(self.organization, workflow_config=recent)
        old_run = Factories.create_seer_workflow_run(self.organization, workflow_config=old)
        SeerWorkflowRun.objects.filter(id=old_run.id).update(
            date_added=timezone.now() - timedelta(days=20)
        )

        def listed(last_run: str) -> list[str]:
            response = self.get_success_response(self.organization.slug, lastRun=last_run)
            return [item["id"] for item in response.data["configs"]]

        assert listed("24h") == [str(recent.id)]
        assert listed("30d") == [str(recent.id), str(old.id)]
        assert listed("never") == [str(never.id)]
        self.get_error_response(self.organization.slug, lastRun="soon", status_code=400)

    def test_breached_metric_hides_monitors_in_inaccessible_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_detector(
            project=self.create_project(teams=[team]), type=MetricIssue.slug
        )
        hidden = self.create_detector(
            project=self.create_project(teams=[self.create_team(organization=self.organization)]),
            type=MetricIssue.slug,
        )
        SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            scope=SelectedMonitors((accessible.id, hidden.id)),
            service_account_grant=GRANT,
        )
        self.login_as(member)

        response = self.get_success_response(self.organization.slug)

        assert len(response.data["configs"]) == 1
        assert response.data["configs"][0]["monitorIds"] == [accessible.id]
        assert response.data["configs"][0]["projects"] == [accessible.project_id]

    def create_config(self, **kwargs: Any) -> SeerWorkflowConfig:
        return Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION, **kwargs
        )


@override_settings(SENTRY_SELF_HOSTED=False)
@with_feature("organizations:seer-automations")
class OrganizationSeerWorkflowConfigDetailsTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-workflow-config-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_feature_disabled_returns_404(self) -> None:
        config = self.create_config()
        with self.feature({"organizations:seer-automations": False}):
            self.get_error_response(self.organization.slug, config.id, status_code=404)
            self.get_error_response(
                self.organization.slug,
                config.id,
                method="put",
                projectIds=[self.project.id],
                status_code=404,
            )

    @patch(
        "sentry.integrations.slack.utils.channel._get_channel_info",
        return_value={"channel": {"is_channel": True, "name": "ops"}},
    )
    def test_update_slack_destination(self, lookup: MagicMock) -> None:
        config = self.create_config()
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        args = (self.organization.slug, config.id)
        dest = {"integrationId": str(integration.id), "channelId": "C123"}
        saved = self.get_success_response(*args, method="put", slackChannel=dest)
        expected = {**dest, "channelName": "ops"}
        assert saved.data["slackChannel"] == expected
        round_trip = self.get_success_response(
            *args, method="put", slackChannel=saved.data["slackChannel"]
        )
        assert round_trip.data["slackChannel"] == expected
        self.get_error_response(
            *args, method="put", slackChannel={**dest, "channelName": "wrong"}, status_code=400
        )
        lookup.return_value = {"channel": {"is_im": True}}
        self.get_error_response(
            *args, method="put", slackChannel={**dest, "channelId": "D123"}, status_code=400
        )
        assert (
            self.get_success_response(*args, method="put", name="Renamed").data["slackChannel"]
            == expected
        )
        lookup.return_value = {"channel": {"is_channel": True, "name": "release-updates"}}
        updated = self.get_success_response(*args, method="put", slackChannel=dest)
        alerts_form = SlackNotifyServiceForm(
            {"workspace": integration.id, "input_channel_id": "C123"},
            integrations=[integration],
        )
        assert alerts_form.is_valid(), alerts_form.errors
        assert updated.data["slackChannel"] == {**dest, "channelName": "release-updates"}
        assert updated.data["slackChannel"]["channelName"] == alerts_form.cleaned_data["channel"]

        self.get_success_response(*args, method="put", slackChannel=None)
        assert self.get_success_response(*args).data["slackChannel"] is None

    @patch("sentry.integrations.slack.utils.channel.check_for_channel", return_value=None)
    @patch("sentry.integrations.slack.utils.channel.get_slack_user_list")
    @patch("sentry.integrations.slack.utils.channel._get_user_info")
    def test_slack_user_destination(
        self, user_info: MagicMock, list_users: MagicMock, channel_lookup: MagicMock
    ) -> None:
        config = self.create_config()
        integration = self.create_integration(
            self.organization,
            provider="slack",
            external_id="T123",
            metadata={"access_token": "test-token"},
        )
        args = (self.organization.slug, config.id)
        user = {"id": "U123", "name": "alex", "profile": {"display_name": "Alex Example"}}
        list_users.return_value = [[user]]
        user_info.return_value = {"user": user}
        for destination, alerts_input, label in (
            ({"channelName": "@alex"}, {"channel": "@alex"}, "@alex"),
            ({"channelName": "Alex Example"}, {"channel": "Alex Example"}, "@Alex Example"),
            ({"channelId": "U123"}, {"input_channel_id": "U123"}, "alex"),
            (
                {"channelId": "U123", "channelName": "@Alex Example"},
                {"input_channel_id": "U123", "channel": "@Alex Example"},
                "Alex Example",
            ),
        ):
            alerts_form = SlackNotifyServiceForm(
                {"workspace": integration.id, **alerts_input}, integrations=[integration]
            )
            assert alerts_form.is_valid(), alerts_form.errors
            response = self.get_success_response(
                *args, method="put", slackChannel={"integrationId": integration.id, **destination}
            )
            assert response.data["slackChannel"] == {
                "integrationId": str(integration.id),
                "channelId": "U123",
                "channelName": label,
            }
            assert label == alerts_form.cleaned_data["channel"]
        assert [call.args[1] for call in channel_lookup.call_args_list] == [
            "alex",
            "alex",
            "Alex Example",
            "Alex Example",
        ]
        user_info.assert_called_with(integration_id=integration.id, input_user_id="U123")
        self.get_error_response(
            *args,
            method="put",
            slackChannel={
                "integrationId": integration.id,
                "channelId": "U123",
                "channelName": "@someone-else",
            },
            status_code=400,
        )

    @patch(
        "sentry.integrations.slack.utils.channel.get_channel_id_with_timeout",
        return_value=SlackChannelIdData(prefix="@", channel_id=None, timed_out=True),
    )
    @patch("sentry.seer.endpoints.organization_seer_workflow_configs.get_slack_entity_info")
    def test_slack_name_lookup_timeout(self, entity_info: MagicMock, lookup: MagicMock) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        response = self.get_error_response(
            self.organization.slug,
            self.create_config().id,
            method="put",
            slackChannel={"integrationId": integration.id, "channelName": "@alex"},
            status_code=400,
        )
        assert response.data["slackChannel"] == [
            "Slack lookup timed out. Provide the channel or user ID.",
        ]
        lookup.assert_called_once()
        entity_info.assert_not_called()

    @patch(
        "sentry.integrations.slack.utils.channel._get_channel_info",
        return_value={"channel": {"is_channel": True, "name": "ops"}},
    )
    def test_rejects_invalid_slack_workspace(self, lookup: MagicMock) -> None:
        foreign = self.create_integration(
            self.create_organization(), provider="slack", external_id="T123"
        )
        disabled = self.create_integration(
            self.organization,
            provider="slack",
            external_id="T456",
            oi_params={"status": ObjectStatus.DISABLED},
        )
        github = self.create_integration(self.organization, provider="github", external_id="123")
        args = (self.organization.slug, self.create_config().id)
        for integration in (foreign, disabled, github):
            self.get_error_response(
                *args,
                method="put",
                slackChannel={"integrationId": integration.id, "channelId": "C123"},
                status_code=400,
            )
        lookup.assert_not_called()

    def test_get_matches_list_item(self) -> None:
        integration = self.create_integration(
            self.organization,
            provider="slack",
            external_id="T123",
            oi_params={"status": ObjectStatus.DISABLED},
        )
        config = self.create_config(
            extras={
                "slack_destination": {
                    "integration_id": integration.id,
                    "channel_id": "G123",
                    "channel_name": "#ops",
                },
            },
        )
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(self.organization.slug, config.id)
        assert response.data["slackChannel"] == {
            "integrationId": str(integration.id),
            "channelId": "G123",
            "channelName": "#ops",
        }

        listed = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/",
            {"id": config.id},
        )
        assert response.data == listed.data["configs"][0]
        assert response.data["projects"] == [self.project.id]

    def test_get_includes_cron_schedules(self) -> None:
        scheduled = self.create_config(
            extras={
                "trigger_settings": {
                    "cron_schedules": [
                        {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
                        {"crontab": "0 12 * * *", "timezone": None},
                        {"crontab": "0 18 * * 5"},
                    ]
                }
            }
        )
        unscheduled = self.create_config()

        response = self.get_success_response(self.organization.slug, scheduled.id)
        assert response.data["cronSchedules"] == [
            {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
            {"crontab": "0 12 * * *", "timezone": "UTC"},
            {"crontab": "0 18 * * 5", "timezone": "UTC"},
        ]

        response = self.get_success_response(self.organization.slug, unscheduled.id)
        assert response.data["cronSchedules"] is None

    @freeze_time("2024-03-09 12:00:00")
    def test_get_includes_next_fire_at_for_cron_schedules(self) -> None:
        config = self.create_config(
            extras={
                "trigger_settings": {
                    "cron_schedules": [{"crontab": "0 9 * * *", "timezone": "America/New_York"}]
                }
            }
        )
        with SeerWorkflow(
            config_id=config.id, organization_id=config.organization_id
        ).update_config() as update:
            update.set_enabled(True)

        response = self.get_success_response(self.organization.slug, config.id)

        # 09:00 in New York is 14:00 UTC.
        assert response.data["nextFireAt"] == datetime(2024, 3, 9, 14, 0, tzinfo=UTC)

    def test_put_replaces_cron_schedules(self) -> None:
        config = self.create_config(
            extras={
                "trigger_settings": {
                    "cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]
                }
            }
        )
        Factories.create_seer_workflow_config_project(config, self.project)
        cron_schedules = [
            {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
            {"crontab": "30 18 * * 5", "timezone": "Asia/Tokyo"},
        ]

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", cronSchedules=cron_schedules
        )

        assert response.data["cronSchedules"] == cron_schedules
        assert response.data["version"] == 2
        config.refresh_from_db()
        assert config.version == 2
        assert config.extras["trigger_settings"] == {"cron_schedules": cron_schedules}

    def test_member_can_put_unchanged_cron_schedules_with_partial_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        cron_schedules = [{"crontab": "0 10 * * *", "timezone": "UTC"}]
        config = self.create_config(extras={"trigger_settings": {"cron_schedules": cron_schedules}})
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        self.login_as(member)

        # Resending the stored cron schedules is not a change, so it needs no extra access.
        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=cron_schedules,
            name="After",
        )

        assert response.data["name"] == "After"
        assert response.data["cronSchedules"] == cron_schedules

    def test_member_can_put_only_unchanged_action_settings_with_partial_project_access(
        self,
    ) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        config = self.create_config()
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        action_settings = {"prompt": "Check checkout latency"}
        workflow = SeerWorkflow(config_id=config.id, organization_id=config.organization_id)
        with workflow.update_config() as update:
            update.set_action_settings(action_settings)
        self.login_as(member)

        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            actionSettings=action_settings,
            name="After",
        )

        assert response.data["name"] == "After"
        assert response.data["actionSettings"] == action_settings

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            actionSettings={"prompt": "Check signup latency"},
            status_code=403,
        )
        assert workflow.action_settings == action_settings

    def test_member_cannot_put_cron_schedules_with_partial_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        cron_schedules = [{"crontab": "0 10 * * *", "timezone": "UTC"}]
        config = self.create_config(extras={"trigger_settings": {"cron_schedules": cron_schedules}})
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[{"crontab": "0 9 * * 1-5", "timezone": "America/New_York"}],
            status_code=403,
        )

        config.refresh_from_db()
        assert config.version == 1
        assert config.extras["trigger_settings"] == {"cron_schedules": cron_schedules}

    def test_get_includes_created_by(self) -> None:
        config = self.create_config()
        config.update(backing_workflow=self.create_workflow(created_by_id=self.user.id))

        response = self.get_success_response(self.organization.slug, config.id)

        assert response.data["createdBy"] == str(self.user.id)

    def test_unavailable_config_returns_404(self) -> None:
        legacy = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE
        )
        foreign = Factories.create_seer_workflow_config(
            self.create_organization(owner=self.user),
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
        )
        for config_id in (legacy.id, foreign.id, I64_MAX):
            self.get_error_response(self.organization.slug, config_id, status_code=404)
            self.get_error_response(
                self.organization.slug,
                config_id,
                method="put",
                projectIds=[self.project.id],
                status_code=404,
            )

    def test_invalid_id_returns_400(self) -> None:
        self.get_error_response(self.organization.slug, "invalid", status_code=400)
        self.get_error_response(
            self.organization.slug,
            "invalid",
            method="put",
            projectIds=[self.project.id],
            status_code=400,
        )

    def test_put_replaces_projects(self) -> None:
        kept = self.create_project()
        removed = self.create_project()
        added = self.create_project()
        config = self.create_config(version=3)
        for project in (kept, removed):
            Factories.create_seer_workflow_config_project(config, project)

        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            projectIds=[kept.id, added.id, added.id],
        )

        assert sorted(response.data["projects"]) == sorted([kept.id, added.id])
        assert response.data["version"] == 4
        assert self.selected_project_ids(config) == sorted([kept.id, added.id])

    def test_put_empty_list_clears_projects(self) -> None:
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[]
        )

        assert response.data["projects"] == []
        assert self.selected_project_ids(config) == []

    def test_put_replaces_environments(self) -> None:
        config = self.create_config(version=3)
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", environments=["production"]
        )

        assert response.data["environments"] == ["production"]
        assert response.data["projects"] == [self.project.id]
        assert response.data["version"] == 4
        config.refresh_from_db()
        assert config.filters["environments"] == ["production"]

        # An empty list selects all environments.
        response = self.get_success_response(
            self.organization.slug, config.id, method="put", environments=[]
        )

        assert response.data["environments"] == []
        config.refresh_from_db()
        assert config.filters["environments"] == []

    def test_put_replaces_prompt(self) -> None:
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            actionSettings={"prompt": "Check checkout latency"},
        )

        assert response.data["actionSettings"] == {"prompt": "Check checkout latency"}
        workflow = SeerWorkflow(config_id=config.id, organization_id=config.organization_id)
        assert workflow.action_settings == response.data["actionSettings"]

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            actionSettings={"prompt": "Check checkout latency", "skill": "agentic_triage"},
            status_code=400,
        )

    def test_put_sets_updated_by(self) -> None:
        config = self.create_config()
        config.update(
            backing_workflow=self.create_workflow(created_by_id=self.user.id, enabled=False)
        )
        updater = self.create_user()
        self.create_member(organization=self.organization, user=updater, role="owner")
        self.login_as(updater)
        version = config.version

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", enabled=True
        )

        assert response.data["createdBy"] == str(self.user.id)
        assert response.data["updatedBy"] == str(updater.id)
        # Recording the updater is part of the same save, so the version bumps once.
        assert response.data["version"] == version + 1
        config.refresh_from_db()
        assert config.extras == {"updated_by": updater.id}

    def test_put_by_another_user_replaces_updated_by(self) -> None:
        config = self.create_config()
        self.get_success_response(self.organization.slug, config.id, method="put", enabled=True)
        other = self.create_user()
        self.create_member(organization=self.organization, user=other, role="owner")
        self.login_as(other)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", enabled=False
        )

        assert response.data["updatedBy"] == str(other.id)
        config.refresh_from_db()
        assert config.extras == {"updated_by": other.id}

    @patch(
        "sentry.seer.endpoints.organization_seer_workflow_configs.acting_user_id",
        return_value=None,
    )
    def test_put_by_non_user_sets_updated_by_bot(self, _: MagicMock) -> None:
        config = self.create_config()

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", enabled=True
        )

        assert response.data["updatedBy"] == "bot"
        config.refresh_from_db()
        assert config.extras == {"updated_by": "bot"}

    def test_put_without_changes_keeps_version(self) -> None:
        config = self.create_config(version=3)
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[self.project.id]
        )
        assert response.data["version"] == 3
        assert self.selected_project_ids(config) == [self.project.id]
        assert "updatedBy" not in response.data

    def test_put_nonexistent_projects_return_403(self) -> None:
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, self.project)
        foreign = self.create_project(organization=self.create_organization())
        for project_id in (self.nonexistent_project_id(), foreign.id):
            self.get_error_response(
                self.organization.slug,
                config.id,
                method="put",
                projectIds=[self.project.id, project_id],
                status_code=403,
            )
        assert self.selected_project_ids(config) == [self.project.id]

    def test_put_unavailable_projects_return_403(self) -> None:
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, self.project)
        inactive = self.create_project(status=ObjectStatus.PENDING_DELETION)
        foreign = self.create_project(organization=self.create_organization())
        for project in (inactive, foreign):
            self.get_error_response(
                self.organization.slug,
                config.id,
                method="put",
                projectIds=[project.id],
                status_code=403,
            )
        assert self.selected_project_ids(config) == [self.project.id]

    def test_member_cannot_narrow_or_enable_all_projects_config(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=False)
        config = self.create_config(filters={"all_projects": True})
        self.login_as(member)

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            projectIds=[accessible.id],
            status_code=403,
        )

        assert response.data["detail"] == (
            "You do not have permission to narrow this config's project scope"
        )

        response = self.get_error_response(
            self.organization.slug, config.id, method="put", enabled=True, status_code=403
        )

        assert response.data["detail"] == "Requesting all projects requires global access"
        config.refresh_from_db()
        assert config.filters["all_projects"] is True
        assert AutomationDefinition.is_enabled(config) is False
        assert self.selected_project_ids(config) == []

    def test_triggered_all_projects_is_the_all_projects_monitor(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=False)
        monitor = self.create_all_projects_detector(organization=self.organization)
        config = SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.TRIGGERED_INVESTIGATION,
            scope=TriggeredDefinition().scope(
                self.organization.id, project_ids=[-1], monitor_ids=()
            ),
            action_settings=PROMPT,
            triggers=[IssueTrigger.ISSUE_CREATED],
            service_account_grant=GRANT,
        ).get_config()
        connection = DetectorWorkflow.objects.get(workflow_id=config.backing_workflow_id)
        assert connection.detector_id == monitor.id
        assert config.filters["all_projects"] is True
        self.login_as(member)

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            projectIds=[accessible.id],
            status_code=403,
        )

        assert response.data["detail"] == (
            "You do not have permission to narrow this config's project scope"
        )
        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            monitorIds=[connection.detector_id],
            status_code=400,
        )
        assert DetectorWorkflow.objects.get(workflow_id=config.backing_workflow_id) == connection

    def test_member_cannot_put_all_projects(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=False)
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, accessible)
        self.login_as(member)

        response = self.get_error_response(
            self.organization.slug, config.id, method="put", projectIds=[-1], status_code=403
        )

        assert response.data["detail"] == "Requesting all projects requires global access"

        config.refresh_from_db()
        assert config.filters.get("all_projects", False) is False
        assert self.selected_project_ids(config) == [accessible.id]

    def test_global_access_can_narrow_all_projects_config(self) -> None:
        config = self.create_config(filters={"all_projects": True})

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[self.project.id]
        )

        assert response.data["projects"] == [self.project.id]
        config.refresh_from_db()
        assert config.filters["all_projects"] is False
        assert self.selected_project_ids(config) == [self.project.id]

    def test_global_access_can_put_all_projects(self) -> None:
        config = self.create_config(version=3)
        Factories.create_seer_workflow_config_project(config, self.project)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[-1]
        )

        assert response.data["projects"] == [-1]
        assert response.data["version"] == 4
        config.refresh_from_db()
        assert config.filters["all_projects"] is True
        assert self.selected_project_ids(config) == []

    def test_open_membership_member_can_put_all_projects(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=True)
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, accessible)
        self.login_as(member)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[-1]
        )

        assert response.data["projects"] == [-1]
        config.refresh_from_db()
        assert config.filters["all_projects"] is True
        assert self.selected_project_ids(config) == []

    def test_member_put_keeps_inaccessible_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        other_accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        config = self.create_config()
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            projectIds=[hidden.id],
            status_code=403,
        )

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", projectIds=[other_accessible.id]
        )

        assert response.data["projects"] == [other_accessible.id]
        assert self.selected_project_ids(config) == sorted([other_accessible.id, hidden.id])

    def test_member_cannot_put_environments_with_partial_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        config = self.create_config(filters={"environments": ["production"]})
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            environments=["staging"],
            status_code=403,
        )

        config.refresh_from_db()
        assert config.filters["environments"] == ["production"]
        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            slackChannel=None,
            status_code=403,
        )

    def test_member_can_put_unchanged_environments_with_partial_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        config = self.create_config(version=3, filters={"environments": ["production"]})
        for project in (accessible, hidden):
            Factories.create_seer_workflow_config_project(config, project)
        self.login_as(member)

        # Resending the stored environments is not a change, so it needs no extra access.
        response = self.get_success_response(
            self.organization.slug, config.id, method="put", environments=["production"]
        )

        assert response.data["version"] == 3

        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            environments=["production"],
            name="After",
        )

        assert response.data["name"] == "After"
        assert response.data["environments"] == ["production"]

        self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            environments=["staging"],
            status_code=403,
        )

        config.refresh_from_db()
        assert config.filters["environments"] == ["production"]

    def test_put_breached_metric_member_keeps_inaccessible_monitors(self) -> None:
        member, accessible_project = self.create_member_with_project(open_membership=False)
        accessible = self.create_metric_monitor(accessible_project)
        other_accessible = self.create_metric_monitor(accessible_project)
        hidden = self.create_metric_monitor(
            self.create_project(teams=[self.create_team(organization=self.organization)])
        )
        workflow = self.create_metric_workflow(monitor_ids=[accessible.id, hidden.id])
        self.login_as(member)

        response = self.get_success_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            monitorIds=[other_accessible.id],
        )

        assert response.data["monitorIds"] == [other_accessible.id]
        assert response.data["projects"] == [accessible_project.id]
        assert self.connected_monitor_ids(workflow) == {other_accessible.id, hidden.id}

    def test_put_enables_and_pauses_metric_investigations(self) -> None:
        monitor = self.create_metric_monitor(self.project)
        workflow = self.create_metric_workflow(monitor_ids=[monitor.id])
        backing_workflow = Workflow.objects.filter(id=workflow.get_config().backing_workflow_id)
        assert not backing_workflow.get().enabled

        response = self.get_success_response(
            self.organization.slug, workflow.config_id, method="put", enabled=True
        )
        assert response.data["enabled"] is True
        assert workflow.matches_scope(self.project.id)
        assert backing_workflow.get().enabled
        version = response.data["version"]

        repeated = self.get_success_response(
            self.organization.slug, workflow.config_id, method="put", enabled=True
        )
        assert repeated.data["version"] == version

        response = self.get_success_response(
            self.organization.slug, workflow.config_id, method="put", enabled=False
        )
        assert response.data["enabled"] is False
        assert not workflow.matches_scope(self.project.id)
        assert response.data["monitorIds"] == [monitor.id]
        assert not backing_workflow.get().enabled

        response = self.get_success_response(
            self.organization.slug, workflow.config_id, method="put", name="Checkout breaches"
        )
        assert response.data["name"] == "Checkout breaches"
        assert backing_workflow.get().name == "Checkout breaches"
        assert "name" not in workflow.get_config().extras

    def test_member_cannot_enable_investigations_for_inaccessible_projects(self) -> None:
        monitor = self.create_metric_monitor(self.project)
        workflow = self.create_metric_workflow(monitor_ids=[monitor.id])
        member, _ = self.create_member_with_project(open_membership=False)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            enabled=True,
            status_code=403,
        )
        assert AutomationDefinition.is_enabled(workflow.get_config()) is False

    def test_put_enables_all_projects_config(self) -> None:
        config = self.create_config(filters={"all_projects": True})
        self.get_error_response(self.organization.slug, config.id, method="put", status_code=400)

        response = self.get_success_response(
            self.organization.slug, config.id, method="put", enabled=True
        )
        assert response.data["enabled"] is True
        config.refresh_from_db()
        assert AutomationDefinition.is_enabled(config) is True

    def test_agent_projects_hide_projects_the_viewer_cannot_access(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=False)
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        with outbox_runner():
            workflow = self.create_metric_workflow(
                service_account_grant=SeerServiceAccountGrant(
                    scopes=["event:read"], project_ids=[accessible.id, hidden.id]
                )
            )
        self.login_as(member)

        response = self.get_success_response(self.organization.slug, workflow.config_id)

        assert response.data["serviceAccount"]["projectIds"] == [accessible.id]
        assert service_account_project_ids(get_service_account(workflow.config_id)) == sorted(
            [accessible.id, hidden.id]
        )

    def test_member_put_service_account_keeps_hidden_projects_without_adding_scopes(self) -> None:
        member, accessible = self.create_member_with_project(open_membership=False)
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        deleted = self.create_project()
        with outbox_runner():
            workflow = self.create_metric_workflow(
                service_account_grant=SeerServiceAccountGrant(
                    scopes=["event:read", "project:read"],
                    project_ids=[accessible.id, hidden.id, deleted.id],
                )
            )
        Project.objects.filter(id=deleted.id).update(status=ObjectStatus.PENDING_DELETION)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            serviceAccount={
                "scopes": ["event:read", "event:write", "project:read", "seer:write"],
                "projectIds": [accessible.id],
            },
            status_code=403,
        )

        response = self.get_success_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            serviceAccount={"scopes": ["event:read", "seer:write"], "projectIds": [accessible.id]},
        )

        assert response.data["serviceAccount"]["projectIds"] == [accessible.id]
        account = get_service_account(workflow.config_id)
        assert account.scope_list == ["event:read", "seer:write"]
        assert service_account_project_ids(account) == sorted([accessible.id, hidden.id])

    def test_put_service_account_on_a_config_without_one_returns_400(self) -> None:
        config = self.create_config()

        with outbox_runner():
            response = self.get_error_response(
                self.organization.slug,
                config.id,
                method="put",
                serviceAccount={
                    "scopes": ["event:read", "seer:write"],
                    "projectIds": [self.project.id],
                },
                status_code=400,
            )

        assert response.data == {"detail": "The automation doesn't have a service account"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not ServiceAccount.objects.filter(organization_id=self.organization.id).exists()

    def test_put_updates_the_existing_service_account(self) -> None:
        with outbox_runner():
            workflow = self.create_metric_workflow()
        version = workflow.get_config().version
        grant = {"scopes": ["project:read", "seer:write"], "allProjects": True}

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug, workflow.config_id, method="put", serviceAccount=grant
            )

        account = get_service_account(workflow.config_id)
        assert account.scope_list == ["project:read", "seer:write"]
        assert account.all_projects
        assert response.data["updatedBy"] == str(self.user.id)
        assert response.data["serviceAccount"] == {
            "serviceAccountId": str(account.id),
            "scopes": ["project:read", "seer:write"],
            "projectIds": [],
            "allProjects": True,
        }

        with outbox_runner():
            self.get_success_response(
                self.organization.slug, workflow.config_id, method="put", serviceAccount=grant
            )

        assert workflow.get_config().version == version + 1
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("SERVICE_ACCOUNT_EDIT"), target_object=account.id
                ).count()
                == 1
            )

    def test_put_service_account_is_limited_to_the_callers_access(self) -> None:
        workflow = self.create_metric_workflow()
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])

        response = self.client.put(
            f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/{workflow.config_id}/",
            {"serviceAccount": {"scopes": ["org:write", "seer:write"]}},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )

        assert response.status_code == 403
        assert get_service_account(workflow.config_id).scope_list == ["event:read"]

        self.get_success_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            serviceAccount={"scopes": ["event:read", "seer:write"], "allProjects": True},
        )
        member, project = self.create_member_with_project(open_membership=False)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            serviceAccount={"scopes": ["event:read", "seer:write"], "projectIds": [project.id]},
            status_code=403,
        )
        assert get_service_account(workflow.config_id).all_projects

    def test_put_breached_metric_replaces_monitors(self) -> None:
        kept, removed, added = (self.create_metric_monitor(self.create_project()) for _ in range(3))
        workflow = self.create_metric_workflow(monitor_ids=[kept.id, removed.id])
        version = workflow.get_config().version

        response = self.get_success_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            monitorIds=[kept.id, added.id],
        )

        assert response.data["version"] == version + 1
        assert self.connected_monitor_ids(workflow) == {kept.id, added.id}
        assert response.data["monitorIds"] == sorted([kept.id, added.id])
        assert response.data["projects"] == sorted([kept.project_id, added.project_id])

    def test_put_monitor_ids_on_non_metric_config_returns_400(self) -> None:
        config = self.create_config()
        monitor = self.create_metric_monitor(self.project)

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            monitorIds=[monitor.id],
            status_code=400,
        )

        assert response.data == {"detail": "This automation type does not take monitorIds."}
        config.refresh_from_db()
        assert config.version == 1
        assert not DetectorWorkflow.objects.filter(workflow_id=config.backing_workflow_id).exists()

    def test_put_rejects_empty_cron_schedules(self) -> None:
        config = self.create_config()

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[],
            status_code=400,
        )

        assert response.data == {
            "cronSchedules": {"non_field_errors": ["This list may not be empty."]}
        }
        config.refresh_from_db()
        assert config.version == 1

    def test_put_cron_schedules_on_breached_metric_config_returns_400(self) -> None:
        workflow = self.create_metric_workflow()

        response = self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            cronSchedules=[{"crontab": "0 9 * * *"}],
            status_code=400,
        )

        assert response.data == {"detail": "This automation type does not take cronSchedules."}
        config = workflow.get_config()
        assert config.version == 1
        assert "trigger_settings" not in config.extras

    def test_put_invalid_crontab(self) -> None:
        config = self.create_config()

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[{"timezone": "UTC"}],
            status_code=400,
        )
        assert response.data == {"cronSchedules": [{"crontab": ["This field is required."]}]}

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[{"crontab": "not a cron"}],
            status_code=400,
        )
        assert response.data == {
            "detail": "Invalid cron expression 'not a cron': Wrong number of fields"
        }

        config.refresh_from_db()
        assert config.version == 1
        assert "trigger_settings" not in config.extras

    def test_put_too_frequent_crontab(self) -> None:
        config = self.create_config()

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[{"crontab": "*/15 * * * *"}],
            status_code=400,
        )

        assert response.data == {"detail": "Cron times must be at least 0:30:00 apart"}
        config.refresh_from_db()
        assert config.version == 1
        assert "trigger_settings" not in config.extras

    def test_put_unknown_timezone(self) -> None:
        config = self.create_config()

        response = self.get_error_response(
            self.organization.slug,
            config.id,
            method="put",
            cronSchedules=[{"crontab": "0 9 * * *", "timezone": "PST"}],
            status_code=400,
        )

        assert response.data == {"cronSchedules": [{"timezone": ["Unknown timezone."]}]}
        config.refresh_from_db()
        assert config.version == 1
        assert "trigger_settings" not in config.extras

    def test_put_breached_metric_member_needs_access_to_monitor_projects(self) -> None:
        member, accessible_project = self.create_member_with_project(open_membership=False)
        accessible = self.create_metric_monitor(accessible_project)
        other_accessible = self.create_metric_monitor(accessible_project)
        hidden = self.create_metric_monitor(
            self.create_project(teams=[self.create_team(organization=self.organization)])
        )
        workflow = self.create_metric_workflow(monitor_ids=[accessible.id])
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            monitorIds=[accessible.id, hidden.id],
            status_code=403,
        )
        assert self.connected_monitor_ids(workflow) == {accessible.id}

        self.get_success_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            monitorIds=[accessible.id, other_accessible.id],
        )
        assert self.connected_monitor_ids(workflow) == {accessible.id, other_accessible.id}

    def test_put_breached_metric_rejects_ineligible_monitors(self) -> None:
        connected = self.create_metric_monitor(self.project)
        workflow = self.create_metric_workflow(monitor_ids=[connected.id])
        ineligible = [
            self.create_detector(project=self.project),
            self.create_detector(
                project=self.project, type=MetricIssue.slug, status=ObjectStatus.DISABLED
            ),
            self.create_metric_monitor(
                self.create_project(organization=self.create_organization())
            ),
        ]
        for monitor in ineligible:
            response = self.get_error_response(
                self.organization.slug,
                workflow.config_id,
                method="put",
                monitorIds=[monitor.id],
                status_code=400,
            )
            assert response.data == {
                "detail": "Selected monitors must be active metric monitors in this organization."
            }

        assert self.connected_monitor_ids(workflow) == {connected.id}

    def test_put_projects_and_enabled_bumps_version_once(self) -> None:
        config = self.create_config()
        response = self.get_success_response(
            self.organization.slug,
            config.id,
            method="put",
            projectIds=[self.project.id],
            enabled=True,
        )

        assert response.data["version"] == config.version + 1
        assert response.data["enabled"] is True
        assert response.data["projects"] == [self.project.id]

    def test_put_failure_rolls_back_every_change(self) -> None:
        config = self.create_config()
        Factories.create_seer_workflow_config_project(config, self.project)
        other = self.create_project()

        # Fail on the last change, after the project change has been applied.
        with patch.object(ConfigUpdate, "set_enabled", side_effect=WorkflowUpdateError("failed")):
            self.get_error_response(
                self.organization.slug,
                config.id,
                method="put",
                projectIds=[other.id],
                enabled=True,
                status_code=400,
            )

        config.refresh_from_db()
        assert config.version == 1
        assert AutomationDefinition.is_enabled(config) is False
        assert self.selected_project_ids(config) == [self.project.id]

    def test_put_project_ids_on_breached_metric_config_returns_400(self) -> None:
        workflow = self.create_metric_workflow()

        response = self.get_error_response(
            self.organization.slug,
            workflow.config_id,
            method="put",
            projectIds=[self.project.id],
            status_code=400,
        )

        assert response.data == {"detail": "This automation type does not take projectIds."}
        assert self.selected_project_ids(workflow.get_config()) == []

    def test_agent_projects_remain_independent_when_monitors_change(self) -> None:
        monitor = self.create_metric_monitor(self.project)
        additional_project = self.create_project()
        with outbox_runner():
            workflow = self.create_metric_workflow(
                monitor_ids=[monitor.id],
                service_account_grant=SeerServiceAccountGrant(
                    scopes=["event:read"], project_ids=[self.project.id, additional_project.id]
                ),
            )
        account = get_service_account(workflow.config_id)

        response = self.get_success_response(
            self.organization.slug, workflow.config_id, method="put", monitorIds=[]
        )

        assert response.data["serviceAccount"] == {
            "serviceAccountId": str(account.id),
            "scopes": ["event:read"],
            "projectIds": sorted([self.project.id, additional_project.id]),
            "allProjects": False,
        }
        assert response.data["projects"] == []

    def test_delete(self) -> None:
        with outbox_runner():
            account = Factories.create_service_account(self.organization)
        config = self.create_config(service_account_id=account.id)
        Factories.create_seer_workflow_config_project(config, self.project)
        run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)

        with outbox_runner():
            self.get_success_response(
                self.organization.slug, config.id, method="delete", status_code=204
            )

        assert not SeerWorkflowConfig.objects.filter(id=config.id).exists()
        assert not SeerWorkflowConfigProject.objects.filter(config_id=config.id).exists()
        assert not SeerWorkflowRun.objects.filter(id=run.id).exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not ServiceAccount.objects.get(id=account.id).is_active
            assert AuditLogEntry.objects.filter(
                event=audit_log.get_event_id("SERVICE_ACCOUNT_REMOVE"), target_object=account.id
            ).exists()

    def test_open_membership_member_can_delete(self) -> None:
        member, _ = self.create_member_with_project(open_membership=True)
        config = self.create_config()
        self.login_as(user=member)

        self.get_success_response(
            self.organization.slug, config.id, method="delete", status_code=204
        )

        assert not SeerWorkflowConfig.objects.filter(id=config.id).exists()

    def test_closed_membership_member_cannot_delete(self) -> None:
        member, _ = self.create_member_with_project(open_membership=False)
        config = self.create_config()
        self.login_as(user=member)

        response = self.get_error_response(
            self.organization.slug, config.id, method="delete", status_code=403
        )

        assert response.data == {"detail": "Deleting an automation requires global access"}
        assert SeerWorkflowConfig.objects.filter(id=config.id).exists()

    def test_delete_breached_metric(self) -> None:
        monitor = self.create_metric_monitor(self.project)
        workflow = self.create_metric_workflow(monitor_ids=[monitor.id])
        with outbox_runner():
            account = Factories.create_service_account(self.organization)
        SeerWorkflowConfig.objects.filter(id=workflow.config_id).update(
            service_account_id=account.id
        )
        backing_workflow = workflow.get_config().backing_workflow
        assert backing_workflow is not None
        run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=workflow.get_config()
        )

        self.get_success_response(
            self.organization.slug, workflow.config_id, method="delete", status_code=204
        )

        assert not SeerWorkflowConfig.objects.filter(id=workflow.config_id).exists()
        backing_workflow = Workflow.objects_for_deletion.get(id=backing_workflow.id)
        assert backing_workflow.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow", object_id=backing_workflow.id
        ).exists()
        assert not SeerWorkflowRun.objects.filter(id=run.id).exists()
        monitor.refresh_from_db()
        assert monitor.status == ObjectStatus.ACTIVE
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not ServiceAccount.objects.get(id=account.id).is_active

    def create_metric_monitor(self, project: Project) -> Detector:
        return self.create_detector(project=project, type=MetricIssue.slug)

    def create_metric_workflow(
        self,
        monitor_ids: list[int] | None = None,
        service_account_grant: SeerServiceAccountGrant = GRANT,
    ) -> SeerWorkflow:
        return SeerWorkflow.create(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            scope=SelectedMonitors(tuple(monitor_ids or ())),
            service_account_grant=service_account_grant,
        )

    def connected_monitor_ids(self, workflow: SeerWorkflow) -> set[int]:
        backing_workflow = workflow.get_config().backing_workflow
        assert backing_workflow is not None
        return set(backing_workflow.detectorworkflow_set.values_list("detector_id", flat=True))

    def create_member_with_project(self, *, open_membership: bool) -> tuple[User, Project]:
        """Create a member of one team and return them with that team's project."""
        self.organization.flags.allow_joinleave = open_membership
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        return member, self.create_project(teams=[team])

    def nonexistent_project_id(self) -> int:
        return Project.objects.order_by("-id").values_list("id", flat=True)[0] + 1000

    def selected_project_ids(self, config: SeerWorkflowConfig) -> list[int]:
        return sorted(
            SeerWorkflowConfigProject.objects.filter(config=config).values_list(
                "project_id", flat=True
            )
        )

    def create_config(self, **kwargs: Any) -> SeerWorkflowConfig:
        return Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION, **kwargs
        )


@override_settings(SENTRY_SELF_HOSTED=False)
@with_feature("organizations:seer-automations")
class OrganizationSeerWorkflowManualRunTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-workflow-manual-run"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.workflow = SeerWorkflow(config_id=self.config.id, organization_id=self.organization.id)
        with self.workflow.update_config() as update:
            update.set_enabled(True)

    @patch("sentry.seer.workflows.scheduled.client.post")
    @patch("sentry.seer.workflows.scheduled.fetch_issue_candidates")
    def test_starts_a_manual_run_as_the_caller(
        self, fetch_issues: MagicMock, post: MagicMock
    ) -> None:
        issues = [
            {
                "group_id": 1,
                "short_id": "P-1",
                "project_id": 2,
                "title": "Error",
                "culprit": None,
                "times_seen": 1,
                "first_seen": "2020-01-01T00:00:00+00:00",
                "priority": None,
            }
        ]
        fetch_issues.return_value = issues
        # Add sva for seer request
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)
        notebook = self.create_notebook(organization=self.organization)
        # Mock seer response
        post.return_value.data = {
            "id": str(uuid4()),
            "notebook": True,
            "notebookId": str(notebook.id),
        }

        with self.captureOnCommitCallbacks(execute=True):
            response = self.get_success_response(
                self.organization.slug, configId=self.config.id, status_code=201
            )

        run = self.workflow.get_runs().get()
        assert response.data == {"runId": str(run.id)}
        assert run.source == SeerWorkflowRunSource.MANUAL
        # The run stays running until the workflow's terminal checkpoint completes it.
        assert run.status == SeerWorkflowRunStatus.RUNNING
        assert run.extras["snapshot"]["inputs"] == {"source": "manual", "user_id": self.user.id}
        # The workflow starts as the automation's service account, not the caller.
        post.assert_called_once()
        assert post.call_args.kwargs["data"]["input"] == {"issues": issues}
        assert post.call_args.kwargs["user"].service_account_id == account.id
        assert post.call_args.kwargs["auth"].entity_id == account.id

    @with_feature("organizations:investigations")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_manual_run_uses_the_saved_prompt(self, post: MagicMock) -> None:
        prompt = "Summarize the latest release."
        with self.workflow.update_config() as update:
            update.set_action_settings({"prompt": prompt})
            update.set_scope(AllProjects())
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization,
                all_projects=True,
                scope_list=["org:read", "seer:write"],
            )
        self.config.update(service_account_id=account.id)
        post.return_value = Response({"notebook": True})

        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            self.get_success_response(
                self.organization.slug, configId=self.config.id, status_code=201
            )

        run = self.workflow.get_runs().get()
        assert run.status == SeerWorkflowRunStatus.RUNNING
        post.assert_called_once()
        data = post.call_args.args[0]
        assert data["workflow"] == "automation_prompt"
        notebook = run.executions.get().output_links.get().notebook
        assert notebook is not None
        assert data["input"] == {
            "prompt": prompt,
            "notebookId": str(notebook.id),
            "projectIds": [],
        }
        assert notebook.created_by_service_account_id == account.id
        assert not notebook.projects.exists()

    @patch("sentry.seer.workflows.scheduled._start_agentic_triage")
    def test_paused_config_runs_and_stays_paused(self, start: MagicMock) -> None:
        with self.workflow.update_config() as update:
            update.set_enabled(False)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.get_success_response(
                self.organization.slug, configId=self.config.id, status_code=201
            )

        run = self.workflow.get_runs().get()
        assert response.data == {"runId": str(run.id)}
        assert run.source == SeerWorkflowRunSource.MANUAL
        assert run.status == SeerWorkflowRunStatus.RUNNING
        start.assert_called_once()
        assert AutomationDefinition.is_enabled(self.workflow.get_config()) is False

    def test_deleted_backing_workflow_returns_400(self) -> None:
        Workflow.objects.filter(id=self.workflow.get_config().backing_workflow_id).delete()

        self.get_error_response(self.organization.slug, configId=self.config.id, status_code=400)

        assert not self.workflow.get_runs().exists()

    def test_unavailable_config_returns_404(self) -> None:
        metric = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION
        )
        foreign = Factories.create_seer_workflow_config(
            self.create_organization(owner=self.user),
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
        )
        for config_id in (metric.id, foreign.id, I64_MAX):
            self.get_error_response(self.organization.slug, configId=config_id, status_code=404)

    def test_config_id_out_of_range_returns_400(self) -> None:
        self.get_error_response(self.organization.slug, configId=I64_MAX + 1, status_code=400)

    def test_member_without_access_to_every_project_cannot_run(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        Factories.create_seer_workflow_config_project(
            self.config, self.create_project(teams=[team])
        )
        self.login_as(member)

        self.get_error_response(self.organization.slug, configId=self.config.id, status_code=403)

        assert not self.workflow.get_runs().exists()


@override_settings(SENTRY_SELF_HOSTED=False)
@with_feature("organizations:seer-automations")
class OrganizationSeerWorkflowConfigCreateTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-workflow-configs"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def get_response(self, *args: Any, **params: Any) -> Response:
        params.setdefault("serviceAccount", {"scopes": ["event:read", "seer:write"]})
        if params.get("strategy") == "scheduled_investigation":
            params.setdefault("cronSchedules", [{"crontab": "0 10 * * *"}])
        return super().get_response(*args, **params)

    def test_feature_disabled_returns_404(self) -> None:
        with self.feature({"organizations:seer-automations": False}):
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                actionSettings=PROMPT,
                status_code=404,
            )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    @patch("sentry.integrations.slack.utils.channel.SlackSdkClient")
    @patch("sentry.integrations.slack.utils.channel.check_for_channel")
    def test_create_metric_config_with_slack_channel_name(
        self, check_for_channel: MagicMock, client_cls: MagicMock
    ) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        client = client_cls.return_value
        check_for_channel.return_value = "C123"
        client.conversations_info.return_value.data = {
            "channel": {"name": "ops", "is_channel": True}
        }
        # Alerts resolve a matching channel first even when the name starts with @.
        destination = {"integrationId": integration.id, "channelName": "@Ops"}
        created = self.get_success_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            slackChannel=destination,
            status_code=201,
        )
        alerts_form = SlackNotifyServiceForm(
            {"workspace": integration.id, "channel": "@Ops"},
            integrations=[integration],
        )
        assert alerts_form.is_valid(), alerts_form.errors
        assert created.data["slackChannel"] == {
            "integrationId": str(integration.id),
            "channelId": "C123",
            "channelName": "#Ops",
        }
        assert created.data["slackChannel"]["channelName"] == alerts_form.cleaned_data["channel"]
        listed = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/"
        )
        assert listed.data["configs"][0]["slackChannel"] == created.data["slackChannel"]

    def test_triggered_automation_scope_is_its_monitors(self) -> None:
        other_project = self.create_project(organization=self.organization)
        error_monitor = Detector.objects.get(project=other_project, type=ErrorGroupType.slug)

        created = self.get_success_response(
            self.organization.slug,
            strategy="triggered_investigation",
            actionSettings=PROMPT,
            triggers=["issue.created"],
            projectIds=[self.project.id],
            monitorIds=[error_monitor.id],
            status_code=201,
        )
        assert created.data["monitorIds"] == [error_monitor.id]
        assert created.data["projectIds"] == [self.project.id]
        assert created.data["projects"] == sorted([self.project.id, other_project.id])

        url = f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/{created.data['id']}/"
        unchanged = self.client.put(
            url,
            {
                "monitorIds": created.data["monitorIds"],
                "projectIds": created.data["projectIds"],
            },
            format="json",
        )
        assert unchanged.data["version"] == created.data["version"]
        error_monitor.update(status=ObjectStatus.DISABLED)
        swapped = self.client.put(url, {"projectIds": [other_project.id]}, format="json")
        assert swapped.data["projectIds"] == [other_project.id]
        assert swapped.data["monitorIds"] == [error_monitor.id]
        assert swapped.data["projects"] == [other_project.id]

    def test_triggered_automation_environment_is_its_workflows(self) -> None:
        production = self.create_environment(name="production")
        created = self.get_success_response(
            self.organization.slug,
            strategy="triggered_investigation",
            actionSettings=PROMPT,
            triggers=["issue.created", "issue.resolved"],
            projectIds=[self.project.id],
            environments=["production"],
            status_code=201,
        )
        assert created.data["environments"] == ["production"]
        config = SeerWorkflowConfig.objects.get(id=created.data["id"])
        assert config.backing_workflow is not None
        assert config.backing_workflow.environment_id == production.id

        url = f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/{config.id}/"
        unknown = self.client.put(url, {"environments": ["nope"]}, format="json")
        assert unknown.status_code == 400
        assert unknown.data["detail"] == "Environment is not part of this organization"
        cleared = self.client.put(url, {"environments": []}, format="json")
        assert cleared.data["environments"] == []
        config.backing_workflow.refresh_from_db()
        assert config.backing_workflow.environment_id is None

    @freeze_time("2024-03-08 12:00:00")
    def test_creates_config_with_defaults(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            status_code=201,
        )

        config = SeerWorkflowConfig.objects.get(organization=self.organization)
        assert response.data == {
            "id": str(config.id),
            "strategy": "scheduled_investigation",
            "enabled": True,
            "version": 1,
            "projects": [],
            "projectIds": [],
            "monitorIds": [],
            "serviceAccount": {
                "serviceAccountId": str(config.service_account_id),
                "scopes": ["event:read", "seer:write"],
                "projectIds": [],
                "allProjects": False,
            },
            "environments": [],
            "filters": {},
            "slackChannel": None,
            "outputPolicy": {},
            "seededDefault": None,
            "actionSettings": PROMPT,
            "cronSchedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}],
            "triggers": None,
            "nextFireAt": datetime(2024, 3, 9, 10, 0, tzinfo=UTC),
            "dateAdded": config.date_added,
            "dateUpdated": config.date_updated,
            "name": "Seer automation",
            "createdBy": str(self.user.id),
        }
        assert config.extras == {
            "trigger_settings": {"cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]}
        }

    @patch(
        "sentry.integrations.slack.utils.channel._get_channel_info",
        return_value={"channel": {"is_channel": True, "name": "ops"}},
    )
    def test_creates_config_with_cron_schedules_and_slack_destination(
        self, lookup: MagicMock
    ) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            slackChannel={"integrationId": integration.id, "channelId": "C123"},
            cronSchedules=[
                {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
                {"crontab": "30 18 * * 5", "timezone": "Asia/Tokyo"},
                {"crontab": "0 12 * * *"},
            ],
            status_code=201,
        )

        cron_schedules = [
            {"crontab": "0 9 * * 1-5", "timezone": "America/New_York"},
            {"crontab": "30 18 * * 5", "timezone": "Asia/Tokyo"},
            {"crontab": "0 12 * * *", "timezone": "UTC"},
        ]
        assert response.data["cronSchedules"] == cron_schedules
        assert response.data["slackChannel"] == {
            "integrationId": str(integration.id),
            "channelId": "C123",
            "channelName": "ops",
        }
        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert config.extras["trigger_settings"] == {"cron_schedules": cron_schedules}
        assert config.extras["slack_destination"]["channel_name"] == "ops"

    @patch(
        "sentry.seer.endpoints.organization_seer_workflow_configs.acting_user_id",
        return_value=None,
    )
    def test_create_by_non_user_omits_created_by(self, _: MagicMock) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            status_code=201,
        )

        assert "createdBy" not in response.data
        assert SeerWorkflowConfig.objects.get(id=response.data["id"]).extras == {
            "trigger_settings": {"cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]}
        }

    def test_creates_metric_automation_with_broader_agent_access(self) -> None:
        monitor = self.create_metric_monitor(self.project)
        additional_project = self.create_project()
        agent = {
            "scopes": ["event:read", "org:read", "project:read", "seer:write"],
            "projectIds": [self.project.id, additional_project.id],
            "allProjects": False,
        }

        response = self.get_success_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            name="Checkout errors",
            monitorIds=[monitor.id],
            serviceAccount=agent,
            status_code=201,
        )

        account = get_service_account(int(response.data["id"]))
        assert account.name.startswith("Seer: Checkout errors ")
        assert service_account_project_ids(account) == [self.project.id, additional_project.id]
        assert SeerWorkflowConfig.objects.get(id=response.data["id"]).version == 1
        assert response.data["serviceAccount"] == {"serviceAccountId": str(account.id), **agent}
        assert response.data["projects"] == [self.project.id]
        assert response.data["monitorIds"] == [monitor.id]

    def test_creates_scheduled_automation_with_agent(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[self.project.id],
            serviceAccount={"scopes": ["event:read", "seer:write"], "allProjects": True},
            status_code=201,
        )

        account = get_service_account(int(response.data["id"]))
        assert account.name.startswith("Seer automation ")
        assert account.all_projects
        assert response.data["serviceAccount"] == {
            "serviceAccountId": str(account.id),
            "scopes": ["event:read", "seer:write"],
            "projectIds": [],
            "allProjects": True,
        }

    def test_failed_create_removes_the_service_account(self) -> None:
        for _ in range(MAX_WORKFLOW_CONFIGS_PER_ORG):
            Factories.create_seer_workflow_config(
                self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
            )

        with outbox_runner():
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                actionSettings=PROMPT,
                serviceAccount={"scopes": ["event:read", "seer:write"]},
                status_code=400,
            )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not ServiceAccount.objects.filter(is_active=True).exists()
            assert not AuditLogEntry.objects.filter(organization_id=self.organization.id).exists()

    def test_rejects_service_account_without_seer_write(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            serviceAccount={"scopes": ["event:read"]},
            status_code=400,
        )

        assert response.data["serviceAccount"]["scopes"] == [
            "Automations need seer:write to run investigations."
        ]
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_agent_ignores_duplicate_scopes_and_projects(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            serviceAccount={
                "scopes": ["project:read", "event:read", "event:read", "seer:write"],
                "projectIds": [self.project.id, self.project.id],
            },
            status_code=201,
        )

        account = get_service_account(int(response.data["id"]))
        assert account.scope_list == ["event:read", "project:read", "seer:write"]
        assert service_account_project_ids(account) == [self.project.id]
        assert response.data["serviceAccount"]["scopes"] == [
            "event:read",
            "project:read",
            "seer:write",
        ]
        assert response.data["serviceAccount"]["projectIds"] == [self.project.id]

    def test_agent_grants_are_limited_to_the_callers_access(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/"
        token = self.create_user_auth_token(user=self.user, scope_list=["org:write"])
        api_key = self.create_api_key(
            organization=self.organization, scope_list=["org:write", "event:read", "seer:write"]
        )

        lacks_scope = self.client.post(
            url,
            {
                "strategy": "scheduled_investigation",
                "actionSettings": PROMPT,
                "cronSchedules": [{"crontab": "0 10 * * *"}],
                "serviceAccount": {"scopes": ["org:admin", "seer:write"]},
            },
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        all_projects_without_role = self.client.post(
            url,
            {
                "strategy": "scheduled_investigation",
                "actionSettings": PROMPT,
                "cronSchedules": [{"crontab": "0 10 * * *"}],
                "serviceAccount": {"scopes": ["event:read", "seer:write"], "allProjects": True},
            },
            format="json",
            HTTP_AUTHORIZATION=self.create_basic_auth_header(api_key.key),
        )

        assert lacks_scope.status_code == 403
        assert (
            lacks_scope.data["detail"] == "You can't give a service account scopes you don't have."
        )
        assert all_projects_without_role.status_code == 403
        assert all_projects_without_role.data["detail"] == (
            "Only a role with access to all projects can give a service account all projects."
        )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not ServiceAccount.objects.exists()

    def test_creates_config_with_fields(self) -> None:
        other = self.create_project()

        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            enabled=False,
            environments=["production"],
            projectIds=[self.project.id, other.id, other.id],
            status_code=201,
        )

        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert AutomationDefinition.is_enabled(config) is False
        assert response.data["environments"] == ["production"]
        assert sorted(response.data["projects"]) == sorted([self.project.id, other.id])
        assert self.selected_project_ids(config) == sorted([self.project.id, other.id])

    def test_creates_scheduled_investigation_with_prompt(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            projectIds=[self.project.id],
            actionSettings={"prompt": "Check checkout latency"},
            status_code=201,
        )

        assert response.data["actionSettings"] == {"prompt": "Check checkout latency"}

    def test_scheduled_investigation_without_action_settings(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            projectIds=[self.project.id],
            status_code=201,
        )

        assert not response.data["actionSettings"]

    def test_scheduled_investigation_rejects_invalid_action_settings(self) -> None:
        invalid: list[dict[str, Any]] = [
            {"actionSettings": {}},
            {"actionSettings": {**PROMPT, "skill": "agentic_triage"}},
        ]
        for settings in invalid:
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                projectIds=[self.project.id],
                status_code=400,
                **settings,
            )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_scheduled_investigation_requires_cron_schedules(self) -> None:
        # Skips this class's get_response, which fills in a default cronSchedules.
        response = super().get_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            serviceAccount={"scopes": ["event:read", "seer:write"]},
        )

        assert response.status_code == 400
        assert response.data == {"cronSchedules": ["This field is required."]}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_scheduled_investigation_rejects_empty_cron_schedules(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            cronSchedules=[],
            status_code=400,
        )

        assert response.data == {
            "cronSchedules": {"non_field_errors": ["This list may not be empty."]}
        }
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_breached_metric_rejects_cron_schedules(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            cronSchedules=[{"crontab": "0 9 * * *"}],
            status_code=400,
        )

        assert response.data == {"detail": "This automation type does not take cronSchedules."}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_invalid_crontab(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            cronSchedules=[{"timezone": "UTC"}],
            status_code=400,
        )
        assert response.data == {"cronSchedules": [{"crontab": ["This field is required."]}]}

        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            cronSchedules=[{"crontab": "not a cron"}],
            status_code=400,
        )
        assert response.data == {
            "detail": "Invalid cron expression 'not a cron': Wrong number of fields"
        }

        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_too_frequent_crontab(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            cronSchedules=[{"crontab": "*/15 * * * *"}],
            status_code=400,
        )

        assert response.data == {"detail": "Cron times must be at least 0:30:00 apart"}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_unknown_timezone(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            cronSchedules=[{"crontab": "0 9 * * *", "timezone": "PST"}],
            status_code=400,
        )

        assert response.data == {"cronSchedules": [{"timezone": ["Unknown timezone."]}]}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_all_projects(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[-1],
            status_code=201,
        )

        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert response.data["projects"] == [-1]
        assert config.filters["all_projects"] is True
        assert self.selected_project_ids(config) == []

    def test_nonexistent_projects_return_403(self) -> None:
        foreign = self.create_project(organization=self.create_organization())
        for project_id in (self.nonexistent_project_id(), foreign.id):
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                actionSettings=PROMPT,
                projectIds=[self.project.id, project_id],
                status_code=403,
            )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_unavailable_projects_return_403(self) -> None:
        inactive = self.create_project(status=ObjectStatus.PENDING_DELETION)
        foreign = self.create_project(organization=self.create_organization())
        for project in (inactive, foreign):
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                actionSettings=PROMPT,
                projectIds=[self.project.id, project.id],
                status_code=403,
            )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_member_needs_access_to_requested_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        accessible = self.create_project(teams=[team])
        hidden = self.create_project(teams=[self.create_team(organization=self.organization)])
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[accessible.id, hidden.id],
            status_code=403,
        )

        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[-1],
            status_code=403,
        )
        assert response.data["detail"] == "Requesting all projects requires global access"
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[accessible.id],
            status_code=201,
        )
        assert response.data["projects"] == [accessible.id]

    def test_open_membership_member_can_create_all_projects_config(self) -> None:
        member, _ = self.create_member_with_project(open_membership=True)
        self.login_as(member)

        response = self.get_success_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            projectIds=[-1],
            status_code=201,
        )

        assert response.data["projects"] == [-1]
        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert config.filters["all_projects"] is True

    def test_caps_configs_per_organization(self) -> None:
        for _ in range(MAX_WORKFLOW_CONFIGS_PER_ORG):
            Factories.create_seer_workflow_config(
                self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
            )
        Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE
        )

        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            status_code=400,
        )

        assert (
            response.data["detail"]
            == f"Organizations can have at most {MAX_WORKFLOW_CONFIGS_PER_ORG} automations"
        )
        assert (
            SeerWorkflowConfig.objects.filter(
                organization=self.organization,
                strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            ).count()
            == MAX_WORKFLOW_CONFIGS_PER_ORG
        )

    def test_rejects_monitor_ids_for_non_metric_strategy(self) -> None:
        monitor = self.create_metric_monitor(self.project)

        response = self.get_error_response(
            self.organization.slug,
            strategy="scheduled_investigation",
            actionSettings=PROMPT,
            monitorIds=[monitor.id],
            status_code=400,
        )

        assert response.data == {"detail": "This automation type does not take monitorIds."}
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_breached_metric_creates_with_monitors(self) -> None:
        monitors = [self.create_metric_monitor(self.create_project()) for _ in range(2)]
        production = self.create_environment(name="production")

        response = self.get_success_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            enabled=True,
            environments=["production"],
            monitorIds=[monitor.id for monitor in monitors],
            name="Latency breaches",
            status_code=201,
        )

        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert config.strategy == SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION
        assert config.filters == {"all_projects": False, "environments": []}
        assert config.extras == {}
        assert config.version == 1
        assert config.backing_workflow is not None
        assert config.backing_workflow.environment_id == production.id
        assert config.backing_workflow.enabled is True
        assert config.backing_workflow.name == "Latency breaches"
        assert config.backing_workflow.created_by_id == self.user.id
        assert set(
            config.backing_workflow.detectorworkflow_set.values_list("detector_id", flat=True)
        ) == {monitor.id for monitor in monitors}
        assert response.data["monitorIds"] == sorted(monitor.id for monitor in monitors)
        assert response.data["projects"] == sorted(monitor.project_id for monitor in monitors)

    def test_breached_metric_creates_without_monitors(self) -> None:
        response = self.get_success_response(
            self.organization.slug, strategy="breached_metric_investigation", status_code=201
        )

        config = SeerWorkflowConfig.objects.get(id=response.data["id"])
        assert config.strategy == SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION
        assert config.backing_workflow is not None
        assert not config.backing_workflow.detectorworkflow_set.exists()
        assert response.data["monitorIds"] == []
        assert response.data["projects"] == []

    def test_breached_metric_rejects_project_ids(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            projectIds=[self.project.id],
            status_code=400,
        )
        assert response.data == {"detail": "This automation type does not take projectIds."}

        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_breached_metric_member_needs_access_to_monitor_projects(self) -> None:
        member, accessible_project = self.create_member_with_project(open_membership=False)
        accessible = self.create_metric_monitor(accessible_project)
        hidden = self.create_metric_monitor(
            self.create_project(teams=[self.create_team(organization=self.organization)])
        )
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            monitorIds=[accessible.id, hidden.id],
            status_code=403,
        )
        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

        self.get_success_response(
            self.organization.slug,
            strategy="breached_metric_investigation",
            monitorIds=[accessible.id],
            status_code=201,
        )

    def test_breached_metric_rejects_ineligible_monitors(self) -> None:
        ineligible = [
            self.create_detector(project=self.project),
            self.create_detector(
                project=self.project, type=MetricIssue.slug, status=ObjectStatus.DISABLED
            ),
            self.create_metric_monitor(
                self.create_project(organization=self.create_organization())
            ),
        ]
        for monitor in ineligible:
            response = self.get_error_response(
                self.organization.slug,
                strategy="breached_metric_investigation",
                monitorIds=[monitor.id],
                status_code=400,
            )
            assert response.data == {
                "detail": "Selected monitors must be active metric monitors in this organization."
            }

        assert not SeerWorkflowConfig.objects.filter(organization=self.organization).exists()

    def test_rate_limits_creation(self) -> None:
        # The limiter counts in fixed one-minute windows. Freeze at the start of a
        # minute so every request lands in one window whose Redis key outlives the test.
        with freeze_time("2000-01-01"):
            for _ in range(5):
                self.get_success_response(
                    self.organization.slug,
                    strategy="scheduled_investigation",
                    actionSettings=PROMPT,
                    status_code=201,
                )
            self.get_error_response(
                self.organization.slug,
                strategy="scheduled_investigation",
                actionSettings=PROMPT,
                status_code=429,
            )

    def create_metric_monitor(self, project: Project) -> Detector:
        return self.create_detector(project=project, type=MetricIssue.slug)

    def create_member_with_project(self, *, open_membership: bool) -> tuple[User, Project]:
        """Create a member of one team and return them with that team's project."""
        self.organization.flags.allow_joinleave = open_membership
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        return member, self.create_project(teams=[team])

    def nonexistent_project_id(self) -> int:
        return Project.objects.order_by("-id").values_list("id", flat=True)[0] + 1000

    def selected_project_ids(self, config: SeerWorkflowConfig) -> list[int]:
        return sorted(
            SeerWorkflowConfigProject.objects.filter(config=config).values_list(
                "project_id", flat=True
            )
        )


@override_settings(SENTRY_SELF_HOSTED=False, SEER_API_SHARED_SECRET="service-account-secret")
@with_feature("organizations:seer-automations")
class OrganizationSeerWorkflowConfigServiceAccountTest(APITestCase):
    SCOPES = ["event:read", "org:admin", "project:read", "seer:write"]

    def setUp(self) -> None:
        super().setUp()
        with outbox_runner():
            self.account = self.create_service_account(
                organization=self.organization, scope_list=self.SCOPES, all_projects=True
            )
        self.config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        self.index_url = f"/api/0/organizations/{self.organization.slug}/seer/workflows/configs/"
        self.details_url = f"{self.index_url}{self.config.id}/"

    def token_auth(self) -> dict[str, str]:
        token_str = generate_token(self.organization.slug, "https://test-region.sentry.io")
        stored = stored_token_fields(token_str)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ServiceAccountToken.objects.create(
                service_account=self.account,
                organization_id=self.organization.id,
                name="ci",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=self.SCOPES,
                created_by=self.user,
            )
        return {"HTTP_AUTHORIZATION": f"Bearer {token_str}"}

    def viewer_context_auth(self) -> dict[str, str]:
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=self.account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )
        return {"HTTP_X_VIEWER_CONTEXT": viewer_context}

    def assert_user_required(self, response: Response) -> None:
        assert response.status_code == 403, response.content
        assert response.data["detail"]["code"] == "user-required"

    def test_service_account_cannot_change_configs(self) -> None:
        version = self.config.version
        for auth in (self.token_auth(), self.viewer_context_auth()):
            self.assert_user_required(
                self.client.post(
                    self.index_url,
                    data={
                        "strategy": "scheduled_investigation",
                        "actionSettings": PROMPT,
                        "cronSchedules": [{"crontab": "0 10 * * *"}],
                        "serviceAccount": {"scopes": ["event:read", "seer:write"]},
                    },
                    format="json",
                    **auth,
                )
            )
            self.assert_user_required(
                self.client.put(self.details_url, data={"name": "renamed"}, format="json", **auth)
            )
            self.assert_user_required(self.client.delete(self.details_url, **auth))

        self.config.refresh_from_db()
        assert self.config.version == version
        assert list(SeerWorkflowConfig.objects.filter(organization=self.organization)) == [
            self.config
        ]

    def test_service_account_can_read_configs(self) -> None:
        for auth in (self.token_auth(), self.viewer_context_auth()):
            response = self.client.get(self.index_url, **auth)
            assert response.status_code == 200, response.content
            response = self.client.get(self.details_url, **auth)
            assert response.status_code == 200, response.content


class WithNoAccessIdsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[team])
        other_team = self.create_team(organization=self.organization)

        self.readable = [self.create_project(teams=[team]) for _ in range(2)]
        self.no_access = [self.create_project(teams=[other_team]) for _ in range(2)]

        self.request = drf_request_from_request(self.make_request(user=member))
        self.request.access = from_request(self.request, self.organization)

    def test_keeps_requested_and_only_adds_current_projects_without_access(self) -> None:
        readable_ids = [project.id for project in self.readable]
        no_access_ids = [project.id for project in self.no_access]
        requested = [readable_ids[0]]

        for curr in [
            [],
            readable_ids,
            no_access_ids[:1],
            no_access_ids,
            [*readable_ids, *no_access_ids],
        ]:
            result = _with_no_access_project_ids(
                requested,
                curr,
                request=self.request,
                organization=self.organization,
                endpoint=OrganizationSeerWorkflowConfigDetailsEndpoint(),
            )

            # Every requested project is kept.
            assert set(requested) <= set(result)
            # Everything else is a project the caller can't read.
            assert set(result) - set(requested) <= set(no_access_ids)
            # No current project without access is dropped.
            assert set(curr) & set(no_access_ids) <= set(result)

    def test_keeps_requested_and_only_adds_current_monitors_without_access(self) -> None:
        readable_monitors = [
            self.create_detector(project=project, type=MetricIssue.slug)
            for project in self.readable
        ]
        no_access_monitors = [
            self.create_detector(project=project, type=MetricIssue.slug)
            for project in self.no_access
        ]
        readable_pairs = [ConnectedMonitor(m.id, m.project_id) for m in readable_monitors]
        no_access_pairs = [ConnectedMonitor(m.id, m.project_id) for m in no_access_monitors]
        no_access_ids = {m.id for m in no_access_monitors}
        requested = [readable_monitors[0].id]
        curr_cases = [
            [],
            readable_pairs,
            no_access_pairs[:1],
            no_access_pairs,
            [*readable_pairs, *no_access_pairs],
        ]

        for curr in curr_cases:
            result = _with_no_access_monitor_ids(
                requested,
                curr,
                request=self.request,
                organization=self.organization,
                endpoint=OrganizationSeerWorkflowConfigDetailsEndpoint(),
            )

            # Every requested monitor is kept.
            assert set(requested) <= set(result)
            # Everything else is a monitor in a project the caller can't read.
            assert set(result) - set(requested) <= no_access_ids
            # No current monitor without access is dropped.
            assert {m.monitor_id for m in curr} & no_access_ids <= set(result)


def get_service_account(config_id: int) -> ServiceAccount:
    service_account_id = SeerWorkflowConfig.objects.get(id=config_id).service_account_id
    assert service_account_id is not None
    with assume_test_silo_mode(SiloMode.CONTROL):
        return ServiceAccount.objects.get(id=service_account_id)


def service_account_project_ids(account: ServiceAccount) -> list[int]:
    with assume_test_silo_mode(SiloMode.CONTROL):
        return sorted(
            ServiceAccountProject.objects.filter(service_account=account).values_list(
                "project_id", flat=True
            )
        )
