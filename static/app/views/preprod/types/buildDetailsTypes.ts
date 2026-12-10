/* eslint-disable @sentry/sort-interface-keys */
import {MetricsArtifactType} from './appSizeTypes';
import type {Platform} from './sharedTypes';

export interface BuildDetailsApiResponse {
  app_info: BuildDetailsAppInfo;
  distribution_info: BuildDetailsDistributionInfo;
  id: string;
  project_id: number;
  project_slug: string;
  state: BuildDetailsState;
  vcs_info: BuildDetailsVcsInfo;
  size_info?: BuildDetailsSizeInfo;
  posted_status_checks?: PostedStatusChecks | null;
  base_artifact_id?: string | null;
  base_build_info?: BuildDetailsAppInfo | null;
  snapshot_comparison_info?: SnapshotComparisonInfo | null;
}

interface BuildDetailsDistributionInfo {
  is_installable: boolean;
  download_count: number;
  release_notes: string | null;
  install_groups: string[] | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface BuildDetailsAppInfo {
  app_icon_id?: string | null;
  android_app_info?: AndroidAppInfo | null;
  app_id?: string | null;
  apple_app_info?: AppleAppInfo | null;
  artifact_type?: BuildDetailsArtifactType | null;
  build_configuration?: string | null;
  build_number?: string | null;
  build_number_raw?: string | null;
  date_added?: string;
  date_built?: string | null;
  name?: string | null;
  platform?: Platform | null;
  version?: string | null;
}

interface AppleAppInfo {
  has_missing_dsym_binaries?: boolean;
}

interface AndroidAppInfo {
  has_proguard_mapping?: boolean;
}

export function getBuildNumber(
  appInfo: BuildDetailsAppInfo | null | undefined
): string | null | undefined {
  // || not ?? since build_number_raw can be an empty string
  return appInfo?.build_number_raw || appInfo?.build_number;
}

export interface BuildDetailsVcsInfo {
  base_ref?: string | null;
  base_repo_name?: string | null;
  base_sha?: string | null;
  head_ref?: string | null;
  head_repo_name?: string | null;
  head_sha?: string | null;
  pr_number?: number | null;
  provider?: string | null;
}

export interface BuildDetailsSizeInfoSizeMetric {
  metrics_artifact_type: MetricsArtifactType;
  install_size_bytes: number;
  download_size_bytes: number;
}

interface BuildDetailsSizeInfoPending {
  state: BuildDetailsSizeAnalysisState.PENDING;
}

interface BuildDetailsSizeInfoProcessing {
  state: BuildDetailsSizeAnalysisState.PROCESSING;
}

interface BuildDetailsSizeInfoCompleted {
  state: BuildDetailsSizeAnalysisState.COMPLETED;
  size_metrics: BuildDetailsSizeInfoSizeMetric[];
  base_size_metrics: BuildDetailsSizeInfoSizeMetric[];
  approval_status?: 'approved' | 'requires_approval' | null;
}

interface BuildDetailsSizeInfoFailed {
  error_code: number;
  error_message: string;
  state: BuildDetailsSizeAnalysisState.FAILED;
}

interface BuildDetailsSizeInfoNotRan {
  error_code: number;
  error_message: string;
  state: BuildDetailsSizeAnalysisState.NOT_RAN;
  approval_status?: 'approved' | 'requires_approval' | null;
}

export type BuildDetailsSizeInfo =
  | BuildDetailsSizeInfoPending
  | BuildDetailsSizeInfoProcessing
  | BuildDetailsSizeInfoCompleted
  | BuildDetailsSizeInfoFailed
  | BuildDetailsSizeInfoNotRan;

export function isSizeInfoCompleted(
  sizeInfo: BuildDetailsSizeInfo | undefined
): sizeInfo is BuildDetailsSizeInfoCompleted {
  return sizeInfo?.state === BuildDetailsSizeAnalysisState.COMPLETED;
}

export function isSizeInfoRetryable(sizeInfo: BuildDetailsSizeInfo | undefined): boolean {
  return (
    sizeInfo?.state === BuildDetailsSizeAnalysisState.FAILED ||
    sizeInfo?.state === BuildDetailsSizeAnalysisState.NOT_RAN
  );
}

export function isSizeInfoPendingOrProcessing(
  sizeInfo: BuildDetailsSizeInfo | undefined
): boolean {
  return (
    sizeInfo?.state === BuildDetailsSizeAnalysisState.PENDING ||
    sizeInfo?.state === BuildDetailsSizeAnalysisState.PROCESSING
  );
}

export function isSizeInfoPending(sizeInfo: BuildDetailsSizeInfo | undefined): boolean {
  return sizeInfo?.state === BuildDetailsSizeAnalysisState.PENDING;
}

export function isSizeInfoProcessing(
  sizeInfo: BuildDetailsSizeInfo | undefined
): boolean {
  return sizeInfo?.state === BuildDetailsSizeAnalysisState.PROCESSING;
}

export function getMainArtifactSizeMetric(
  sizeInfo: BuildDetailsSizeInfoCompleted
): BuildDetailsSizeInfoSizeMetric | undefined {
  return sizeInfo.size_metrics.find(
    metric => metric.metrics_artifact_type === MetricsArtifactType.MAIN_ARTIFACT
  );
}

export enum BuildDetailsState {
  UPLOADING = 0,
  UPLOADED = 1,
  PROCESSED = 3,
  FAILED = 4,
}

export enum BuildDetailsArtifactType {
  XCARCHIVE = 0,
  AAB = 1,
  APK = 2,
}

export enum BuildDetailsSizeAnalysisState {
  PENDING = 0,
  PROCESSING = 1,
  COMPLETED = 2,
  FAILED = 3,
  NOT_RAN = 4,
}

interface PostedStatusChecks {
  size?: StatusCheckResult | null;
}

export type StatusCheckResult = StatusCheckResultSuccess | StatusCheckResultFailure;

interface StatusCheckResultSuccess {
  success: true;
  check_id?: string | null;
}

interface StatusCheckResultFailure {
  success: false;
  error_type?: StatusCheckErrorType | null;
}

export enum StatusCheckErrorType {
  UNKNOWN = 'unknown',
  API_ERROR = 'api_error',
  INTEGRATION_ERROR = 'integration_error',
}

export function isStatusCheckSuccess(
  result: StatusCheckResult | undefined | null
): result is StatusCheckResultSuccess {
  return result?.success === true;
}

export function isStatusCheckFailure(
  result: StatusCheckResult | undefined | null
): result is StatusCheckResultFailure {
  return result?.success === false;
}

export type SnapshotComparisonState =
  | 'pending'
  | 'processing'
  | 'success'
  | 'failed'
  | 'waiting_for_base'
  | 'no_base_build';
export type SnapshotApprovalStatus = 'approved' | 'auto_approved' | 'requires_approval';

export function isSnapshotApproved(
  status: SnapshotApprovalStatus | null | undefined
): boolean {
  return status === 'approved' || status === 'auto_approved';
}

export function isForceApprovableSnapshotState(
  state: SnapshotComparisonState | null | undefined
): boolean {
  return state === 'failed' || state === 'no_base_build';
}

interface SnapshotComparisonInfo {
  image_count: number;
  approval_status: SnapshotApprovalStatus | null;
  comparison_error_message: string | null;
  comparison_state: SnapshotComparisonState | null;
  images_added: number;
  images_changed: number;
  images_removed: number;
  images_skipped: number;
  images_unchanged: number;
}
