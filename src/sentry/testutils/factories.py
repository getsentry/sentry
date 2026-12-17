from __future__ import annotations

import contextlib
import copy
import io
import os
import random
import uuid
import zipfile
from base64 import b64encode
from binascii import hexlify
from collections.abc import Collection, Mapping, MutableMapping, Sequence
from datetime import UTC, datetime, timedelta
from enum import Enum
from hashlib import sha1
from importlib import import_module
from typing import TYPE_CHECKING, Any
from unittest import mock
from uuid import uuid4

import meteorjson as orjson
import petname
import requests
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.files.base import ContentFile
from django.db import router, transaction
from django.test.utils import override_settings
from django.utils import timezone
from django.utils.text import slugify
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry import features
from sentry.ai_monitoring.conversation_titles import (
    clamp_conversation_id_for_storage,
    conversation_id_hash,
)
from sentry.ai_monitoring.models import AIConversationMetadata
from sentry.auth.access import RpcBackedAccess
from sentry.auth.services.auth.model import RpcAuthState, RpcMemberSsoState
from sentry.constants import SentryAppInstallationStatus, SentryAppStatus
from sentry.data_secrecy.models.data_access_grant import DataAccessGrant
from sentry.discover.models import DiscoverSavedQuery
from sentry.event_manager import EventManager
from sentry.explore.models import (
    ExploreSavedFormula,
    ExploreSavedQuery,
    ExploreSavedQueryDataset,
    ExploreSavedVariable,
    KindItemTypes,
    ParamItemTypes,
)
from sentry.grouping.grouptype import ErrorGroupType
from sentry.hybridcloud.models.outbox import CellOutbox, ControlOutbox, outbox_context
from sentry.hybridcloud.models.webhookpayload import WebhookPayload
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.logic import (
    DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER,
    get_alert_resolution,
    query_datasets_to_type,
)
from sentry.incidents.models.alert_rule import (
    AlertRule,
    AlertRuleDetectionType,
    AlertRuleProjects,
    AlertRuleSeasonality,
    AlertRuleThresholdType,
)
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.integrations.models.data_forwarder import DataForwarder
from sentry.integrations.models.doc_integration import DocIntegration
from sentry.integrations.models.doc_integration_avatar import DocIntegrationAvatar
from sentry.integrations.models.external_actor import ExternalActor
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.models.gcp_service_account import GcpServiceAccount
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.integration_external_project import IntegrationExternalProject
from sentry.integrations.models.integration_feature import (
    Feature,
    IntegrationFeature,
    IntegrationTypes,
)
from sentry.integrations.models.jira_connect_client_key import JiraConnectClientKey
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.types import ExternalProviders
from sentry.integrations.utils.hostname import instance_hostname
from sentry.investigations.models import (
    InvestigationOrchestrationCommand,
    InvestigationOrchestrationEvent,
    InvestigationOrchestrationRun,
    WorkflowNodeRun,
    WorkflowRun,
)
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.action_log.types import GroupActionType, GroupActorType
from sentry.issues.grouptype import get_group_type_by_type_id
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.issues.models.groupderiveddata import GroupDerivedData
from sentry.issues.models.issuemergeoperation import IssueMergeOperation, IssueUnmergeOperation
from sentry.models.activity import Activity
from sentry.models.apiapplication import ApiApplication
from sentry.models.apidevicecode import ApiDeviceCode
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.models.artifactbundle import ArtifactBundle
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.avatars.organization_avatar import OrganizationAvatar
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.commitcomparison import CommitComparison
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.custominboundfilter import CustomInboundFilter, DataType
from sentry.models.dashboard import Dashboard, DashboardFavoriteUser
from sentry.models.dashboard_widget import (
    DashboardWidget,
    DashboardWidgetDisplayTypes,
    DashboardWidgetQuery,
)
from sentry.models.debugfile import ProjectDebugFile
from sentry.models.environment import Environment
from sentry.models.files.control_file import ControlFile
from sentry.models.files.file import File
from sentry.models.group import Group
from sentry.models.grouphistory import GroupHistory
from sentry.models.grouplink import GroupLink
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.groupowner import GroupOwner, GroupOwnerType
from sentry.models.grouprelease import GroupRelease
from sentry.models.groupresolution import GroupResolution
from sentry.models.groupsearchview import GroupSearchView
from sentry.models.groupsubscription import GroupSubscription
from sentry.models.organization import Organization
from sentry.models.organizationcontributors import OrganizationContributors
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmemberinvite import OrganizationMemberInvite
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.organizationslugreservation import OrganizationSlugReservation
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.models.project import Project
from sentry.models.projectbookmark import ProjectBookmark
from sentry.models.projectcodeowners import ProjectCodeOwners
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.models.pullrequest import PullRequestCommit
from sentry.models.release import Release, ReleaseStatus
from sentry.models.releasecommit import ReleaseCommit
from sentry.models.releaseenvironment import ReleaseEnvironment
from sentry.models.releasefile import ReleaseFile, update_artifact_index
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.repository import Repository
from sentry.models.repositorysettings import RepositorySettings
from sentry.models.rule import Rule
from sentry.models.team import Team
from sentry.models.userreport import UserReport
from sentry.models.weeklyreportprojectexclusion import WeeklyReportProjectExclusion
from sentry.notebooks.models import (
    Notebook,
    NotebookActionRequest,
    NotebookBlock,
    NotebookBlockExecution,
    NotebookBlockExecutionProject,
    NotebookComment,
    NotebookFavoriteUser,
    NotebookProject,
    NotebookSeen,
    NotebookWorkflowRun,
)
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxActorType, InboxItemEvent
from sentry.notifications.models.notificationaction import (
    ActionService,
    ActionTarget,
    ActionTrigger,
    NotificationAction,
)
from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.models.notificationsettingprovider import NotificationSettingProvider
from sentry.organizations.services.organization import RpcOrganization, RpcUserOrganizationContext
from sentry.preprod.models import (
    InstallablePreprodArtifact,
    PreprodArtifact,
    PreprodArtifactMobileAppInfo,
    PreprodArtifactSizeComparison,
    PreprodArtifactSizeMetrics,
    PreprodBuildConfiguration,
    PreprodComparisonApproval,
    PreprodSnapshotComparison,
    PreprodSnapshotMetrics,
)
from sentry.replays.models import DeletionJobStatus, ReplayDeletionJobModel
from sentry.security.models.exposedtokenpartnerfinding import ExposedTokenPartnerFinding
from sentry.seer.autofix.constants import CodingAgentStatus
from sentry.seer.models.agent_write_grant import SeerAgentWriteGrant
from sentry.seer.models.autofix_issue_data import SeerAutofixIssueData
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.models.run import (
    SeerAgentRun,
    SeerRun,
    SeerRunCodingAgentHandoff,
    SeerRunPullRequest,
    SeerRunType,
)
from sentry.seer.models.workflow import (
    SEER_CONFIGURABLE_WORKFLOW_STRATEGIES,
    SeerWorkflowConfig,
    SeerWorkflowConfigProject,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
)
from sentry.seer.workflows.base import ConfigUpdate, LockedConfig, SelectedMonitors
from sentry.seer.workflows.definitions import get_definition
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.sentry_apps.installations import (
    SentryAppInstallationCreator,
    SentryAppInstallationTokenCreator,
)
from sentry.sentry_apps.logic import SentryAppCreator
from sentry.sentry_apps.models.platformexternalissue import PlatformExternalIssue
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_avatar import SentryAppAvatar
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.models.sentry_app_installation_for_provider import (
    SentryAppInstallationForProvider,
)
from sentry.sentry_apps.models.servicehook import ServiceHook, ServiceHookProject
from sentry.sentry_apps.services.hook import hook_service
from sentry.sentry_apps.token_exchange.grant_exchanger import GrantExchanger
from sentry.service_accounts.models import (
    ServiceAccount,
    ServiceAccountProject,
    ServiceAccountToken,
)
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.signals import project_created
from sentry.silo.base import SiloMode
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscriptionDataSourceHandler, SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import bulk_create_snuba_subscriptions, create_snuba_query
from sentry.telemetry_classifiers import types as telemetry_classifier_types
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.tempest.models import MessageType as TempestMessageType
from sentry.tempest.models import TempestCredentials
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.types.activity import ActivityType
from sentry.types.actor import Actor
from sentry.types.cell import Cell, get_cell_by_name, get_local_cell
from sentry.types.token import AuthTokenType
from sentry.uptime.models import (
    IntervalSecondsLiteral,
    SupportedHTTPMethodsLiteral,
    UptimeSubscription,
    UptimeSubscriptionRegion,
)
from sentry.users.models.identity import (
    Identity,
    IdentityProvider,
    IdentityStatus,
    OrganizationIdentity,
)
from sentry.users.models.user import User
from sentry.users.models.user_avatar import UserAvatar
from sentry.users.models.user_option import UserOption
from sentry.users.models.useremail import UserEmail
from sentry.users.models.userpermission import UserPermission
from sentry.users.models.userrole import UserRole
from sentry.users.services.user import RpcUser
from sentry.utils import loremipsum
from sentry.workflow_engine.models import (
    Action,
    ActionAlertRuleTriggerAction,
    AlertRuleDetector,
    AlertRuleWorkflow,
    DataCondition,
    DataConditionAlertRuleTrigger,
    DataConditionGroup,
    DataConditionGroupAction,
    DataSource,
    DataSourceDetector,
    Detector,
    DetectorState,
    DetectorWorkflow,
    IncidentGroupOpenPeriod,
    Workflow,
    WorkflowDataConditionGroup,
)
from sentry.workflow_engine.models.detector_group import DetectorGroup
from sentry.workflow_engine.registry import data_source_type_registry
from sentry.workflow_engine.types import (
    ALL_PROJECTS_DETECTOR_NAME,
    ActionInvocation,
    WorkflowEventData,
)
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from social_auth.models import UserSocialAuth

if TYPE_CHECKING:
    from django.contrib.sessions.backends.base import SessionBase
    from django.http import HttpRequest

    from sentry.integrations.models.data_forwarder_project import DataForwarderProject
    from sentry.models.distribution import Distribution
    from sentry.models.projectkey import ProjectKey
    from sentry.models.pullrequest import PullRequest, PullRequestComment


class EventType(Enum):
    ERROR = "error"
    DEFAULT = "default"


def get_fixture_path(*parts: str) -> str:
    path = os.path.realpath(__file__)
    for _ in range(4):  # src/sentry/testutils/{__file__}
        path = os.path.dirname(path)
    return os.path.join(path, "fixtures", *parts)


def make_sentence(words: int | None = None) -> str:
    if words is None:
        words = int(random.weibullvariate(8, 3))
    return " ".join(random.choice(loremipsum.words) for _ in range(words))


def make_word(words: int | None = None) -> str:
    if words is None:
        words = int(random.weibullvariate(8, 3))
    return random.choice(loremipsum.words)


DEFAULT_EVENT_DATA = {
    "extra": {
        "loadavg": [0.97607421875, 0.88330078125, 0.833984375],
        "sys.argv": [
            "/Users/dcramer/.virtualenvs/sentry/bin/raven",
            "test",
            "https://ebc35f33e151401f9deac549978bda11:f3403f81e12e4c24942d505f086b2cad@sentry.io/1",
        ],
        "user": "dcramer",
    },
    "modules": {"raven": "3.1.13"},
    "request": {
        "cookies": {},
        "data": {},
        "env": {},
        "headers": {},
        "method": "GET",
        "query_string": "",
        "url": "http://example.com",
    },
    "stacktrace": {
        "frames": [
            {
                "abs_path": "www/src/sentry/models/foo.py",
                "context_line": "                        string_max_length=self.string_max_length)",
                "filename": "sentry/models/foo.py",
                "function": "build_msg",
                "in_app": True,
                "lineno": 29,
                "module": "raven.base",
                "post_context": [
                    "                },",
                    "            })",
                    "",
                    "        if 'stacktrace' in data:",
                    "            if self.include_paths:",
                ],
                "pre_context": [
                    "",
                    "            data.update({",
                    "                'stacktrace': {",
                    "                    'frames': get_stack_info(frames,",
                    "                        list_max_length=self.list_max_length,",
                ],
                "vars": {
                    "culprit": "raven.scripts.runner",
                    "date": "datetime.datetime(2013, 2, 14, 20, 6, 33, 479471)",
                    "event_id": "598fb19363e745ec8be665e6ba88b1b2",
                    "event_type": "raven.events.Message",
                    "frames": "<generator object iter_stack_frames at 0x103fef050>",
                    "handler": "<raven.events.Message object at 0x103feb710>",
                    "k": "logentry",
                    "public_key": None,
                    "result": {
                        "logentry": "{'message': 'This is a test message generated using ``raven test``', 'params': []}"
                    },
                    "self": "<raven.base.Client object at 0x104397f10>",
                    "stack": True,
                    "tags": None,
                    "time_spent": None,
                },
            },
            {
                "abs_path": "/Users/dcramer/.virtualenvs/sentry/lib/python2.7/site-packages/raven/base.py",
                "context_line": "                        string_max_length=self.string_max_length)",
                "filename": "raven/base.py",
                "function": "build_msg",
                "in_app": False,
                "lineno": 290,
                "module": "raven.base",
                "post_context": [
                    "                },",
                    "            })",
                    "",
                    "        if 'stacktrace' in data:",
                    "            if self.include_paths:",
                ],
                "pre_context": [
                    "",
                    "            data.update({",
                    "                'stacktrace': {",
                    "                    'frames': get_stack_info(frames,",
                    "                        list_max_length=self.list_max_length,",
                ],
                "vars": {
                    "culprit": "raven.scripts.runner",
                    "date": "datetime.datetime(2013, 2, 14, 20, 6, 33, 479471)",
                    "event_id": "598fb19363e745ec8be665e6ba88b1b2",
                    "event_type": "raven.events.Message",
                    "frames": "<generator object iter_stack_frames at 0x103fef050>",
                    "handler": "<raven.events.Message object at 0x103feb710>",
                    "k": "logentry",
                    "public_key": None,
                    "result": {
                        "logentry": "{'message': 'This is a test message generated using ``raven test``', 'params': []}"
                    },
                    "self": "<raven.base.Client object at 0x104397f10>",
                    "stack": True,
                    "tags": None,
                    "time_spent": None,
                },
            },
        ]
    },
    "tags": [],
    "platform": "python",
}

default_detector_config_data = {MetricIssue.slug: {"detection_type": "static"}}


def _patch_artifact_manifest(
    path: str,
    org: str | None = None,
    release: str | None = None,
    project: str | None = None,
    extra_files: Mapping[str, str | bytes] | None = None,
) -> str:
    with open(path, "rb") as fp:
        manifest = orjson.loads(fp.read())
    if org:
        manifest["org"] = org
    if release:
        manifest["release"] = release
    if project:
        manifest["project"] = project
    for path in extra_files or {}:
        manifest["files"][path] = {"url": path}
    return orjson.dumps(manifest).decode()


def _set_sample_rate_from_error_sampling(normalized_data: MutableMapping[str, Any]) -> None:
    """Set 'sample_rate' on normalized_data if contexts.error_sampling.client_sample_rate is present and valid."""
    client_sample_rate = None
    try:
        client_sample_rate = (
            normalized_data.get("contexts", {}).get("error_sampling", {}).get("client_sample_rate")
        )
    except Exception:
        pass
    if client_sample_rate:
        try:
            normalized_data["sample_rate"] = float(client_sample_rate)
        except Exception:
            pass


# TODO(dcramer): consider moving to something more scalable like factoryboy
class Factories:
    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook(
        organization: Organization, created_by: User | None = None, **kwargs: Any
    ) -> Notebook:
        return Notebook.objects.create(
            organization=organization,
            created_by_id=created_by.id if created_by else None,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_project(notebook: Notebook, project: Project) -> NotebookProject:
        return NotebookProject.objects.create(notebook=notebook, project=project)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_favorite(notebook: Notebook, user: User) -> NotebookFavoriteUser:
        return NotebookFavoriteUser.objects.create(notebook=notebook, user_id=user.id)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_seen(notebook: Notebook, user: User, **kwargs: Any) -> NotebookSeen:
        return NotebookSeen.objects.create(notebook=notebook, user_id=user.id, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_comment(
        notebook: Notebook,
        author: User | None = None,
        block: NotebookBlock | None = None,
        body: str = "A comment",
    ) -> NotebookComment:
        return NotebookComment.objects.create(
            notebook=notebook,
            block=block,
            author_id=author.id if author else None,
            body=body,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_action_request(
        notebook: Notebook, producer_revision: int = 0, key: str = "action-request", **kwargs: Any
    ) -> NotebookActionRequest:
        kwargs.setdefault("title", "An action request")
        kwargs.setdefault("rationale", "Because it helps.")
        return NotebookActionRequest.objects.create(
            notebook=notebook, producer_revision=producer_revision, key=key, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_block(
        notebook: Notebook, position: int = 0, kind: str = "text", **kwargs: Any
    ) -> NotebookBlock:
        return NotebookBlock.objects.create(
            notebook=notebook, position=position, kind=kind, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_block_execution(
        block: NotebookBlock, **kwargs: Any
    ) -> NotebookBlockExecution:
        return NotebookBlockExecution.objects.create(block=block, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_block_execution_project(
        execution: NotebookBlockExecution, project: Project
    ) -> NotebookBlockExecutionProject:
        return NotebookBlockExecutionProject.objects.create(execution=execution, project=project)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_investigation_orchestration_run(
        investigation: Notebook, **kwargs: Any
    ) -> InvestigationOrchestrationRun:
        return InvestigationOrchestrationRun.objects.create(investigation=investigation, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_legacy_investigation(
        organization: Organization, created_by: User, prompt: str = "Investigate latency"
    ) -> tuple[Notebook, InvestigationOrchestrationRun]:
        source = {"type": "manual", "prompt": prompt}
        notebook = Factories.create_notebook(
            organization=organization, created_by=created_by, title=prompt, source=source
        )
        run = Factories.create_investigation_orchestration_run(
            notebook,
            phase="broad_scan",
            source={**source, "projectScope": {"type": "investigation"}, "seed": {}},
            projection={
                "runId": None,
                "investigationId": str(notebook.id),
                "sourceType": "manual",
                "workflowVersion": 1,
                "generation": 1,
                "phase": "broad_scan",
                "status": "pending",
                "broadScan": {"status": "queued", "summary": None, "error": None},
                "hypotheses": [],
                "report": {
                    "revision": 0,
                    "status": "not_started",
                    "includedHypothesisIds": [],
                    "primaryHypothesisId": None,
                    "currentBlockKey": None,
                    "notebookRevision": 0,
                    "metadata": {"status": "not_started"},
                    "error": None,
                },
                "pendingInput": None,
                "errors": [],
                "heartbeatAt": None,
            },
        )
        return notebook, run

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_workflow_run(
        organization: Organization, user: User, status: str = "running", **kwargs: Any
    ) -> WorkflowRun:
        run_id = uuid4()
        kwargs.setdefault("definition", {"name": "breached_metrics", "notebook": True})
        kwargs.setdefault(
            "checkpoint",
            {
                "id": str(run_id),
                "organization_id": organization.id,
                "execution_identity": {
                    "actor_type": "user",
                    "actor_id": user.id,
                    "organization_id": organization.id,
                },
                "status": status,
            },
        )
        return WorkflowRun.objects.create(
            uuid=run_id,
            organization=organization,
            user_id=user.id,
            request_id=uuid4(),
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_workflow_node_run(
        run: WorkflowRun, node_id: str, state: dict[str, Any], status: str = "succeeded"
    ) -> WorkflowNodeRun:
        node_uuid = uuid4()
        return WorkflowNodeRun.objects.create(
            uuid=node_uuid,
            run=run,
            checkpoint={
                "id": str(node_uuid),
                "node_id": node_id,
                "status": status,
                "workflow_run_id": str(run.uuid),
                "organization_id": run.organization_id,
                "item_index": None,
                "explorer_run_id": None,
                "state": state,
                "attempt": 1,
                "next_check_at": None,
            },
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notebook_workflow_run(notebook: Notebook, run: WorkflowRun) -> NotebookWorkflowRun:
        return NotebookWorkflowRun.objects.create(
            organization_id=notebook.organization_id, run_id=run.uuid, notebook=notebook
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_investigation_orchestration_event(
        orchestration_run: InvestigationOrchestrationRun, **kwargs: Any
    ) -> InvestigationOrchestrationEvent:
        return InvestigationOrchestrationEvent.objects.create(
            orchestration_run=orchestration_run, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_investigation_orchestration_command(
        orchestration_run: InvestigationOrchestrationRun, **kwargs: Any
    ) -> InvestigationOrchestrationCommand:
        return InvestigationOrchestrationCommand.objects.create(
            orchestration_run=orchestration_run, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_organization(
        name: str | None = None,
        owner: User | None = None,
        cell: Cell | str | None = None,
        **kwargs: Any,
    ) -> Organization:
        if not name:
            name = petname.generate(2, " ", letters=10).title()

        with contextlib.ExitStack() as ctx:
            if cell is None or SiloMode.get_current_mode() == SiloMode.MONOLITH:
                cell_name = get_local_cell().name
            else:
                if isinstance(cell, Cell):
                    cell_name = cell.name
                else:
                    cell_obj = get_cell_by_name(cell)  # Verify it exists
                    cell_name = cell_obj.name

                ctx.enter_context(
                    override_settings(SILO_MODE=SiloMode.CELL, SENTRY_LOCAL_CELL=cell_name)
                )

            with outbox_context(flush=False):
                org = Organization.objects.create(name=name, **kwargs)

            with assume_test_silo_mode(SiloMode.CONTROL):
                # Organization mapping creation relies on having a matching org slug reservation
                OrganizationSlugReservation(
                    organization_id=org.id,
                    cell_name=cell_name,
                    user_id=owner.id if owner else -1,
                    slug=org.slug,
                ).save(unsafe_write=True)

            # Manually replicate org data after adding an org slug reservation
            org.handle_async_replication(org.id)

            # Flush remaining organization update outboxes accumulated by org create
            CellOutbox(
                shard_identifier=org.id,
                shard_scope=OutboxScope.ORGANIZATION_SCOPE,
                category=OutboxCategory.ORGANIZATION_UPDATE,
            ).drain_shard()

        if owner:
            Factories.create_member(organization=org, user_id=owner.id, role="owner")
        return org

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_organization_avatar(*args: Any, **kwargs: Any) -> OrganizationAvatar:
        with outbox_runner():
            return OrganizationAvatar.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_org_mapping(org: Organization | None = None, **kwds: Any) -> OrganizationMapping:
        if org:
            kwds.setdefault("organization_id", org.id)
            kwds.setdefault("slug", org.slug)
            kwds.setdefault("name", org.name)
            kwds.setdefault("idempotency_key", uuid4().hex)
            kwds.setdefault("cell_name", "na")
        return OrganizationMapping.objects.create(**kwds)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_member(
        teams: Sequence[Team] | None = None,
        team_roles: Sequence[tuple[Team, str]] | None = None,
        **kwargs: Any,
    ) -> OrganizationMember:
        kwargs.setdefault("role", "member")
        teamRole = kwargs.pop("teamRole", None)

        # user_id will have precedence over user
        user = kwargs.pop("user", None)
        user_id = kwargs.pop("user_id", None)
        if not user_id and user:
            user_id = user.id
        kwargs["user_id"] = user_id

        # inviter_id will have precedence over inviter
        inviter = kwargs.pop("inviter", None)
        inviter_id = kwargs.pop("inviter_id", None)
        if not inviter_id and inviter:
            inviter_id = inviter.id
        kwargs["inviter_id"] = inviter_id

        om = OrganizationMember.objects.create(**kwargs)

        if user_id is not None:
            Factories._drain_user_outboxes(user_id)

        if team_roles:
            for team, role in team_roles:
                Factories.create_team_membership(team=team, member=om, role=role)
        elif teams:
            for team in teams:
                Factories.create_team_membership(team=team, member=om, role=teamRole)
        return om

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_member_invite(
        organization: Organization | None = None,
        email: str | None = None,
        **kwargs: Any,
    ) -> OrganizationMemberInvite:
        if organization is None:
            organization = Factories.create_organization()
        if email is None:
            email = f"{petname.generate().title()}@email.com"
        om = OrganizationMember.objects.create(organization=organization)
        return OrganizationMemberInvite.objects.create(
            organization=organization, organization_member_id=om.id, email=email, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_team_membership(
        team: Team,
        member: OrganizationMember | None = None,
        user: User | None = None,
        role: str | None = None,
    ) -> OrganizationMemberTeam:
        if member is None:
            if user is not None:
                user_id = user.id
            else:
                user_id = None
            member, created = OrganizationMember.objects.get_or_create(
                user_id=user_id,
                organization=team.organization,
                defaults={"role": "member"},
            )
            if created and member.user_id is not None:
                Factories._drain_user_outboxes(member.user_id)

        return OrganizationMemberTeam.objects.create(
            team=team, organizationmember=member, is_active=True, role=role
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def _drain_user_outboxes(user_id: int) -> None:
        # A new member's row on the cell lacks its user's details until these outboxes drain
        pending_user_outboxes = ControlOutbox.objects.filter(
            shard_scope=OutboxScope.USER_SCOPE, shard_identifier=user_id
        )
        outbox_per_cell = {outbox.cell_name: outbox for outbox in pending_user_outboxes}
        for outbox in outbox_per_cell.values():
            outbox.drain_shard()

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_api_key(organization: Organization, **kwargs: Any) -> ApiKey:
        return ApiKey.objects.create(organization_id=organization.id, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_api_application(owner: User, **kwargs: Any) -> ApiApplication:
        kwargs.setdefault("name", "Example App")
        kwargs.setdefault("redirect_uris", "https://example.com/callback")
        return ApiApplication.objects.create(owner=owner, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_api_device_code(application: ApiApplication, **kwargs: Any) -> ApiDeviceCode:
        return ApiDeviceCode.objects.create(application=application, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_auth_provider(**kwargs: Any) -> AuthProvider:
        return AuthProvider.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_auth_identity(**kwargs: Any) -> AuthIdentity:
        return AuthIdentity.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_user_auth_token(
        user: User, scope_list: list[str] | None = None, **kwargs: Any
    ) -> ApiToken:
        if scope_list is None:
            scope_list = []
        return ApiToken.objects.create(
            user=user,
            scope_list=scope_list,
            token_type=AuthTokenType.USER,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_org_auth_token(*args: Any, **kwargs: Any) -> OrgAuthToken:
        return OrgAuthToken.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_exposed_token_partner_finding(**kwargs: Any) -> ExposedTokenPartnerFinding:
        kwargs.setdefault("partner", "truffle")
        kwargs.setdefault("finding_id", uuid.uuid4().hex)
        kwargs.setdefault("token_type", "sntrys_")
        kwargs.setdefault("hashes", [uuid.uuid4().hex + uuid.uuid4().hex])
        kwargs.setdefault("url", "https://example.com/repo")
        kwargs.setdefault("source", "github")
        return ExposedTokenPartnerFinding.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_service_account_token(*args: Any, **kwargs: Any) -> ServiceAccountToken:
        return ServiceAccountToken.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_team(organization: Organization, **kwargs: Any) -> Team:
        if not kwargs.get("name"):
            kwargs["name"] = petname.generate(2, " ", letters=10).title()
        if not kwargs.get("slug"):
            kwargs["slug"] = slugify(str(kwargs["name"]))
        members = kwargs.pop("members", None)

        team = Team.objects.create(organization=organization, **kwargs)
        if members:
            for user in members:
                Factories.create_team_membership(team=team, user=user)
        return team

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_environment(project: Project, **kwargs: Any) -> Environment:
        name = kwargs.get("name", petname.generate(3, " ", letters=10)[:64])

        organization = kwargs.get("organization")
        organization_id = organization.id if organization else project.organization_id

        env = Environment.objects.create(organization_id=organization_id, name=name)
        env.add_project(project, is_hidden=kwargs.get("is_hidden"))
        return env

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project(
        organization: Organization | None = None,
        teams: Sequence[Team] | None = None,
        fire_project_created: bool = False,
        create_default_detectors: bool = True,
        **kwargs: Any,
    ) -> Project:
        from sentry.workflow_engine.receivers.project_detectors import (
            disable_default_detector_creation,
        )

        if not kwargs.get("name"):
            kwargs["name"] = petname.generate(2, " ", letters=10).title()
        if not kwargs.get("slug"):
            kwargs["slug"] = slugify(str(kwargs["name"]))
        if not organization and teams:
            organization = teams[0].organization

        with (
            disable_default_detector_creation()
            if not create_default_detectors
            else contextlib.nullcontext()
        ):
            with transaction.atomic(router.db_for_write(Project)):
                if organization is not None:
                    project = Project.objects.create(organization=organization, **kwargs)
                else:
                    assert "organization_id" in kwargs
                    project = Project.objects.create(**kwargs)
                if teams:
                    for team in teams:
                        project.add_team(team)
                if fire_project_created:
                    project_created.send(
                        project=project, user=AnonymousUser(), default_rules=True, sender=Factories
                    )

        return project

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_data_access_grant(**kwargs: Any) -> DataAccessGrant:
        return DataAccessGrant.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project_bookmark(project: Project, user: User) -> ProjectBookmark:
        return ProjectBookmark.objects.create(project_id=project.id, user_id=user.id)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_replay_deletion_job(
        project: Project,
        range_start: datetime,
        range_end: datetime,
        status: str = DeletionJobStatus.PENDING,
        query: str = "",
        environments: list[str] | None = None,
    ) -> ReplayDeletionJobModel:
        return ReplayDeletionJobModel.objects.create(
            organization_id=project.organization_id,
            project_id=project.id,
            range_start=range_start,
            range_end=range_end,
            status=status,
            query=query,
            environments=environments or [],
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_ai_conversation_metadata(
        project: Project,
        conversation_id: str,
        title: str | None = None,
        title_source_timestamp: datetime | None = None,
    ) -> AIConversationMetadata:
        return AIConversationMetadata.objects.create(
            project_id=project.id,
            conversation_id=clamp_conversation_id_for_storage(conversation_id),
            conversation_id_hash=conversation_id_hash(conversation_id),
            title=title,
            title_source_timestamp=title_source_timestamp,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project_rule(
        project: Project,
        action_data: list[dict[str, Any]] | None = None,
        condition_data: list[dict[str, Any]] | None = None,
        name: str = "Test Alert",
        action_match: str = "all",
        filter_match: str = "all",
        frequency: int = 30,
        **kwargs: Any,
    ) -> Rule:
        action_data = action_data or [
            {
                "id": "sentry.rules.actions.notify_event_service.NotifyEventServiceAction",
                "service": "webhooks",
                "name": "Send a notification via webhooks",
            },
        ]
        condition_data = condition_data or [
            {
                "id": "sentry.rules.conditions.first_seen_event.FirstSeenEventCondition",
                "name": "A new issue is created",
            },
            {
                "id": "sentry.rules.conditions.every_event.EveryEventCondition",
                "name": "The event occurs",
            },
        ]
        data = {
            "conditions": condition_data,
            "action_match": action_match,
            "filter_match": filter_match,
            "frequency": frequency,
            "actions": action_data,
        }
        return Rule.objects.create(
            label=name,
            project=project,
            data=data,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_slack_project_rule(
        project: Project,
        integration_id: int | str,
        channel_id: str | None = None,
        channel_name: str | None = None,
    ) -> Rule:
        action_data = [
            {
                "id": "sentry.rules.actions.notify_event.SlackNotifyServiceAction",
                "name": "Send a Slack notification",
                "workspace": integration_id,
                "channel_id": channel_id or "123453",
                "channel": channel_name or "#general",
            }
        ]
        return Factories.create_project_rule(project, action_data)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project_key(project: Project, **kwargs: Any) -> ProjectKey:
        if kwargs:
            return project.key_set.create(**kwargs)
        return project.key_set.get_or_create()[0]

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project_custom_inbound_filter(
        project: Project,
        name: str = "Custom inbound filter",
        active: bool = True,
        data_type: str = DataType.ERROR,
        conditions: list[dict[str, object]] | None = None,
        legacy_filter: str | None = None,
        notes: str | None = None,
        updated_by_id: int | None = None,
    ) -> CustomInboundFilter:
        if conditions is None:
            conditions = [{"type": "release", "value": ["1.*"]}]

        return CustomInboundFilter.objects.create(
            project=project,
            name=name,
            active=active,
            data_type=data_type,
            conditions=conditions,
            legacy_filter=legacy_filter,
            notes=notes,
            updated_by_id=updated_by_id,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_tempest_credentials(
        project: Project,
        created_by: User | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        message: str = "",
        message_type: str | None = None,
        latest_fetched_item_id: str | None = None,
    ) -> TempestCredentials:
        if client_id is None:
            client_id = str(uuid4())
        if client_secret is None:
            client_secret = str(uuid4())
        if message_type is None:
            message_type = TempestMessageType.ERROR

        return TempestCredentials.objects.create(
            project=project,
            created_by_id=created_by.id if created_by else None,
            client_id=client_id,
            client_secret=client_secret,
            message=message,
            message_type=message_type,
            latest_fetched_item_id=latest_fetched_item_id,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_release(
        project: Project,
        user: User | None = None,
        version: str | None = None,
        date_added: datetime | None = None,
        additional_projects: Sequence[Project] | None = None,
        environments: Sequence[Environment] | None = None,
        date_released: datetime | None = None,
        adopted: datetime | None = None,
        unadopted: datetime | None = None,
        status: int | None = ReleaseStatus.OPEN,
    ) -> Release:
        if version is None:
            version = hexlify(os.urandom(20)).decode()

        if date_added is None:
            date_added = timezone.now()

        if additional_projects is None:
            additional_projects = []

        release = Release.objects.create(
            version=version,
            organization_id=project.organization_id,
            date_added=date_added,
            date_released=date_released,
            status=status,
        )

        release.add_project(project)
        for additional_project in additional_projects:
            release.add_project(additional_project)

        for environment in environments or []:
            ReleaseEnvironment.objects.create(
                organization=project.organization, release=release, environment=environment
            )
            for project in [project, *additional_projects]:
                ReleaseProjectEnvironment.objects.create(
                    project=project,
                    release=release,
                    environment=environment,
                    adopted=adopted,
                    unadopted=unadopted,
                )

        Activity.objects.create(
            type=ActivityType.RELEASE.value,
            project=project,
            ident=Activity.get_version_ident(version),
            user_id=user.id if user else None,
            data={"version": version},
        )

        # add commits
        if user:
            author = Factories.create_commit_author(project=project, user=user)
            repo = Factories.create_repo(project, name=f"organization-{project.slug}")
            commit = Factories.create_commit(
                project=project,
                repo=repo,
                author=author,
                release=release,
                key="deadbeef",
                message="placeholder commit message",
            )

            release.update(authors=[str(author.id)], commit_count=1, last_commit_id=commit.id)

        return release

    @staticmethod
    def create_group_release(project: Project, group: Group, release: Release) -> GroupRelease:
        return GroupRelease.objects.create(
            project_id=project.id,
            group_id=group.id,
            release_id=release.id,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_release_file(
        release_id: int,
        file: File | None = None,
        name: str | None = None,
        dist_id: int | None = None,
    ) -> ReleaseFile:
        if file is None:
            file = Factories.create_file(
                name="log.txt",
                size=32,
                headers={"Content-Type": "text/plain"},
                checksum="dc1e3f3e411979d336c3057cce64294f3420f93a",
            )

        if name is None:
            name = file.name

        organization_id = Release.objects.get(pk=release_id).organization.id

        return ReleaseFile.objects.create(
            organization_id=organization_id,
            release_id=release_id,
            name=name,
            file=file,
            dist_id=dist_id,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_artifact_bundle_zip(
        org: str | None = None,
        release: str | None = None,
        project: str | None = None,
        extra_files: Mapping[str, str | bytes] | None = None,
        fixture_path: str = "artifact_bundle",
    ) -> bytes:
        bundle = io.BytesIO()
        bundle_dir = get_fixture_path(fixture_path)
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zipf:
            for path, content in (extra_files or {}).items():
                zipf.writestr(path, content)
            for path, _, files in os.walk(bundle_dir):
                for filename in files:
                    fullpath = os.path.join(path, filename)
                    relpath = os.path.relpath(fullpath, bundle_dir)
                    if filename == "manifest.json":
                        manifest = _patch_artifact_manifest(
                            fullpath, org, release, project, extra_files
                        )
                        zipf.writestr(relpath, manifest)
                    else:
                        zipf.write(fullpath, relpath)

        return bundle.getvalue()

    @classmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_release_archive(
        cls, org: str, release: str, project: str | None = None, dist: Distribution | None = None
    ) -> ReleaseFile | None:
        bundle = cls.create_artifact_bundle_zip(org, release, project)
        file = File.objects.create(name="release-artifacts.zip")
        file.putfile(ContentFile(bundle))
        release_obj = Release.objects.get(organization__slug=org, version=release)
        return update_artifact_index(release_obj, dist, file)

    @classmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_artifact_bundle(
        cls,
        org: Organization,
        bundle_id: uuid.UUID | None = None,
        artifact_count: int = 0,
        fixture_path: str = "artifact_bundle_debug_ids",
        date_uploaded: datetime | None = None,
        date_last_modified: datetime | None = None,
        indexing_state: int | None = None,
        use_objectstore: bool | None = None,
        payload: bytes | None = None,
    ) -> ArtifactBundle:
        if date_uploaded is None:
            date_uploaded = timezone.now()

        if payload is None:
            payload = cls.create_artifact_bundle_zip(org.slug, fixture_path=fixture_path)
        if use_objectstore is None:
            use_objectstore = features.has(
                "organizations:objectstore-artifact-bundles-exclusive-write", org
            )
        artifact_bundle = ArtifactBundle(
            organization_id=org.id,
            bundle_id=bundle_id or uuid4(),
            artifact_count=artifact_count,
            date_uploaded=date_uploaded,
            date_last_modified=date_last_modified,
            indexing_state=indexing_state,
        )
        if use_objectstore:
            artifact_bundle.checksum = sha1(payload).hexdigest()
            artifact_bundle.file_size = len(payload)
            artifact_bundle.storage_path = artifact_bundle.get_objectstore_session().put(
                payload, content_type="application/octet-stream"
            )
        else:
            file = File.objects.create(name="artifact-bundle.zip")
            file.putfile(ContentFile(payload))
            artifact_bundle.file = file
        artifact_bundle.save()
        return artifact_bundle

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_code_mapping(
        project: Project,
        repo: Repository | None = None,
        organization_integration: OrganizationIntegration | None = None,
        **kwargs: Any,
    ) -> RepositoryProjectPathConfig:
        kwargs.setdefault("stack_root", "")
        kwargs.setdefault("source_root", "")
        kwargs.setdefault("default_branch", "master")

        if not repo:
            repo = Factories.create_repo(project=project)
        assert organization_integration is not None
        if "project_repository" not in kwargs:
            project_repo, _ = ProjectRepository.objects.get_or_create(
                project=project,
                repository=repo,
                defaults={"source": ProjectRepositorySource.MANUAL},
            )
            kwargs["project_repository"] = project_repo
        return RepositoryProjectPathConfig.objects.create(
            organization_integration_id=organization_integration.id,
            integration_id=organization_integration.integration_id,
            organization_id=organization_integration.organization_id,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_project_repository(
        project: Project,
        repository: Repository,
        source: ProjectRepositorySource = ProjectRepositorySource.MANUAL,
    ) -> ProjectRepository:
        return ProjectRepository.objects.create(
            project=project, repository=repository, source=source
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_project_repository(
        project: Project,
        repository: Repository | None = None,
        repository_id: int | None = None,
        **kwargs: Any,
    ) -> SeerProjectRepository:
        if repository is None and repository_id is not None:
            repository = Repository.objects.get(id=repository_id)
        assert repository is not None, "repository or repository_id is required"
        project_repo, _ = ProjectRepository.objects.get_or_create(
            project=project,
            repository=repository,
            defaults={"source": ProjectRepositorySource.SEER_PREFERENCE},
        )
        return SeerProjectRepository.objects.create(
            project_repository=project_repo,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_repo(
        project: Project,
        name: str | None = None,
        provider: str | None = None,
        integration_id: int | None = None,
        url: str | None = None,
        external_id: str | None = None,
    ) -> Repository:
        repo, _ = Repository.objects.get_or_create(
            organization_id=project.organization_id,
            name=name
            or "{}-{}".format(petname.generate(2, "", letters=10), random.randint(1000, 9999)),
            provider=provider,
            integration_id=integration_id,
            url=url,
            external_id=external_id,
        )
        return repo

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_repository_settings(
        repository: Repository,
        enabled_code_review: bool = False,
        code_review_triggers: list[str] | None = None,
    ) -> RepositorySettings:
        settings, created = RepositorySettings.objects.get_or_create(
            repository=repository,
            defaults={
                "enabled_code_review": enabled_code_review,
                "code_review_triggers": code_review_triggers or [],
            },
        )
        if not created:
            settings.enabled_code_review = enabled_code_review
            settings.code_review_triggers = code_review_triggers or []
            settings.save(update_fields=["enabled_code_review", "code_review_triggers"])
        return settings

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_commit(
        repo: Repository,
        project: Project | None = None,
        author: CommitAuthor | None = None,
        release: Release | None = None,
        message: str | None = None,
        key: str | None = None,
        date_added: datetime | None = None,
    ) -> Commit:
        commit = Commit.objects.get_or_create(
            organization_id=repo.organization_id,
            repository_id=repo.id,
            key=key or sha1(uuid4().hex.encode("utf-8")).hexdigest(),
            defaults={
                "message": message or make_sentence(),
                "author": author
                or Factories.create_commit_author(organization_id=repo.organization_id),
                "date_added": date_added or timezone.now(),
            },
        )[0]

        if release:
            assert project
            ReleaseCommit.objects.create(
                organization_id=repo.organization_id,
                project_id=project.id,
                release=release,
                commit=commit,
                order=1,
            )

        Factories.create_commit_file_change(commit=commit, filename="/models/foo.py")
        Factories.create_commit_file_change(commit=commit, filename="/worsematch/foo.py")
        Factories.create_commit_file_change(commit=commit, filename="/models/other.py")

        return commit

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_commit_author(
        organization_id: int | None = None,
        project: Project | None = None,
        user: User | None = None,
        email: str | None = None,
    ) -> CommitAuthor:
        if email:
            user_email = email
        else:
            user_email = user.email if user else f"{make_word()}@example.com"
        if organization_id is None:
            assert project is not None
            organization_id = project.organization_id
        return CommitAuthor.objects.get_or_create(
            organization_id=organization_id,
            email=user_email,
            defaults={"name": user.name if user else make_word()},
        )[0]

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_pull_request(
        repository_id: int | None = None,
        organization_id: int | None = None,
        key: str | None = None,
        title: str | None = None,
        message: str | None = None,
        author: CommitAuthor | None = None,
    ) -> PullRequest:
        from sentry.models.pullrequest import PullRequest

        assert repository_id is not None
        assert organization_id is not None
        return PullRequest.objects.create(
            repository_id=repository_id,
            organization_id=organization_id,
            key=key or str(uuid4().hex[:8]),
            title=title or make_sentence(),
            message=message or make_sentence(),
            author=author,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_pull_request_comment(
        pull_request: PullRequest,
        external_id: int | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        group_ids: list[int] | None = None,
        comment_type: int | None = None,
        reactions: dict[str, Any] | None = None,
    ) -> PullRequestComment:
        from django.utils import timezone

        from sentry.models.pullrequest import CommentType, PullRequestComment

        if created_at is None:
            created_at = timezone.now()
        if updated_at is None:
            updated_at = created_at
        if group_ids is None:
            group_ids = []
        if comment_type is None:
            comment_type = CommentType.MERGED_PR

        return PullRequestComment.objects.create(
            pull_request=pull_request,
            external_id=external_id or uuid4().int % (10**9),
            created_at=created_at,
            updated_at=updated_at,
            group_ids=group_ids,
            comment_type=comment_type,
            reactions=reactions,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_pull_request_commit(pull_request: PullRequest, commit: Commit) -> PullRequestCommit:
        return PullRequestCommit.objects.create(
            pull_request=pull_request,
            commit=commit,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_commit_file_change(commit: Commit, filename: str) -> tuple[CommitFileChange, bool]:
        return CommitFileChange.objects.get_or_create(
            organization_id=commit.organization_id, commit_id=commit.id, filename=filename, type="M"
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_release_commit(release: Release, commit: Commit, order: int = 1) -> ReleaseCommit:
        return ReleaseCommit.objects.create(
            organization_id=release.organization_id,
            release=release,
            commit=commit,
            order=order,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_user(
        email: str | None = None,
        is_superuser: bool = False,
        is_staff: bool = False,
        is_active: bool = True,
        is_test_user: bool = True,
        **kwargs: Any,
    ) -> User:
        if email is None:
            email = uuid4().hex + "@example.com"

        kwargs.setdefault("username", email)

        user = User(
            email=email, is_superuser=is_superuser, is_staff=is_staff, is_active=is_active, **kwargs
        )
        if kwargs.get("password") is None:
            user.set_password("admin")
        # XXX: while we're using the email_unique field as a db-level constraint on new users with existing emails,
        # we should ignore the email_unique field for any tests that require creating users with the same email
        user.save(is_test_user=is_test_user)

        # UserEmail is created by a signal
        assert UserEmail.objects.filter(user=user, email=email).update(is_verified=True)

        return user

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_useremail(user: User, email: str | None = None, **kwargs: Any) -> UserEmail:
        if not email:
            email = uuid4().hex + "@example.com"

        kwargs.setdefault("is_verified", True)

        useremail = UserEmail(user=user, email=email, **kwargs)
        useremail.save()

        return useremail

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_user_avatar(*args: Any, **kwargs: Any) -> UserAvatar:
        return UserAvatar.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_user_role(*args: Any, **kwargs: Any) -> UserRole:
        return UserRole.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_usersocialauth(
        user: User,
        provider: str | None = None,
        uid: str | None = None,
        extra_data: dict[str, Any] | None = None,
    ) -> UserSocialAuth:
        if not provider:
            provider = "asana"
        if not uid:
            uid = "abc-123"
        if extra_data is None:
            extra_data = {}
        usa = UserSocialAuth(user=user, provider=provider, uid=uid, extra_data=extra_data)
        usa.save()
        return usa

    @staticmethod
    def inject_performance_problems(jobs: list[dict[str, Any]], _: object) -> None:
        for job in jobs:
            job["performance_problems"] = []
            for f in job["data"]["fingerprint"]:
                f_data = f.split("-", 1)
                if len(f_data) < 2:
                    raise ValueError(
                        "Invalid performance fingerprint data. Format must be 'group_type-fingerprint'."
                    )
                group_type = get_group_type_by_type_id(int(f_data[0]))
                perf_fingerprint = f_data[1]

                job["performance_problems"].append(
                    PerformanceProblem(
                        fingerprint=perf_fingerprint,
                        op="db",
                        desc="",
                        type=group_type,
                        parent_span_ids=[],
                        cause_span_ids=[],
                        offender_span_ids=[],
                        evidence_data={},
                        evidence_display=[],
                    )
                )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def store_event(
        data: MutableMapping[str, Any],
        project_id: int,
        assert_no_errors: bool = True,
        default_event_type: EventType | None = None,
        sent_at: datetime | None = None,
    ) -> Event:
        """
        Like `create_event`, but closer to how events are actually
        ingested. Prefer to use this method over `create_event`
        """

        # this creates a basic message event
        if default_event_type == EventType.DEFAULT:
            data.update({"stacktrace": copy.deepcopy(DEFAULT_EVENT_DATA["stacktrace"])})

        # this creates an error event
        elif default_event_type == EventType.ERROR:
            data.update({"exception": [{"value": "BadError"}]})

        manager = EventManager(data, sent_at=sent_at)
        manager.normalize()
        if assert_no_errors:
            errors = manager.get_data().get("errors")
            assert not errors, errors

        normalized_data = manager.get_data()

        _set_sample_rate_from_error_sampling(normalized_data)

        event = None

        # When fingerprint is present on transaction, inject performance problems
        if (
            normalized_data.get("type") == "transaction"
            and normalized_data.get("fingerprint") is not None
        ):
            with mock.patch(
                "sentry.event_manager._detect_performance_problems",
                Factories.inject_performance_problems,
            ):
                event = manager.save(project_id)

        else:
            event = manager.save(project_id)

        if event.groups:
            for group in event.groups:
                group.save()

        if event.group:
            event.group.save()

        return event

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group(project: Project, create_open_period: bool = True, **kwargs: Any) -> Group:
        from sentry.models.group import GroupStatus
        from sentry.models.groupopenperiod import GroupOpenPeriod, should_create_open_periods
        from sentry.testutils.helpers.datetime import before_now
        from sentry.types.group import GroupSubStatus

        kwargs.setdefault("message", "Hello world")
        kwargs.setdefault("data", {})
        if "type" not in kwargs["data"]:
            kwargs["data"].update({"type": "default", "metadata": {"title": kwargs["message"]}})
        if "short_id" not in kwargs:
            kwargs["short_id"] = project.next_short_id()
        if "metadata" in kwargs:
            metadata = kwargs.pop("metadata")
            kwargs["data"].setdefault("metadata", {}).update(metadata)
        if "status" not in kwargs:
            kwargs["status"] = GroupStatus.UNRESOLVED
            kwargs["substatus"] = GroupSubStatus.NEW

        group = Group.objects.create(project=project, **kwargs)
        if create_open_period and should_create_open_periods(group.type):
            open_period = GroupOpenPeriod.objects.create(
                group=group,
                project=project,
                date_started=group.first_seen or before_now(minutes=5),
            )
            if group.status == GroupStatus.RESOLVED:
                open_period.update(
                    date_ended=group.resolved_at if group.resolved_at else timezone.now()
                )

        return group

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_activity(group: Group, *args: Any, **kwargs: Any) -> Activity:
        return Activity.objects.create(group=group, project=group.project, *args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_subscription(group: Group, **kwargs: Any) -> GroupSubscription:
        kwargs.setdefault("project", group.project)
        return GroupSubscription.objects.create(group=group, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_owner(
        group: Group,
        type: int = GroupOwnerType.OWNERSHIP_RULE.value,
        user_id: int | None = None,
        team: Team | None = None,
        **kwargs: Any,
    ) -> GroupOwner:
        return GroupOwner.objects.create(
            group=group,
            project=group.project,
            organization=group.project.organization,
            type=type,
            user_id=user_id,
            team=team,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_issue_merge_operation(
        project: Project, source_group_ids: list[int], destination_group_id: int, **kwargs: Any
    ) -> IssueMergeOperation:
        return IssueMergeOperation.objects.create(
            project=project,
            source_group_ids=source_group_ids,
            destination_group_id=destination_group_id,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_issue_unmerge_operation(
        project: Project, source_group_id: int, group_hashes: list[str], **kwargs: Any
    ) -> IssueUnmergeOperation:
        return IssueUnmergeOperation.objects.create(
            project=project, source_group_id=source_group_id, group_hashes=group_hashes, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_derived_data(group: Group, **kwargs: Any) -> GroupDerivedData:
        return GroupDerivedData.objects.create(group=group, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_action_log_entry(
        group: Group,
        type: GroupActionType | None = None,
        actor_type: GroupActorType | None = None,
        actor_id: int | None = None,
        source: str | None = None,
        data: dict[str, Any] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> GroupActionLogEntry:
        if type is None:
            type = GroupActionType.VIEW
        if actor_type is None:
            actor_type = GroupActorType.SYSTEM
        if actor_id is None:
            actor_id = 1234
        if source is None:
            source = "testutils.factories"
        if data is None:
            data = {}

        return GroupActionLogEntry.objects.create(
            group_id=group.id,
            project_id=group.project.id,
            type=type,
            actor_type=actor_type,
            actor_id=actor_id,
            source=source,
            data=data,
            *args,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_file(**kwargs: Any) -> File:
        return File.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_forwarder(
        organization: Organization, provider: str, config: dict[str, Any], **kwargs: Any
    ) -> DataForwarder:
        return DataForwarder.objects.create(
            organization=organization, provider=provider, config=config, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_forwarder_project(
        data_forwarder: DataForwarder, project: Project, **kwargs: Any
    ) -> DataForwarderProject:
        from sentry.integrations.models.data_forwarder_project import DataForwarderProject

        return DataForwarderProject.objects.create(
            data_forwarder=data_forwarder, project=project, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_file_from_path(path: str, name: str | None = None, **kwargs: Any) -> File:
        if name is None:
            name = os.path.basename(path)

        file = Factories.create_file(name=name, **kwargs)
        with open(path, "rb") as f:
            file.putfile(f)
        return file

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dif_file(
        project: Project,
        debug_id: str | None = None,
        object_name: str | None = None,
        features: list[str] | None = None,
        data: dict[str, Any] | None = None,
        file: File | None = None,
        cpu_name: str | None = None,
        code_id: str | None = None,
        **kwargs: Any,
    ) -> ProjectDebugFile:
        if debug_id is None:
            debug_id = str(uuid4())

        if object_name is None:
            object_name = "%s.dSYM" % debug_id

        if features is not None:
            if data is None:
                data = {}
            data["features"] = features

        if file is None:
            file = Factories.create_file(
                name=object_name,
                size=42,
                headers={"Content-Type": "application/x-mach-binary"},
                checksum="dc1e3f3e411979d336c3057cce64294f3420f93a",
            )

        return ProjectDebugFile.objects.create(
            debug_id=debug_id,
            code_id=code_id,
            project_id=project.id,
            object_name=object_name,
            cpu_name=cpu_name or "x86_64",
            file=file,
            checksum=file.checksum,
            data=data,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dif_from_path(
        path: str, object_name: str | None = None, **kwargs: Any
    ) -> ProjectDebugFile:
        if object_name is None:
            object_name = os.path.basename(path)

        headers = {"Content-Type": "application/x-mach-binary"}
        file = Factories.create_file_from_path(path, name=object_name, headers=headers)
        return Factories.create_dif_file(file=file, object_name=object_name, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def add_user_permission(user: User, permission: str) -> None:
        with outbox_runner():
            UserPermission.objects.create(user=user, permission=permission)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_sentry_app(**kwargs: Any) -> SentryApp:
        published = kwargs.pop("published", False)
        args = Factories._sentry_app_kwargs(**kwargs)
        user = args.pop("user", None)
        app = SentryAppCreator(is_internal=False, **args).run(user=user, request=None)

        if published:
            app.update(status=SentryAppStatus.PUBLISHED)

        return app

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_sentry_app_avatar(*args: Any, **kwargs: Any) -> SentryAppAvatar:
        return SentryAppAvatar.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_internal_integration(**kwargs: Any) -> SentryApp:
        args = Factories._sentry_app_kwargs(**kwargs)
        args["verify_install"] = False
        user = args.pop("user", None)
        app = SentryAppCreator(is_internal=True, **args).run(
            user=user, request=None, skip_default_auth_token=True
        )
        return app

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_internal_integration_token(
        user: User | RpcUser,
        internal_integration: SentryApp | None = None,
        install: SentryAppInstallation | None = None,
        request: HttpRequest | None = None,
    ) -> ApiToken:
        if internal_integration and install:
            raise ValueError("Only one of internal_integration or install arg can be provided")
        elif internal_integration is None and install is None:
            raise ValueError("Must pass in either internal_integration or install arg")

        if internal_integration is not None and install is None:
            # Fetch install from provided or created internal integration
            with assume_test_silo_mode(SiloMode.CONTROL):
                install = SentryAppInstallation.objects.get(
                    sentry_app=internal_integration.id,
                    organization_id=internal_integration.owner_id,
                )
        elif install is None:
            raise AssertionError("unreachable")

        return SentryAppInstallationTokenCreator(sentry_app_installation=install).run(
            user=user, request=request
        )

    @staticmethod
    def _sentry_app_kwargs(**kwargs: Any) -> dict[str, Any]:
        _kwargs = {
            "user": kwargs.get("user", Factories.create_user()),
            "name": kwargs.get("name", petname.generate(2, " ", letters=10).title()),
            "organization_id": kwargs.get(
                "organization_id", kwargs.pop("organization", Factories.create_organization()).id
            ),
            "author": kwargs.get("author", "A Company"),
            "scopes": kwargs.get("scopes", ()),
            "verify_install": kwargs.get("verify_install", True),
            "webhook_url": kwargs.get("webhook_url", "https://example.com/webhook"),
            "events": [],
            "schema": {},
        }

        _kwargs.update(**kwargs)
        return _kwargs

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_sentry_app_installation(
        organization: Organization | None = None,
        slug: str | None = None,
        user: User | None = None,
        status: int | None = None,
        prevent_token_exchange: bool = False,
    ) -> SentryAppInstallation:
        if not organization:
            organization = Factories.create_organization()

        Factories.create_project(organization=organization)

        with assume_test_silo_mode(SiloMode.CONTROL):
            install = SentryAppInstallationCreator(
                slug=(slug or Factories.create_sentry_app(organization=organization).slug),
                organization_id=organization.id,
            ).run(
                user=(user or Factories.create_user()),
                request=None,
            )

            install.status = SentryAppInstallationStatus.INSTALLED if status is None else status
            install.save()
            if not prevent_token_exchange and (
                install.sentry_app.status != SentryAppStatus.INTERNAL
            ):
                assert install.api_grant is not None
                assert install.sentry_app.application is not None
                assert install.sentry_app.proxy_user is not None
                GrantExchanger(
                    install=install,
                    code=install.api_grant.code,
                    client_id=install.sentry_app.application.client_id,
                    user=install.sentry_app.proxy_user,
                ).run()
                install = SentryAppInstallation.objects.get(id=install.id)
        return install

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_sentry_app_installation_for_provider(
        sentry_app_id: int,
        organization_id: int,
        provider: str,
    ) -> SentryAppInstallationForProvider:
        installation = SentryAppInstallation.objects.get(
            sentry_app_id=sentry_app_id, organization_id=organization_id
        )
        return SentryAppInstallationForProvider.objects.create(
            organization_id=organization_id,
            provider=provider,
            sentry_app_installation=installation,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_stacktrace_link_schema() -> dict[str, Any]:
        return {"type": "stacktrace-link", "uri": "/redirect/"}

    @staticmethod
    def create_issue_link_schema() -> dict[str, Any]:
        return {
            "type": "issue-link",
            "link": {
                "uri": "/sentry/issues/link",
                "required_fields": [
                    {
                        "type": "select",
                        "name": "assignee",
                        "label": "Assignee",
                        "uri": "/sentry/members",
                    }
                ],
            },
            "create": {
                "uri": "/sentry/issues/create",
                "required_fields": [
                    {"type": "text", "name": "title", "label": "Title"},
                    {"type": "text", "name": "summary", "label": "Summary"},
                ],
                "optional_fields": [
                    {
                        "type": "select",
                        "name": "points",
                        "label": "Points",
                        "options": [["1", "1"], ["2", "2"], ["3", "3"], ["5", "5"], ["8", "8"]],
                    },
                    {
                        "type": "select",
                        "name": "assignee",
                        "label": "Assignee",
                        "uri": "/sentry/members",
                    },
                ],
            },
        }

    @staticmethod
    def create_alert_rule_action_schema() -> dict[str, Any]:
        return {
            "type": "alert-rule-action",
            "title": "Create Task with App",
            "settings": {
                "type": "alert-rule-settings",
                "uri": "/sentry/alert-rule",
                "required_fields": [
                    {"type": "text", "name": "title", "label": "Title"},
                    {"type": "text", "name": "summary", "label": "Summary"},
                ],
                "optional_fields": [
                    {
                        "type": "select",
                        "name": "points",
                        "label": "Points",
                        "options": [["1", "1"], ["2", "2"], ["3", "3"], ["5", "5"], ["8", "8"]],
                    },
                    {
                        "type": "select",
                        "name": "assignee",
                        "label": "Assignee",
                        "uri": "/sentry/members",
                    },
                ],
            },
        }

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_service_hook(
        actor: User | None = None,
        org: Organization | None = None,
        project: Project | None = None,
        events: list[str] | None = None,
        url: str | None = None,
        project_ids: list[int] | None = None,
        **kwargs: Any,
    ) -> ServiceHook:
        if project:
            if project_ids is not None:
                raise ValueError("Cannot provide both project and project_ids")
            project_ids = [project.id]
        if not actor:
            actor = Factories.create_user()
        if not org:
            if project:
                org = project.organization
            else:
                org = Factories.create_organization(owner=actor)
        if project_ids is None:  # empty list for project_ids is valid and means no project filter
            project_ids = [Factories.create_project(organization=org).id]
        if events is None:
            events = ["event.created"]
        if not url:
            url = "https://example.com/sentry/webhook"

        app_id = kwargs.pop("application_id", None)
        if app_id is None and "application" in kwargs:
            app_id = kwargs["application"].id
        installation_id = kwargs.pop("installation_id", None)
        if installation_id is None and "installation" in kwargs:
            installation_id = kwargs["installation"].id
        hook_id = hook_service.create_service_hook(
            application_id=app_id,
            actor_id=actor.id,
            installation_id=installation_id,
            organization_id=org.id,
            project_ids=project_ids,
            events=events,
            url=url,
        ).id
        return ServiceHook.objects.get(id=hook_id)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_service_hook_project_for_installation(
        project_id: int,
        installation_id: int,
    ) -> ServiceHookProject:
        hook = ServiceHook.objects.get(installation_id=installation_id)
        return ServiceHookProject.objects.create(service_hook_id=hook.id, project_id=project_id)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_sentry_app_feature(
        feature: int | None = None,
        sentry_app: SentryApp | None = None,
        description: str | None = None,
    ) -> IntegrationFeature:
        if not sentry_app:
            sentry_app = Factories.create_sentry_app()

        integration_feature = IntegrationFeature.objects.create(
            target_id=sentry_app.id,
            target_type=IntegrationTypes.SENTRY_APP.value,
            feature=feature or Feature.API,
        )

        if description:
            integration_feature.update(user_description=description)

        return integration_feature

    @staticmethod
    def _doc_integration_kwargs(**kwargs: Any) -> dict[str, Any]:
        _kwargs = {
            "name": kwargs.get("name", petname.generate(2, " ", letters=10).title()),
            "author": kwargs.get("author", "me"),
            "description": kwargs.get("description", "hi im a description"),
            "url": kwargs.get("url", "https://sentry.io"),
            "popularity": kwargs.get("popularity", 1),
            "is_draft": kwargs.get("is_draft", True),
            "metadata": kwargs.get("metadata", {}),
        }
        _kwargs["slug"] = slugify(_kwargs["name"])
        _kwargs.update(**kwargs)
        return _kwargs

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_doc_integration(
        features: Sequence[int] | None = None, has_avatar: bool = False, **kwargs: Any
    ) -> DocIntegration:
        doc = DocIntegration.objects.create(**Factories._doc_integration_kwargs(**kwargs))
        if features:
            Factories.create_doc_integration_features(features=features, doc_integration=doc)
        if has_avatar:
            Factories.create_doc_integration_avatar(doc_integration=doc)
        return doc

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_doc_integration_features(
        features: Sequence[int] | None = None, doc_integration: DocIntegration | None = None
    ) -> list[IntegrationFeature]:
        if not features:
            features = [Feature.API]
        if not doc_integration:
            doc_integration = Factories.create_doc_integration()
        return IntegrationFeature.objects.bulk_create(
            [
                IntegrationFeature(
                    target_id=doc_integration.id,
                    target_type=IntegrationTypes.DOC_INTEGRATION.value,
                    feature=feature,
                )
                for feature in features
            ]
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_doc_integration_avatar(
        doc_integration: DocIntegration | None = None, **kwargs: Any
    ) -> DocIntegrationAvatar:
        if not doc_integration:
            doc_integration = Factories.create_doc_integration()
        photo = ControlFile.objects.create(name="test.png", type="avatar.file")
        photo.putfile(io.BytesIO(b"imaginethiswasphotobytes"))

        return DocIntegrationAvatar.objects.create(
            doc_integration=doc_integration, avatar_type=0, control_file_id=photo.id
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_userreport(
        project: Project, event_id: str | None = None, **kwargs: Any
    ) -> UserReport:
        event = Factories.store_event(
            data={
                "timestamp": datetime.now(UTC).isoformat(),
                "event_id": event_id or "a" * 32,
                "message": "testing",
            },
            project_id=project.id,
        )
        assert event.group is not None

        return UserReport.objects.create(
            group_id=event.group.id,
            event_id=event.event_id,
            project_id=project.id,
            name="Jane Bloggs",
            email="jane@example.com",
            comments="the application crashed",
            **kwargs,
        )

    @staticmethod
    def create_session() -> SessionBase:
        engine = import_module(settings.SESSION_ENGINE)

        session = engine.SessionStore()
        session.save()
        return session

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_platform_external_issue(
        group: Group | None = None,
        service_type: str | None = None,
        display_name: str | None = None,
        web_url: str | None = None,
    ) -> PlatformExternalIssue:
        assert group is not None
        assert service_type is not None
        assert display_name is not None
        assert web_url is not None
        return PlatformExternalIssue.objects.create(
            group_id=group.id,
            project_id=group.project_id,
            service_type=service_type,
            display_name=display_name,
            web_url=web_url,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_resolution(group: Group, release: Release, **kwargs: Any) -> GroupResolution:
        return GroupResolution.objects.create(
            group=group,
            release=release,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_link(
        group: Group,
        linked_id: int,
        linked_type: int | None = None,
        relationship: int | None = None,
        **kwargs: Any,
    ) -> GroupLink:
        return GroupLink.objects.create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=linked_type or GroupLink.LinkedType.commit,
            linked_id=linked_id,
            relationship=relationship or GroupLink.Relationship.references,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_integration_external_issue(
        group: Group | None = None,
        integration: Integration | None = None,
        key: str | None = None,
        **kwargs: Any,
    ) -> ExternalIssue:
        assert group is not None
        assert integration is not None
        assert key is not None
        external_issue = ExternalIssue.objects.create(
            organization_id=group.organization.id, integration_id=integration.id, key=key, **kwargs
        )

        GroupLink.objects.create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.issue,
            linked_id=external_issue.id,
            relationship=GroupLink.Relationship.references,
        )

        return external_issue

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_integration_external_project(
        organization_id: int, integration_id: int, *args: Any, **kwargs: Any
    ) -> IntegrationExternalProject:
        oi = OrganizationIntegration.objects.get(
            organization_id=organization_id, integration_id=integration_id
        )
        return IntegrationExternalProject.objects.create(
            organization_integration_id=oi.id, *args, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_alert_rule(
        organization: Organization,
        projects: Sequence[Project],
        name: str | None = None,
        owner: Actor | None = None,
        query: str = "level:error",
        aggregate: str = "count()",
        time_window: int = 10,
        threshold_period: int = 1,
        environment: Environment | None = None,
        date_added: datetime | None = None,
        query_type: SnubaQuery.Type | None = None,
        dataset: Dataset = Dataset.Events,
        threshold_type: AlertRuleThresholdType = AlertRuleThresholdType.ABOVE,
        resolve_threshold: float | None = None,
        user: User | None = None,
        event_types: Collection[SnubaQueryEventType.EventType] | None = None,
        comparison_delta: int | None = None,
        description: str | None = None,
        sensitivity: str | None = None,
        seasonality: AlertRuleSeasonality | None = None,
        detection_type: AlertRuleDetectionType = AlertRuleDetectionType.STATIC,
    ) -> AlertRule:
        if not name:
            name = petname.generate(2, " ", letters=10).title()

        if query_type is None:
            query_type = query_datasets_to_type[dataset]

        if detection_type == AlertRuleDetectionType.DYNAMIC:
            resolution = timedelta(minutes=time_window)
            seasonality = AlertRuleSeasonality.AUTO
        else:
            resolution = get_alert_resolution(time_window, organization)
            seasonality = None

        if comparison_delta is not None:
            resolution *= DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER
            comparison_delta = int(timedelta(minutes=comparison_delta).total_seconds())
            if detection_type == AlertRuleDetectionType.STATIC:
                detection_type = AlertRuleDetectionType.PERCENT

        snuba_query = create_snuba_query(
            query_type=query_type,
            dataset=dataset,
            query=query,
            aggregate=aggregate,
            time_window=timedelta(minutes=time_window),
            resolution=resolution,
            environment=environment,
            event_types=event_types or (),
        )
        alert_rule = AlertRule(
            organization=organization,
            snuba_query=snuba_query,
            name=name,
            threshold_type=threshold_type.value,
            resolve_threshold=resolve_threshold,
            threshold_period=threshold_period,
            comparison_delta=comparison_delta,
            description=description,
            sensitivity=sensitivity,
            seasonality=seasonality,
            detection_type=detection_type,
        )
        alert_rule.owner = owner
        alert_rule.save()

        AlertRuleProjects.objects.bulk_create(
            [AlertRuleProjects(alert_rule=alert_rule, project=project) for project in projects]
        )
        bulk_create_snuba_subscriptions(
            projects,
            INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query,
        )
        if date_added is not None:
            alert_rule.update(date_added=date_added)

        return alert_rule

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_external_user(user: User, **kwargs: Any) -> ExternalActor:
        kwargs.setdefault("provider", ExternalProviders.GITHUB.value)
        kwargs.setdefault("external_name", "")

        return ExternalActor.objects.create(user_id=user.id, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_external_team(team: Team, **kwargs: Any) -> ExternalActor:
        kwargs.setdefault("provider", ExternalProviders.GITHUB.value)
        kwargs.setdefault("external_name", "@getsentry/ecosystem")

        return ExternalActor.objects.create(team_id=team.id, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_codeowners(
        project: Project, code_mapping: RepositoryProjectPathConfig, **kwargs: Any
    ) -> ProjectCodeOwners:
        kwargs.setdefault("raw", "")

        return ProjectCodeOwners.objects.create(
            project=project, repository_project_path_config=code_mapping, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_slack_integration(
        organization: Organization, external_id: str, **kwargs: Any
    ) -> Integration:
        integration = Integration.objects.create(
            provider="slack",
            name="Team A",
            external_id=external_id,
            metadata={
                "access_token": "xoxp-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "installation_type": "born_as_bot",
            },
        )
        integration.add_organization(organization)
        return integration

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_integration(
        organization: Organization,
        external_id: str,
        oi_params: Mapping[str, Any] | None = None,
        **integration_params: Any,
    ) -> Integration:
        integration = Integration.objects.create(external_id=external_id, **integration_params)
        with outbox_runner():
            organization_integration = integration.add_organization(organization)
            assert organization_integration is not None
        organization_integration.update(**(oi_params or {}))

        return integration

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_jira_connect_client_key(
        integration: Integration, client_key: str
    ) -> JiraConnectClientKey:
        return JiraConnectClientKey.objects.create(integration=integration, client_key=client_key)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_gcp_service_account(
        organization: Organization,
        service_account_email: str,
        **kwargs: Any,
    ) -> GcpServiceAccount:
        return GcpServiceAccount.objects.create(
            organization_id=organization.id,
            service_account_email=service_account_email,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_service_account(
        organization: Organization,
        name: str = "seer-autofix",
        scope_list: Sequence[str] = ("org:read",),
        project_ids: Sequence[int] = (),
        **kwargs: Any,
    ) -> ServiceAccount:
        with outbox_context(transaction.atomic(using=router.db_for_write(ServiceAccount))):
            service_account = ServiceAccount.objects.create(
                organization_id=organization.id,
                name=name,
                scope_list=list(scope_list),
                **kwargs,
            )
            # Tests tell an account's id from its public user id, so keep the two apart.
            if service_account.public_user_id == service_account.id:
                service_account.public_user_id = None
                service_account.save(update_fields=["public_user_id"])
            ServiceAccountProject.objects.bulk_create(
                ServiceAccountProject(service_account=service_account, project_id=project_id)
                for project_id in project_ids
            )
        return service_account

    @staticmethod
    def create_organization_contributor(
        organization: Organization,
        integration: Integration | RpcIntegration,
        external_identifier: str,
        **kwargs: Any,
    ) -> OrganizationContributors:
        kwargs.setdefault("provider", integration.provider)
        kwargs.setdefault("hostname", instance_hostname(integration))

        return OrganizationContributors.objects.create(
            organization=organization,
            external_identifier=external_identifier,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_provider_integration(**integration_params: Any) -> Integration:
        return Integration.objects.create(**integration_params)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_provider_integration_for(
        organization: Organization | RpcOrganization,
        user: User | RpcUser | None,
        **integration_params: Any,
    ) -> tuple[Integration, OrganizationIntegration]:
        integration = Integration.objects.create(**integration_params)
        org_integration = integration.add_organization(organization, user)
        assert org_integration is not None
        return integration, org_integration

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_identity_integration(
        user: User | RpcUser,
        organization: Organization | RpcOrganization,
        integration_params: Mapping[Any, Any],
        identity_params: Mapping[Any, Any],
    ) -> tuple[Integration, OrganizationIntegration, Identity, IdentityProvider]:
        # Avoid common pitfalls in tests
        assert "provider" in integration_params
        assert "external_id" in integration_params
        assert "external_id" in identity_params

        integration = Factories.create_provider_integration(**integration_params)
        identity_provider = Factories.create_identity_provider(integration=integration)
        identity = Factories.create_identity(
            user=user, identity_provider=identity_provider, **identity_params
        )
        organization_integration = integration.add_organization(
            organization_id=organization.id, user=user, default_auth_id=identity.id
        )
        assert organization_integration is not None
        return integration, organization_integration, identity, identity_provider

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_organization_integration(**integration_params: Any) -> OrganizationIntegration:
        return OrganizationIntegration.objects.create(**integration_params)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_identity_provider(
        integration: Integration | None = None,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> IdentityProvider:
        if integration is not None:
            integration_values = dict(
                type=integration.provider,
                external_id=integration.external_id,
            )
            if any((key in kwargs) for key in integration_values):
                raise ValueError(
                    "Values from integration should not be in kwargs: "
                    + repr(list(integration_values.keys()))
                )
            kwargs.update(integration_values)

        return IdentityProvider.objects.create(config=config or {}, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_identity(
        user: User | RpcUser, identity_provider: IdentityProvider, external_id: str, **kwargs: Any
    ) -> Identity:
        return Identity.objects.create(
            external_id=external_id,
            idp=identity_provider,
            user_id=user.id,
            status=IdentityStatus.VALID,
            scopes=[],
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_organization_identity(
        organization: Organization,
        identity: Identity,
    ) -> OrganizationIdentity:
        return OrganizationIdentity.objects.create(
            organization_id=organization.id,
            identity=identity,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_history(
        group: Group,
        status: int,
        release: Release | None = None,
        user_id: int | None = None,
        team_id: int | None = None,
        prev_history_date: datetime | None = None,
        date_added: datetime | None = None,
    ) -> GroupHistory:
        kwargs = {}
        if date_added:
            kwargs["date_added"] = date_added
        return GroupHistory.objects.create(
            organization=group.organization,
            group=group,
            project=group.project,
            release=release,
            user_id=user_id,
            team_id=team_id,
            status=status,
            prev_history_date=prev_history_date,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_comment(
        issue: Group, project: Project, user: User, text: str = "hello world"
    ) -> Activity:
        data = {"text": text}
        return Activity.objects.create(
            project=project,
            group=issue,
            type=ActivityType.NOTE.value,
            user_id=user.id,
            data=data,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_notification_action(
        organization: Organization | None = None,
        projects: list[Project] | None = None,
        **kwargs: Any,
    ) -> NotificationAction:
        if not organization:
            organization = Factories.create_organization()

        if not projects:
            projects = []

        action_kwargs = {
            "organization": organization,
            "type": ActionService.SENTRY_NOTIFICATION,
            "target_type": ActionTarget.USER,
            "target_identifier": "1",
            "target_display": "Sentry User",
            "trigger_type": ActionTrigger.AUDIT_LOG,
            **kwargs,
        }

        action = NotificationAction.objects.create(**action_kwargs)
        action.projects.add(*projects)
        action.save()

        return action

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_notification_setting_option(*args: Any, **kwargs: Any) -> NotificationSettingOption:
        return NotificationSettingOption.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_notification_settings_provider(
        *args: Any, **kwargs: Any
    ) -> NotificationSettingProvider:
        return NotificationSettingProvider.objects.create(*args, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_inbox_item(
        organization: Organization,
        user: User | RpcUser,
        subject_type: str = "issue",
        subject_id: str = "1",
        **kwargs: Any,
    ) -> InboxItem:
        kwargs.setdefault("last_activity_at", timezone.now())
        return InboxItem.objects.create(
            organization=organization,
            user_id=user.id,
            subject_type=subject_type,
            subject_id=subject_id,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_inbox_item_event(
        inbox_item: InboxItem,
        type: str = "issue.user_assigned",
        actor: User | RpcUser | None = None,
        **kwargs: Any,
    ) -> InboxItemEvent:
        kwargs.setdefault("idempotency_key", uuid4().hex)
        return InboxItemEvent.objects.create(
            inbox_item=inbox_item,
            type=type,
            actor_type=InboxActorType.USER if actor else InboxActorType.SYSTEM,
            actor_id=actor.id if actor else None,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_weekly_report_project_exclusion(**kwargs: Any) -> WeeklyReportProjectExclusion:
        return WeeklyReportProjectExclusion.objects.create(**kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_user_option(*args: Any, **kwargs: Any) -> UserOption:
        return UserOption.objects.create(*args, **kwargs)

    @staticmethod
    def create_basic_auth_header(username: str, password: str = "") -> bytes:
        return b"Basic " + b64encode(f"{username}:{password}".encode())

    @staticmethod
    def create_request_access(
        sso_state: RpcMemberSsoState | None = None,
        permissions: list[str] | None = None,
        org_context: RpcUserOrganizationContext | None = None,
        scopes_upper_bound: frozenset[str] | None = frozenset(),
    ) -> RpcBackedAccess:
        if not sso_state:
            sso_state = RpcMemberSsoState()
        if not permissions:
            permissions = []
        if not org_context:
            org_context = RpcUserOrganizationContext()

        auth_state = RpcAuthState(sso_state=sso_state, permissions=permissions)
        return RpcBackedAccess(
            rpc_user_organization_context=org_context,
            auth_state=auth_state,
            scopes_upper_bound=scopes_upper_bound,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_webhook_payload(
        mailbox_name: str, cell_name: str | None, **kwargs: Any
    ) -> WebhookPayload:
        payload_kwargs = {
            "request_method": "POST",
            "request_path": "/extensions/github/webhook/",
            "request_headers": '{"Content-Type": "application/json"}',
            "request_body": "{}",
            **kwargs,
        }
        return WebhookPayload.objects.create(
            mailbox_name=mailbox_name, cell_name=cell_name, **payload_kwargs
        )

    @staticmethod
    def create_uptime_subscription(
        type: str,
        subscription_id: str | None,
        status: UptimeSubscription.Status,
        url: str | None,
        url_domain: str,
        url_domain_suffix: str,
        host_provider_id: str,
        host_provider_name: str,
        interval_seconds: IntervalSecondsLiteral,
        timeout_ms: int,
        method: SupportedHTTPMethodsLiteral,
        headers: Sequence[Sequence[str]],
        body: str | None,
        date_updated: datetime,
        trace_sampling: bool = False,
        assertion: Any | None = None,
    ) -> UptimeSubscription:
        if url is None:
            url = petname.generate().title()
            url = f"http://{url}.com"

        return UptimeSubscription.objects.create(
            type=type,
            subscription_id=subscription_id,
            status=status.value,
            url=url,
            url_domain=url_domain,
            url_domain_suffix=url_domain_suffix,
            host_provider_id=host_provider_id,
            host_provider_name=host_provider_name,
            interval_seconds=interval_seconds,
            timeout_ms=timeout_ms,
            date_updated=date_updated,
            method=method,
            headers=headers,
            body=body,
            trace_sampling=trace_sampling,
            assertion=assertion,
        )

    @staticmethod
    def create_uptime_subscription_region(
        subscription: UptimeSubscription,
        region_slug: str,
        mode: UptimeSubscriptionRegion.RegionMode,
    ) -> UptimeSubscriptionRegion:
        return UptimeSubscriptionRegion.objects.create(
            uptime_subscription=subscription,
            region_slug=region_slug,
            mode=mode,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_telemetry_classifier(
        project: Project | None = None, **kwargs: Any
    ) -> TelemetryClassifier:
        if project is None:
            project = Factories.create_project()
        defaults: dict[str, Any] = {
            "name": petname.generate(2, " ", letters=10).title(),
            "result_attribute": petname.generate(2, "_", letters=10),
            "dataset": telemetry_classifier_types.Dataset.CONVERSATION,
            "filter_query": "",
            "prebuilt_classifier_key": "conversation_user_frustration",
        }
        return TelemetryClassifier.objects.create(project=project, **{**defaults, **kwargs})

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dashboard(
        organization: Organization | None = None,
        title: str | None = None,
        created_by: User | None = None,
        **kwargs: Any,
    ) -> Dashboard:
        if organization is None:
            organization = Factories.create_organization()
        if created_by is None:
            created_by = Factories.create_user()
            Factories.create_member(organization=organization, user=created_by, role="owner")
        if title is None:
            title = petname.generate(2, " ", letters=10).title()
        return Dashboard.objects.create(
            organization=organization, title=title, created_by_id=created_by.id, **kwargs
        )

    @staticmethod
    def explore_apdex_formula_data() -> dict[str, Any]:
        """Payload used by Explore saved-formula API and resolver tests."""
        return copy.deepcopy(
            {
                "name": "formula.custom_apdex",
                "formula": "({count_satisfied} + {count_tolerating} / 2) / count()",
                "description": "A custom version of apdex for testing",
                "unit": None,
                "dataset": "spans",
                "references": [
                    {
                        "name": "count_satisfied",
                        "value": "count_if(`{duration}:<{threshold}`)",
                    },
                    {
                        "name": "count_tolerating",
                        "value": "count_if(`{duration}:>={threshold} and {duration}:<={frustrated}`)",
                    },
                ],
                "params": [
                    {
                        "name": "duration",
                        "type": "column",
                        "order": 0,
                        "value": "",
                    },
                    {
                        "name": "threshold",
                        "type": "number",
                        "order": 1,
                        "value": "",
                    },
                    {
                        "name": "frustrated",
                        "type": "calculation",
                        "order": 2,
                        "value": "{threshold} * 4",
                    },
                ],
            }
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_explore_saved_formula(
        organization: Organization,
        data: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> ExploreSavedFormula:
        payload = Factories.explore_apdex_formula_data() if data is None else dict(data)
        payload.update(kwargs)
        payload["dataset"] = ExploreSavedQueryDataset.get_id_for_type_name(payload["dataset"])
        references = list(payload.pop("references", []))
        params = list(payload.pop("params", []))
        formula = ExploreSavedFormula.objects.create(organization=organization, **payload)
        for reference in references:
            ExploreSavedVariable.objects.create(
                organization=organization,
                name=reference["name"],
                value=reference["value"],
                kind=KindItemTypes.REFERENCE,
                explore_saved_formula=formula,
            )
        for param in params:
            ExploreSavedVariable.objects.create(
                organization=organization,
                name=param["name"],
                value=param["value"],
                param_type=ParamItemTypes.get_id_for_type_name(param["type"]),
                kind=KindItemTypes.PARAM,
                explore_saved_formula=formula,
                order=param["order"],
            )
        return formula

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_explore_saved_query(
        organization: Organization,
        projects: Sequence[Project] = (),
        **kwargs: Any,
    ) -> ExploreSavedQuery:
        kwargs.setdefault("name", petname.generate(2, " ", letters=10).title())
        kwargs.setdefault("query", {"query": [{"fields": ["span.op"], "mode": "samples"}]})
        query = ExploreSavedQuery.objects.create(organization=organization, **kwargs)
        query.set_projects([project.id for project in projects])
        return query

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_group_search_view(
        organization: Organization,
        user_id: int,
        projects: Sequence[Project] = (),
        **kwargs: Any,
    ) -> GroupSearchView:
        kwargs.setdefault("name", petname.generate(2, " ", letters=10).title())
        kwargs.setdefault("query", "is:unresolved")
        kwargs.setdefault("query_sort", "date")
        view = GroupSearchView.objects.create(organization=organization, user_id=user_id, **kwargs)
        view.projects.set(projects)
        return view

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_discover_saved_query(
        organization: Organization,
        projects: Sequence[Project] = (),
        **kwargs: Any,
    ) -> DiscoverSavedQuery:
        kwargs.setdefault("name", petname.generate(2, " ", letters=10).title())
        kwargs.setdefault("query", {"fields": ["count()"]})
        query = DiscoverSavedQuery.objects.create(organization=organization, **kwargs)
        query.set_projects([project.id for project in projects])
        return query

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dashboard_favorite_user(
        dashboard: Dashboard,
        user: User,
        organization: Organization | None = None,
        position: int | None = None,
        **kwargs: Any,
    ) -> DashboardFavoriteUser:
        if organization is None:
            organization = dashboard.organization
        return DashboardFavoriteUser.objects.create(
            dashboard=dashboard,
            user_id=user.id,
            organization=organization,
            position=position,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dashboard_widget(
        dashboard: Dashboard | None = None,
        title: str | None = None,
        display_type: int | None = None,
        **kwargs: Any,
    ) -> DashboardWidget:
        if dashboard is None:
            dashboard = Factories.create_dashboard()
        if display_type is None:
            display_type = DashboardWidgetDisplayTypes.AREA_CHART
        if title is None:
            title = petname.generate(2, " ", letters=10).title()

        return DashboardWidget.objects.create(
            dashboard=dashboard, title=title, display_type=display_type, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_dashboard_widget_query(
        order: int,
        widget: DashboardWidget | None = None,
        name: str | None = None,
        **kwargs: Any,
    ) -> DashboardWidgetQuery:
        if widget is None:
            widget = Factories.create_dashboard_widget()
        if name is None:
            name = petname.generate(2, " ", letters=10).title()
        return DashboardWidgetQuery.objects.create(widget=widget, name=name, order=order, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_workflow(
        name: str | None = None,
        organization: Organization | None = None,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Workflow:
        if organization is None:
            organization = Factories.create_organization()
        if name is None:
            name = petname.generate(2, " ", letters=10).title()
        if config is None:
            config = {}
        return Workflow.objects.create(
            organization=organization, name=name, config=config, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_condition_group(
        organization: Organization | None = None,
        **kwargs: Any,
    ) -> DataConditionGroup:
        if organization is None:
            organization = Factories.create_organization()
        return DataConditionGroup.objects.create(organization=organization, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_workflow_data_condition_group(
        workflow: Workflow | None = None,
        condition_group: DataConditionGroup | None = None,
        **kwargs: Any,
    ) -> WorkflowDataConditionGroup:
        if workflow is None:
            workflow = Factories.create_workflow()

        if not condition_group:
            condition_group = Factories.create_data_condition_group()

        return WorkflowDataConditionGroup.objects.create(
            workflow=workflow, condition_group=condition_group
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_condition(
        condition_group: DataConditionGroup | None = None, **kwargs: Any
    ) -> DataCondition:
        if condition_group is None:
            condition_group = Factories.create_data_condition_group()
        return DataCondition.objects.create(condition_group=condition_group, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_source(
        organization: Organization | None = None,
        source_id: str | None = None,
        type: str | None = None,
        **kwargs: Any,
    ) -> DataSource:
        if organization is None:
            organization = Factories.create_organization()
        if source_id is None:
            source_id = str(random.randint(1, 10000))
        if type is None:
            type = data_source_type_registry.get_key(QuerySubscriptionDataSourceHandler)
        return DataSource.objects.create(organization=organization, source_id=source_id, type=type)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_detector(
        name: str | None = None,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Detector:
        if name is None:
            name = petname.generate(2, " ", letters=10).title()
        if config is None:
            config = default_detector_config_data.get(kwargs["type"], {})
        if kwargs.get("type") in (ErrorGroupType.slug, IssueStreamGroupType.slug):
            detector, _ = Detector.objects.get_or_create(
                type=kwargs["type"],
                project=kwargs["project"],
                defaults={"config": {}, "name": name},
            )
            detector.update(config=config, name=name, **kwargs)
            return detector

        return Detector.objects.create(
            name=name,
            config=config,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_all_projects_detector(organization_id: int, **kwargs: Any) -> Detector:
        return Detector.objects.create(
            name=ALL_PROJECTS_DETECTOR_NAME,
            config={"organization_id": organization_id},
            type=IssueStreamGroupType.slug,
            project=None,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_detector_state(
        detector: Detector | None = None,
        **kwargs: Any,
    ) -> DetectorState:
        if detector is None:
            detector = Factories.create_detector()

        return DetectorState.objects.create(detector=detector, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_source_detector(
        data_source: DataSource | None = None,
        detector: Detector | None = None,
        **kwargs: Any,
    ) -> DataSourceDetector:
        if data_source is None:
            data_source = Factories.create_data_source()
        if detector is None:
            detector = Factories.create_detector()
        return DataSourceDetector.objects.create(data_source=data_source, detector=detector)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_action(
        config: dict[str, Any] | None = None,
        type: Action.Type | None = None,
        data: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Action:
        if config is None and type is None and data is None:
            # Default to a slack action with nice defaults so someone can just do
            # self.create_action() and have a sane default
            config = {
                "target_identifier": "1",
                "target_display": "Sentry User",
                "target_type": ActionTarget.SPECIFIC,
            }

            data = {"notes": "bufos are great", "tags": "bufo-bot"}

        if config is None:
            config = {}

        if data is None:
            data = {}

        if type is None:
            type = Action.Type.SLACK

        return Action.objects.create(type=type, config=config, data=data, **kwargs)

    @staticmethod
    def create_action_invocation(
        event: GroupEvent | Activity,
        group: Group,
        action: Action,
        detector: Detector,
        workflow_id: int | None = None,
        notification_uuid: str | None = None,
        **kwargs: Any,
    ) -> ActionInvocation:
        import uuid

        return ActionInvocation(
            event_data=WorkflowEventData(
                event=event, group=group, organization=event.project.organization
            ),
            action=action,
            detector=detector,
            notification_uuid=notification_uuid or str(uuid.uuid4()),
            workflow_id=workflow_id or 0,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_detector_workflow(
        detector: Detector | None = None,
        workflow: Workflow | None = None,
        **kwargs: Any,
    ) -> DetectorWorkflow:
        if detector is None:
            detector = Factories.create_detector()
        if workflow is None:
            workflow = Factories.create_workflow()
        return DetectorWorkflow.objects.create(detector=detector, workflow=workflow, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_detector_group(
        detector: Detector,
        group: Group,
        **kwargs: Any,
    ) -> DetectorGroup:
        return DetectorGroup.objects.create(detector=detector, group=group, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_alert_rule_workflow(
        alert_rule_id: int | None = None,
        rule_id: int | None = None,
        workflow: Workflow | None = None,
        **kwargs: Any,
    ) -> AlertRuleWorkflow:
        if rule_id is None and alert_rule_id is None:
            raise ValueError("Either rule_id or alert_rule_id must be provided")

        if rule_id is not None and alert_rule_id is not None:
            raise ValueError("Only one of rule_id or alert_rule_id can be provided")

        if workflow is None:
            workflow = Factories.create_workflow()

        return AlertRuleWorkflow.objects.create(
            alert_rule_id=alert_rule_id, rule_id=rule_id, workflow=workflow, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_incident_group_open_period(
        group_open_period: GroupOpenPeriod,
        *,
        incident_id: int,
        incident_identifier: int,
        **kwargs: Any,
    ) -> IncidentGroupOpenPeriod:
        return IncidentGroupOpenPeriod.objects.create(
            incident_id=incident_id,
            incident_identifier=incident_identifier,
            group_open_period=group_open_period,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_alert_rule_detector(
        alert_rule_id: int | None = None,
        rule_id: int | None = None,
        detector: Detector | None = None,
        **kwargs: Any,
    ) -> AlertRuleDetector:
        if rule_id is None and alert_rule_id is None:
            raise ValueError("Either rule_id or alert_rule_id must be provided")

        if rule_id is not None and alert_rule_id is not None:
            raise ValueError("Only one of rule_id or alert_rule_id can be provided")

        if detector is None:
            detector = Factories.create_detector()

        return AlertRuleDetector.objects.create(
            alert_rule_id=alert_rule_id, rule_id=rule_id, detector=detector, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_action_alert_rule_trigger_action(
        alert_rule_trigger_action_id: int,
        action: Action | None = None,
        **kwargs: Any,
    ) -> ActionAlertRuleTriggerAction:
        if action is None:
            action = Factories.create_action()

        return ActionAlertRuleTriggerAction.objects.create(
            action=action, alert_rule_trigger_action_id=alert_rule_trigger_action_id
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_condition_alert_rule_trigger(
        data_condition: DataCondition,
        alert_rule_trigger_id: int,
    ) -> DataConditionAlertRuleTrigger:
        return DataConditionAlertRuleTrigger.objects.create(
            data_condition=data_condition, alert_rule_trigger_id=alert_rule_trigger_id
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_data_condition_group_action(
        action: Action | None = None,
        condition_group: DataConditionGroup | None = None,
        **kwargs: Any,
    ) -> DataConditionGroupAction:
        if action is None:
            action = Factories.create_action()
        if condition_group is None:
            condition_group = Factories.create_data_condition_group()
        return DataConditionGroupAction.objects.create(
            action=action, condition_group=condition_group, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_artifact_size_metrics(
        artifact: PreprodArtifact,
        metrics_type: int | None = None,
        state: int | None = None,
        identifier: str | None = None,
        min_download_size: int = 1024 * 1024,  # 1 MB
        max_download_size: int = 1024 * 1024,  # 1 MB
        min_install_size: int = 2 * 1024 * 1024,  # 2 MB
        max_install_size: int = 2 * 1024 * 1024,  # 2 MB
        error_code: int | None = None,
        error_message: str | None = None,
        analysis_file_id: int | None = None,
    ) -> PreprodArtifactSizeMetrics:
        if metrics_type is None:
            metrics_type = PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT
        if state is None:
            state = PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED

        return PreprodArtifactSizeMetrics.objects.create(
            preprod_artifact=artifact,
            metrics_artifact_type=metrics_type,
            state=state,
            identifier=identifier,
            min_download_size=(
                min_download_size
                if state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED
                else None
            ),
            max_download_size=(
                max_download_size
                if state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED
                else None
            ),
            min_install_size=(
                min_install_size
                if state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED
                else None
            ),
            max_install_size=(
                max_install_size
                if state == PreprodArtifactSizeMetrics.SizeAnalysisState.COMPLETED
                else None
            ),
            error_code=error_code,
            error_message=error_message,
            analysis_file_id=analysis_file_id,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_snapshot_metrics(
        preprod_artifact: PreprodArtifact,
        image_count: int = 0,
        is_selective: bool = False,
    ) -> PreprodSnapshotMetrics:
        return PreprodSnapshotMetrics.objects.create(
            preprod_artifact=preprod_artifact,
            image_count=image_count,
            is_selective=is_selective,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_snapshot_comparison(
        head_snapshot_metrics: PreprodSnapshotMetrics,
        base_snapshot_metrics: PreprodSnapshotMetrics,
        state: int = PreprodSnapshotComparison.State.SUCCESS,
        images_added: int = 0,
        images_removed: int = 0,
        images_changed: int = 0,
        images_unchanged: int = 0,
        images_renamed: int = 0,
        images_skipped: int = 0,
    ) -> PreprodSnapshotComparison:
        return PreprodSnapshotComparison.objects.create(
            head_snapshot_metrics=head_snapshot_metrics,
            base_snapshot_metrics=base_snapshot_metrics,
            state=state,
            images_added=images_added,
            images_removed=images_removed,
            images_changed=images_changed,
            images_unchanged=images_unchanged,
            images_renamed=images_renamed,
            images_skipped=images_skipped,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_comparison_approval(
        preprod_artifact: PreprodArtifact,
        preprod_feature_type: int = PreprodComparisonApproval.FeatureType.SNAPSHOTS,
        approval_status: int = PreprodComparisonApproval.ApprovalStatus.APPROVED,
        approved_at: datetime | None = None,
        approved_by_id: int | None = None,
        extras: dict[str, Any] | None = None,
    ) -> PreprodComparisonApproval:
        return PreprodComparisonApproval.objects.create(
            preprod_artifact=preprod_artifact,
            preprod_feature_type=preprod_feature_type,
            approval_status=approval_status,
            approved_at=approved_at,
            approved_by_id=approved_by_id,
            extras=extras,
        )

    @staticmethod
    def store_preprod_size_metric(
        project_id: int,
        organization_id: int,
        timestamp: datetime,
        preprod_artifact_id: int = 1,
        size_metric_id: int = 1,
        app_id: str = "com.example.app",
        artifact_type: PreprodArtifact.ArtifactType = PreprodArtifact.ArtifactType.XCARCHIVE,
        metrics_artifact_type: PreprodArtifactSizeMetrics.MetricsArtifactType = PreprodArtifactSizeMetrics.MetricsArtifactType.MAIN_ARTIFACT,
        max_install_size: int = 100000,
        max_download_size: int = 80000,
        min_install_size: int = 95000,
        min_download_size: int = 75000,
        git_head_ref: str | None = None,
        build_configuration_name: str | None = None,
    ) -> None:
        """Write a preprod size metric to EAP/Snuba for testing."""
        from sentry.preprod.eap.constants import PREPROD_NAMESPACE, get_preprod_trace_id
        from sentry.search.eap.rpc_utils import anyvalue
        from sentry.utils.eap import EAP_ITEMS_INSERT_ENDPOINT, hex_to_item_id

        proto_timestamp = Timestamp()
        proto_timestamp.FromDatetime(timestamp)

        trace_id = get_preprod_trace_id(preprod_artifact_id)
        item_id_str = f"size_metric_{size_metric_id}"
        item_id = hex_to_item_id(uuid.uuid5(PREPROD_NAMESPACE, item_id_str).hex)

        attributes = {
            "preprod_artifact_id": anyvalue(preprod_artifact_id),
            "size_metric_id": anyvalue(size_metric_id),
            "sub_item_type": anyvalue("size_metric"),
            "metrics_artifact_type": anyvalue(metrics_artifact_type),
            "identifier": anyvalue(""),
            "min_install_size": anyvalue(min_install_size),
            "max_install_size": anyvalue(max_install_size),
            "min_download_size": anyvalue(min_download_size),
            "max_download_size": anyvalue(max_download_size),
            "artifact_type": anyvalue(artifact_type),
            "app_id": anyvalue(app_id),
        }

        if git_head_ref:
            attributes["git_head_ref"] = anyvalue(git_head_ref)
        if build_configuration_name:
            attributes["build_configuration_name"] = anyvalue(build_configuration_name)

        trace_item = TraceItem(
            organization_id=organization_id,
            project_id=project_id,
            item_type=TraceItemType.TRACE_ITEM_TYPE_PREPROD,
            timestamp=proto_timestamp,
            trace_id=trace_id,
            item_id=item_id,
            received=proto_timestamp,
            retention_days=90,
            attributes=attributes,
        )

        response = requests.post(
            settings.SENTRY_SNUBA + EAP_ITEMS_INSERT_ENDPOINT,
            files={"item_0": trace_item.SerializeToString()},
            timeout=30,
        )
        assert response.status_code == 200

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_commit_comparison(
        organization: Organization,
        head_sha: str | None = None,
        base_sha: str | None = None,
        provider: str = "github",
        head_repo_name: str = "owner/repo",
        base_repo_name: str | None = None,
        head_ref: str = "feature/test",
        base_ref: str = "main",
        pr_number: int | None = None,
    ) -> CommitComparison:
        if head_sha is None:
            head_sha = uuid4().hex + "00000000"  # 40 chars
        if base_sha is None:
            base_sha = uuid4().hex + "11111111"  # 40 chars
        if base_repo_name is None:
            base_repo_name = head_repo_name

        return CommitComparison.objects.create(
            organization_id=organization.id,
            head_sha=head_sha,
            base_sha=base_sha,
            provider=provider,
            head_repo_name=head_repo_name,
            base_repo_name=base_repo_name,
            head_ref=head_ref,
            base_ref=base_ref,
            pr_number=pr_number,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_artifact(
        project: Project,
        state: int = PreprodArtifact.ArtifactState.PROCESSED,
        artifact_type: int | None = PreprodArtifact.ArtifactType.APK,
        app_id: str = "com.example.app",
        commit_comparison: CommitComparison | None = None,
        file_id: int | None = None,
        installable_app_file_id: int | None = None,
        date_added: datetime | None = None,
        build_configuration: PreprodBuildConfiguration | None = None,
        extras: dict[str, Any] | None = None,
        create_mobile_app_info: bool = True,
        **kwargs: Any,
    ) -> PreprodArtifact:
        # Extract deprecated fields that were moved to PreprodArtifactMobileAppInfo
        # Remove them from kwargs before passing to PreprodArtifact.objects.create()
        build_version = kwargs.pop("build_version", None)
        build_number = kwargs.pop("build_number", None)
        app_name = kwargs.pop("app_name", None)
        app_icon_id = kwargs.pop("app_icon_id", None)
        # Every artifact has an expiry, which production stamps from the organization's
        # retention. Tests about expiry pass their own.
        kwargs.setdefault("date_expires", timezone.now() + timedelta(days=90))

        artifact = PreprodArtifact.objects.create(
            project=project,
            state=state,
            artifact_type=artifact_type,
            app_id=app_id,
            commit_comparison=commit_comparison,
            file_id=file_id,
            installable_app_file_id=installable_app_file_id,
            build_configuration=build_configuration,
            extras=extras,
            **kwargs,
        )
        if date_added is not None:
            artifact.update(date_added=date_added)

        if create_mobile_app_info and (build_version or build_number or app_name or app_icon_id):
            Factories.create_preprod_artifact_mobile_app_info(
                preprod_artifact=artifact,
                build_version=build_version,
                build_number=build_number,
                app_name=app_name,
                app_icon_id=app_icon_id,
            )

        return artifact

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_artifact_mobile_app_info(
        preprod_artifact: PreprodArtifact,
        build_version: str | None = None,
        build_number: int | None = None,
        app_name: str | None = None,
        app_icon_id: str | None = None,
        **kwargs: Any,
    ) -> PreprodArtifactMobileAppInfo:
        obj, _ = PreprodArtifactMobileAppInfo.objects.update_or_create(
            preprod_artifact=preprod_artifact,
            defaults={
                "build_version": build_version,
                "build_number": build_number,
                "app_name": app_name,
                "app_icon_id": app_icon_id,
                **kwargs,
            },
        )
        return obj

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_build_configuration(
        project: Project,
        name: str = "release",
    ) -> PreprodBuildConfiguration:
        return PreprodBuildConfiguration.objects.create(
            project=project,
            name=name,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_preprod_artifact_size_comparison(
        organization: Organization,
        head_size_analysis: PreprodArtifactSizeMetrics,
        base_size_analysis: PreprodArtifactSizeMetrics,
        state: int = PreprodArtifactSizeComparison.State.PENDING,
        file_id: int | None = None,
        error_code: int | None = None,
        error_message: str | None = None,
    ) -> PreprodArtifactSizeComparison:
        return PreprodArtifactSizeComparison.objects.create(
            organization_id=organization.id,
            head_size_analysis=head_size_analysis,
            base_size_analysis=base_size_analysis,
            state=state,
            file_id=file_id,
            error_code=error_code,
            error_message=error_message,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_installable_preprod_artifact(
        preprod_artifact: PreprodArtifact,
        url_path: str | None = None,
        expiration_date: datetime | None = None,
        download_count: int = 0,
    ) -> InstallablePreprodArtifact:
        if url_path is None:
            url_path = str(uuid4())

        if expiration_date is None:
            expiration_date = timezone.now() + timedelta(hours=24)

        return InstallablePreprodArtifact.objects.create(
            preprod_artifact=preprod_artifact,
            url_path=url_path,
            expiration_date=expiration_date,
            download_count=download_count,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_github_identity(
        user: User | None = None, idp: IdentityProvider | None = None, **kwargs: Any
    ) -> Identity:
        if idp is None:
            idp = Factories.create_github_provider()
        if user is None:
            user = Factories.create_user()
        if "external_id" not in kwargs:
            kwargs["external_id"] = f"github-user-{user.id}"
        if "status" not in kwargs:
            kwargs["status"] = IdentityStatus.VALID

        identity, _ = Identity.objects.update_or_create(user=user, idp=idp, defaults=kwargs)
        return identity

    @staticmethod
    @assume_test_silo_mode(SiloMode.CONTROL)
    def create_github_provider(**kwargs: Any) -> IdentityProvider:
        identity_provider, _ = IdentityProvider.objects.update_or_create(
            type="github", external_id="github-app", defaults=kwargs
        )
        return identity_provider

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_autofix_issue_data(group: Group, **kwargs: Any) -> SeerAutofixIssueData:
        kwargs.setdefault("organization_id", group.project.organization_id)
        kwargs.setdefault("project_id", group.project_id)
        kwargs.setdefault("source", "night_shift")
        kwargs.setdefault(
            "raw_issue_data",
            {"event_id": "a" * 32, "event": {}, "issue": {}, "status": "skip"},
        )
        return SeerAutofixIssueData.objects.create(group=group, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_agent_write_grant(
        organization: Organization, user: User, session_id: str = "s1", **kwargs: Any
    ) -> SeerAgentWriteGrant:
        return SeerAgentWriteGrant.objects.create(
            organization=organization,
            user_id=user.id,
            agent_session_id=session_id,
            **kwargs,
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_workflow_config(
        organization: Organization,
        *,
        monitors: Sequence[Detector] = (),
        **kwargs: Any,
    ) -> SeerWorkflowConfig:
        config = SeerWorkflowConfig.objects.create(organization=organization, **kwargs)
        if config.strategy in SEER_CONFIGURABLE_WORKFLOW_STRATEGIES:
            update = ConfigUpdate(LockedConfig(config), get_definition(config.strategy))
            update.setup_backing_workflow(name=None, created_by_id=None, enabled=config.enabled)
            config.save(update_fields=["backing_workflow"])
        if monitors:
            workflow = SeerWorkflow(config_id=config.id, organization_id=config.organization_id)
            with workflow.update_config() as update:
                update.set_scope(SelectedMonitors(tuple(monitor.id for monitor in monitors)))
            config.refresh_from_db()
        return config

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_workflow_config_project(
        config: SeerWorkflowConfig, project: Project
    ) -> SeerWorkflowConfigProject:
        return SeerWorkflowConfigProject.objects.create(config=config, project=project)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_workflow_run(organization: Organization, **kwargs: Any) -> SeerWorkflowRun:
        return SeerWorkflowRun.objects.create(organization=organization, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_workflow_run_execution(
        run: SeerWorkflowRun, **kwargs: Any
    ) -> SeerWorkflowRunExecution:
        return SeerWorkflowRunExecution.objects.create(run=run, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_workflow_output_link(
        execution: SeerWorkflowRunExecution, **kwargs: Any
    ) -> SeerWorkflowOutputLink:
        return SeerWorkflowOutputLink.objects.create(execution=execution, **kwargs)

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_run(
        organization: Organization, type: str = SeerRunType.EXPLORER, **kwargs: Any
    ) -> SeerRun:
        kwargs.setdefault("last_triggered_at", timezone.now())
        return SeerRun.objects.create(organization=organization, type=type, **kwargs)

    @staticmethod
    def create_seer_agent_run(
        run: SeerRun, title: str = "Test run", source: str = "chat", **kwargs: Any
    ) -> SeerAgentRun:
        return SeerAgentRun.objects.create(run=run, title=title, source=source, **kwargs)

    @staticmethod
    def create_seer_run_coding_agent_handoff(
        seer_run: SeerRun,
        provider: str = "github_copilot_agent",
        agent_id: str | None = None,
        status: str = CodingAgentStatus.PENDING,
        **kwargs: Any,
    ) -> SeerRunCodingAgentHandoff:
        if agent_id is None:
            agent_id = uuid4().hex
        return SeerRunCodingAgentHandoff.objects.create(
            seer_run=seer_run, provider=provider, agent_id=agent_id, status=status, **kwargs
        )

    @staticmethod
    @assume_test_silo_mode(SiloMode.CELL)
    def create_seer_run_pull_request(
        run: SeerRun, pull_request: PullRequest, **kwargs: Any
    ) -> SeerRunPullRequest:
        return SeerRunPullRequest.objects.create(seer_run=run, pull_request=pull_request, **kwargs)
