from __future__ import annotations

from sentry.deletions.base import (
    BaseRelation,
    BulkModelDeletionTask,
    ModelDeletionTask,
    ModelRelation,
)
from sentry.models.project import Project
from sentry.models.rule import Rule


class ProjectDeletionTask(ModelDeletionTask[Project]):
    def get_child_relations(self, instance: Project) -> list[BaseRelation]:
        from sentry.discover.models import DiscoverSavedQueryProject
        from sentry.incidents.models.alert_rule import AlertRule, AlertRuleProjects
        from sentry.integrations.models.repository_project_path_config import (
            RepositoryProjectPathConfig,
        )
        from sentry.issues.models.issuemergeoperation import (
            IssueMergeOperation,
            IssueUnmergeOperation,
        )
        from sentry.models.activity import Activity
        from sentry.models.artifactbundle import ProjectArtifactBundle
        from sentry.models.debugfile import ProguardArtifactRelease, ProjectDebugFile
        from sentry.models.environment import EnvironmentProject
        from sentry.models.eventattachment import EventAttachment
        from sentry.models.group import Group
        from sentry.models.groupassignee import GroupAssignee
        from sentry.models.groupbookmark import GroupBookmark
        from sentry.models.groupemailthread import GroupEmailThread
        from sentry.models.groupopenperiod import GroupOpenPeriod
        from sentry.models.grouprelease import GroupRelease
        from sentry.models.groupseen import GroupSeen
        from sentry.models.groupshare import GroupShare
        from sentry.models.groupsubscription import GroupSubscription
        from sentry.models.projectbookmark import ProjectBookmark
        from sentry.models.projectcodeowners import ProjectCodeOwners
        from sentry.models.projectkey import ProjectKey
        from sentry.models.projectrepository import ProjectRepository
        from sentry.models.projectteam import ProjectTeam
        from sentry.models.promptsactivity import PromptsActivity
        from sentry.models.release_threshold import ReleaseThreshold
        from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
        from sentry.models.releases.release_project import ReleaseProject
        from sentry.models.transaction_threshold import ProjectTransactionThreshold
        from sentry.models.userreport import UserReport
        from sentry.models.weeklyreportprojectexclusion import WeeklyReportProjectExclusion
        from sentry.monitors.models import Monitor
        from sentry.notebooks.models import NotebookBlockExecutionProject, NotebookProject
        from sentry.replays.models import ReplayRecordingSegment
        from sentry.seer.models.project_repository import (
            SeerProjectRepository,
            SeerProjectRepositoryBranchOverride,
        )
        from sentry.sentry_apps.models.servicehook import ServiceHook, ServiceHookProject
        from sentry.snuba.models import QuerySubscription
        from sentry.workflow_engine.models import Detector, DetectorWorkflow, Workflow

        relations: list[BaseRelation] = [
            # ProjectKey gets revoked immediately, in bulk
            ModelRelation(ProjectKey, {"project_id": instance.id})
        ]

        # in bulk
        for m1 in (
            AlertRuleProjects,
            EnvironmentProject,
            GroupAssignee,
            GroupBookmark,
            GroupEmailThread,
            IssueMergeOperation,
            IssueUnmergeOperation,
            GroupRelease,
            GroupSeen,
            GroupShare,
            GroupSubscription,
            ProjectBookmark,
            ProjectKey,
            WeeklyReportProjectExclusion,
            ReleaseThreshold,
            ProjectTeam,
            PromptsActivity,
            # order matters, ProjectCodeOwners to be deleted before RepositoryProjectPathConfig
            ProjectCodeOwners,
            ReplayRecordingSegment,
            ServiceHookProject,
            ServiceHook,
            UserReport,
            ProjectTransactionThreshold,
            # NOTE: Removing the project relation from `ProjectArtifactBundle` may
            # leave behind orphaned `ArtifactBundle`s. Though thats not a big problem
            # as those are being automatically cleaned up on their own.
            ProjectArtifactBundle,
            ProguardArtifactRelease,
            DiscoverSavedQueryProject,
            NotebookProject,
            NotebookBlockExecutionProject,
        ):
            relations.append(ModelRelation(m1, {"project_id": instance.id}, BulkModelDeletionTask))

        # These models join through ProjectRepository rather than having a direct project FK.
        # Order matters: branch overrides → SPR → RPPC → ProjectRepository.
        # BulkModelDeletionTask does raw SQL DELETE which bypasses Django
        # CASCADE, so children must be deleted before parents.
        relations.append(
            ModelRelation(
                SeerProjectRepositoryBranchOverride,
                {"seer_project_repository__project_repository__project_id": instance.id},
                BulkModelDeletionTask,
            )
        )
        relations.append(
            ModelRelation(
                SeerProjectRepository,
                {"project_repository__project_id": instance.id},
                BulkModelDeletionTask,
            )
        )
        relations.append(
            ModelRelation(
                RepositoryProjectPathConfig,
                {"project_repository__project_id": instance.id},
                BulkModelDeletionTask,
            )
        )
        relations.append(
            ModelRelation(ProjectRepository, {"project_id": instance.id}, BulkModelDeletionTask)
        )

        for m2 in (
            # GroupOpenPeriod should be deleted before Activity
            GroupOpenPeriod,
            Activity,
            Monitor,
            Group,
            QuerySubscription,
            Rule,
        ):
            relations.append(ModelRelation(m2, {"project_id": instance.id}))

        relations.append(
            ModelRelation(
                AlertRule,
                {"snuba_query__subscriptions__project": instance},
            )
        )

        # Workflows are org-scoped, so they survive project deletion unless
        # every detector they are linked to belongs to this project. Those
        # orphaned workflows can never fire again and still count against
        # the organization's alert limit, so delete them with the project.
        # Workflows also linked to another project's detector (or to an
        # all-projects detector with no project) are kept.
        from django.db.models import Q

        linked_workflow_ids = set(
            DetectorWorkflow.objects.filter(detector__project_id=instance.id).values_list(
                "workflow_id", flat=True
            )
        )
        if linked_workflow_ids:
            still_linked_workflow_ids = set(
                DetectorWorkflow.objects.filter(workflow_id__in=linked_workflow_ids)
                .filter(Q(detector__project__isnull=True) | ~Q(detector__project_id=instance.id))
                .values_list("workflow_id", flat=True)
            )
            orphaned_workflow_ids = linked_workflow_ids - still_linked_workflow_ids
            if orphaned_workflow_ids:
                relations.append(
                    ModelRelation(Workflow, {"id__in": orphaned_workflow_ids})
                )

        relations.append(ModelRelation(Detector, {"project_id": instance.id}))

        # Release needs to handle deletes after Group is cleaned up as the foreign
        # key is protected
        for m3 in (
            ReleaseProject,
            ReleaseProjectEnvironment,
            EventAttachment,
            ProjectDebugFile,
        ):
            relations.append(ModelRelation(m3, {"project_id": instance.id}, ModelDeletionTask))

        return relations
