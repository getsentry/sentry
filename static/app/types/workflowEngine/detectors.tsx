import type {Actor} from 'sentry/types/core';
import type {SimpleGroup} from 'sentry/types/group';
import type {
  AlertRuleSensitivity,
  AlertRuleThresholdType,
  Dataset,
  EventTypes,
  ExtrapolationMode,
} from 'sentry/views/alerts/rules/metric/types';
import type {
  UptimeAssertion,
  UptimeMonitorMode,
} from 'sentry/views/detectors/components/uptime/types';
import type {Monitor, MonitorConfig} from 'sentry/views/insights/crons/types';
import type {
  MetricType as PreprodMeasurement,
  MeasurementType as PreprodThresholdType,
} from 'sentry/views/settings/project/preprod/types';

import type {DataConditionGroupLogicType, DataConditionType} from './dataConditions';

export type {
  MetricType as PreprodMeasurement,
  MeasurementType as PreprodThresholdType,
} from 'sentry/views/settings/project/preprod/types';

/**
 * See SnubaQuerySerializer
 */
export interface SnubaQuery {
  aggregate: string;
  dataset: Dataset;
  eventTypes: EventTypes[];
  id: string;
  query: string;
  /**
   * Time window in seconds
   */
  timeWindow: number;
  environment?: string;
  extrapolationMode?: ExtrapolationMode;
}

/**
 * See DataSourceSerializer
 */
interface BaseDataSource {
  id: string;
  organizationId: string;
  sourceId: string;
  type: 'snuba_query_subscription' | 'uptime_subscription' | 'cron_monitor';
}

export interface SnubaQueryDataSource extends BaseDataSource {
  /**
   * See QuerySubscriptionSerializer
   */
  queryObj: {id: string; snubaQuery: SnubaQuery; status: number; subscription: string};
  type: 'snuba_query_subscription';
}

export interface UptimeSubscriptionDataSource extends BaseDataSource {
  /**
   * See UptimeSubscriptionSerializer
   */
  queryObj: {
    assertion: UptimeAssertion | null;
    body: string | null;
    headers: Array<[string, string]>;
    intervalSeconds: number;
    method: string;
    timeoutMs: number;
    traceSampling: boolean;
    url: string;
  };
  type: 'uptime_subscription';
}

export interface CronMonitorDataSource extends BaseDataSource {
  queryObj: Omit<Monitor, 'alertRule'>;
  type: 'cron_monitor';
}

export type DetectorType =
  | 'error'
  | 'metric_issue'
  | 'monitor_check_in_failure'
  | 'uptime_domain_failure'
  | 'issue_stream'
  | 'preprod_size_analysis'
  | 'session_health'
  | 'flag_rollout_guardrail';

/**
 * Configuration for static/threshold-based detection
 */
interface MetricDetectorConfigStatic {
  detectionType: 'static';
}

/**
 * Configuration for percentage-based change detection
 */
interface MetricDetectorConfigPercent {
  comparisonDelta: number;
  detectionType: 'percent';
}

/**
 * Configuration for dynamic/anomaly detection
 */
interface MetricDetectorConfigDynamic {
  detectionType: 'dynamic';
}

export type MetricDetectorConfig = (
  | MetricDetectorConfigStatic
  | MetricDetectorConfigPercent
  | MetricDetectorConfigDynamic
) & {
  /** Set when a classifier created the monitor, which then owns it */
  classifierId?: number;
};

interface UptimeDetectorConfig {
  downtimeThreshold: number;
  environment: string | null;
  mode: UptimeMonitorMode;
  recoveryThreshold: number;
}

interface AllProjectsDetectorConfig {
  organizationId: number;
}

type BaseDetector = Readonly<{
  createdBy: string | null;
  dateCreated: string;
  dateUpdated: string;
  description: string | null;
  enabled: boolean;
  id: string;
  lastTriggered: string;
  latestGroup: SimpleGroup | null;
  name: string;
  owner: Actor | null;
  projectId: string;
  type: DetectorType;
  workflowIds: string[];
}>;

export interface MetricDetector extends BaseDetector {
  readonly alertRuleId: number | null;
  readonly conditionGroup: MetricConditionGroup | null;
  readonly config: MetricDetectorConfig;
  readonly dataSources: [SnubaQueryDataSource];
  readonly type: 'metric_issue';
}

export interface UptimeDetector extends BaseDetector {
  readonly config: UptimeDetectorConfig;
  readonly dataSources: [UptimeSubscriptionDataSource];
  readonly type: 'uptime_domain_failure';
}

export interface CronDetector extends BaseDetector {
  readonly dataSources: [CronMonitorDataSource];
  readonly type: 'monitor_check_in_failure';
}

export interface ErrorDetector extends BaseDetector {
  // TODO: Add error detector type fields
  readonly type: 'error';
}
export interface IssueStreamDetector extends BaseDetector {
  // TODO: Add issue stream detector type fields
  readonly type: 'issue_stream';
}

export interface AllProjectsDetector extends Omit<BaseDetector, 'projectId'> {
  config: AllProjectsDetectorConfig;
  projectId: null;
  readonly type: 'issue_stream';
}

/**
 * Configuration for preprod/mobile builds detection
 */
interface PreprodDetectorConfig {
  measurement: PreprodMeasurement;
  thresholdType: PreprodThresholdType;
  query?: string;
}

export interface PreprodDetector extends BaseDetector {
  readonly conditionGroup: MetricConditionGroup | null;
  readonly config: PreprodDetectorConfig;
  readonly type: 'preprod_size_analysis';
}

export type SessionHealthMetric =
  | 'marker_rate'
  | 'healthy_rate'
  | 'crash_free_rate'
  | 'classifier_rate';

/**
 * A session health monitor: an alert on a health marker's rate (or the healthy,
 * crash-free or classifier rate), or a session-based SLO. See
 * `src/sentry/sessions_v2/monitors.py`.
 */
export interface SessionHealthDetectorConfig {
  kind: 'alert' | 'slo';
  metric: SessionHealthMetric;
  alertOn?: 'burn_rate' | 'budget_consumed';
  classifier?: string;
  detection?: 'static' | 'anomaly';
  environment?: string | null;
  groupBy?: string | null;
  markerId?: string;
  minSessions?: number;
  objective?: number;
  query?: string;
  sloWindowDays?: number;
  timeWindow?: number;
}

export interface SessionHealthDetector extends BaseDetector {
  readonly conditionGroup: MetricConditionGroup | null;
  readonly config: SessionHealthDetectorConfig;
  readonly type: 'session_health';
}

export interface SessionHealthDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  conditionGroup: {
    conditions: Array<Omit<MetricCondition, 'id'>>;
    logicType: DataConditionGroupLogicType;
  };
  config: SessionHealthDetectorConfig;
  type: 'session_health';
}

/**
 * A flag rollout guardrail: flag-on against flag-off sessions in the same
 * release and cohort. See `src/sentry/sessions_v2/flag_guardrail.py`.
 */
export interface FlagGuardrailDetectorConfig {
  flag: string;
  metric: Exclude<SessionHealthMetric, 'classifier_rate'>;
  cohorts?: string[];
  control?: string;
  environment?: string | null;
  markerId?: string;
  minSessions?: number;
  minZ?: number;
  query?: string;
  timeWindow?: number;
  treatment?: string;
}

export interface FlagGuardrailDetector extends BaseDetector {
  readonly conditionGroup: MetricConditionGroup | null;
  readonly config: FlagGuardrailDetectorConfig;
  readonly type: 'flag_rollout_guardrail';
}

export interface FlagGuardrailDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  conditionGroup: {
    conditions: Array<Omit<MetricCondition, 'id'>>;
    logicType: DataConditionGroupLogicType;
  };
  config: FlagGuardrailDetectorConfig;
  type: 'flag_rollout_guardrail';
}

export type Detector =
  | MetricDetector
  | UptimeDetector
  | CronDetector
  | ErrorDetector
  | IssueStreamDetector
  | AllProjectsDetector
  | PreprodDetector
  | SessionHealthDetector
  | FlagGuardrailDetector;

interface UpdateConditionGroupPayload {
  conditions: Array<Omit<MetricCondition, 'id'>>;
  logicType: MetricConditionGroup['logicType'];
}

interface UpdateSnubaDataSourcePayload {
  aggregate: string;
  dataset: string;
  environment: string | null;
  eventTypes: string[];
  query: string;
  queryType: number;
  timeWindow: number;
  extrapolationMode?: string;
}

interface UpdateUptimeDataSourcePayload {
  intervalSeconds: number;
  method: string;
  timeoutMs: number;
  traceSampling: boolean;
  url: string;
  assertion?: UptimeAssertion | null;
  body?: string | null;
  headers?: Array<[string, string]>;
}

export interface BaseDetectorUpdatePayload {
  name: string;
  owner: string | null;
  // Note: projectId is null for the AllProjectsDetector, but it cannot be updated.
  projectId: string;
  type: Detector['type'];
  workflowIds: string[];
  description?: string | null;
  enabled?: boolean;
}

export interface UptimeDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  config: UptimeDetectorConfig;
  dataSources: UpdateUptimeDataSourcePayload[];
  type: 'uptime_domain_failure';
}

export interface MetricDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  conditionGroup: UpdateConditionGroupPayload;
  config: MetricDetectorConfig;
  dataSources: UpdateSnubaDataSourcePayload[];
  type: 'metric_issue';
}

export interface CronDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  dataSources: Array<{config: MonitorConfig; name: string}>;
  type: 'monitor_check_in_failure';
}

export interface PreprodDetectorUpdatePayload extends BaseDetectorUpdatePayload {
  conditionGroup: UpdateConditionGroupPayload;
  config: {
    measurement: PreprodMeasurement;
    thresholdType: PreprodThresholdType;
    query?: string;
  };
  type: 'preprod_size_analysis';
}

export interface MetricConditionGroup {
  conditions: MetricCondition[];
  id: string;
  logicType: DataConditionGroupLogicType;
}

export interface MetricCondition {
  comparison: MetricDataCondition;
  id: string;
  type: DataConditionType;
  conditionResult?: any;
}

/**
 * See AnomalyDetectionHandler
 */
export interface AnomalyDetectionComparison {
  seasonality:
    | 'auto'
    | 'hourly'
    | 'daily'
    | 'weekly'
    | 'hourly_daily'
    | 'hourly_weekly'
    | 'hourly_daily_weekly'
    | 'daily_weekly';
  sensitivity: AlertRuleSensitivity;
  thresholdType: AlertRuleThresholdType;
}

type MetricDataCondition = AnomalyDetectionComparison | number;
