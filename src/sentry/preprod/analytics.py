from __future__ import annotations

from typing import Literal

from sentry import analytics


@analytics.eventclass("preprod_artifact.api.assemble")
class PreprodArtifactApiAssembleEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None


@analytics.eventclass("preprod_artifact.api.update")
class PreprodArtifactApiUpdateEvent(analytics.Event):
    organization_id: int
    project_id: int


@analytics.eventclass("preprod_artifact.api.assemble_generic")
class PreprodArtifactApiAssembleGenericEvent(analytics.Event):
    organization_id: int
    project_id: int


@analytics.eventclass("preprod_artifact.api.get_build_details")
class PreprodArtifactApiGetBuildDetailsEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.get_snapshot_details")
class PreprodArtifactApiGetSnapshotDetailsEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str
    client: str


@analytics.eventclass("preprod_artifact.api.get_snapshot_image")
class PreprodArtifactApiGetSnapshotImageEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str
    image_identifier: str
    client: str


@analytics.eventclass("preprod_artifact.api.get_latest_base_snapshot")
class PreprodArtifactApiGetLatestBaseSnapshotEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str
    app_id: str | None = None
    client: str


@analytics.eventclass("preprod_artifact.api.snapshot_archive_download")
class PreprodArtifactApiSnapshotArchiveDownloadEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str
    client: str


@analytics.eventclass("preprod_artifact.api.install_details")
class PreprodArtifactApiInstallDetailsEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.admin_rerun_analysis")
class PreprodArtifactApiRerunAnalysisEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.rerun_status_checks")
class PreprodArtifactApiRerunStatusChecksEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str
    check_types: list[str]


@analytics.eventclass("preprod_artifact.api.admin_get_info")
class PreprodArtifactApiAdminGetInfoEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.admin_batch_delete")
class PreprodArtifactApiAdminBatchDeleteEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_count: int


@analytics.eventclass("preprod_artifact.api.delete")
class PreprodArtifactApiDeleteEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


# Size analysis
@analytics.eventclass("preprod_artifact.api.size_analysis_download")
class PreprodArtifactApiSizeAnalysisDownloadEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.size_analysis_compare.get")
class PreprodArtifactApiSizeAnalysisCompareGetEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    head_artifact_id: str
    base_artifact_id: str


@analytics.eventclass("preprod_artifact.api.size_analysis_compare.post")
class PreprodArtifactApiSizeAnalysisComparePostEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    head_artifact_id: str
    base_artifact_id: str


@analytics.eventclass("preprod_artifact.api.size_analysis_compare_download")
class PreprodArtifactApiSizeAnalysisCompareDownloadEvent(analytics.Event):
    organization_id: int
    project_id: int
    user_id: int | None = None
    head_size_metric_id: str
    base_size_metric_id: str


# PR page
@analytics.eventclass("preprod_artifact.api.pr_page.details")
class PreprodApiPrPageDetailsEvent(analytics.Event):
    organization_id: int
    user_id: int | None = None
    repo_name: str
    pr_number: str


@analytics.eventclass("preprod_artifact.api.pr_page.size_analysis_download")
class PreprodApiPrPageSizeAnalysisDownloadEvent(analytics.Event):
    organization_id: int
    user_id: int | None = None
    artifact_id: str


@analytics.eventclass("preprod_artifact.api.pr_page.comments")
class PreprodApiPrPageCommentsEvent(analytics.Event):
    organization_id: int
    user_id: int | None = None
    repo_name: str
    pr_number: str


# Status check events
@analytics.eventclass("preprod_status_check.triggered_rule_posted")
class PreprodStatusCheckTriggeredRulePostedEvent(analytics.Event):
    organization_id: int
    project_id: int
    artifact_id: int
    product: Literal["size", "snapshots"]


@analytics.eventclass("preprod_status_check.approval_created")
class PreprodStatusCheckApprovalCreatedEvent(analytics.Event):
    organization_id: int
    project_id: int
    artifact_id: int
    product: Literal["size", "snapshots"]
    source: Literal["web", "api", "vcs", "auto"]


analytics.register(PreprodArtifactApiAssembleEvent)
analytics.register(PreprodArtifactApiUpdateEvent)
analytics.register(PreprodArtifactApiAssembleGenericEvent)
analytics.register(PreprodArtifactApiGetBuildDetailsEvent)
analytics.register(PreprodArtifactApiGetSnapshotDetailsEvent)
analytics.register(PreprodArtifactApiGetSnapshotImageEvent)
analytics.register(PreprodArtifactApiGetLatestBaseSnapshotEvent)
analytics.register(PreprodArtifactApiSnapshotArchiveDownloadEvent)
analytics.register(PreprodArtifactApiInstallDetailsEvent)
analytics.register(PreprodArtifactApiRerunAnalysisEvent)
analytics.register(PreprodArtifactApiRerunStatusChecksEvent)
analytics.register(PreprodArtifactApiAdminGetInfoEvent)
analytics.register(PreprodArtifactApiAdminBatchDeleteEvent)
analytics.register(PreprodArtifactApiDeleteEvent)
# Size analysis
analytics.register(PreprodArtifactApiSizeAnalysisDownloadEvent)
analytics.register(PreprodArtifactApiSizeAnalysisCompareGetEvent)
analytics.register(PreprodArtifactApiSizeAnalysisComparePostEvent)
analytics.register(PreprodArtifactApiSizeAnalysisCompareDownloadEvent)
# PR page
analytics.register(PreprodApiPrPageDetailsEvent)
analytics.register(PreprodApiPrPageSizeAnalysisDownloadEvent)
analytics.register(PreprodApiPrPageCommentsEvent)
# Status check events
analytics.register(PreprodStatusCheckTriggeredRulePostedEvent)
analytics.register(PreprodStatusCheckApprovalCreatedEvent)
