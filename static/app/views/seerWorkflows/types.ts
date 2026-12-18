import type {DataCondition} from 'sentry/types/workflowEngine/dataConditions';

import type {IssueTrigger} from './automations/issueTriggers';

type IssueFilter = Pick<DataCondition, 'type' | 'comparison'>;

export type WorkflowStrategy =
  | 'agentic_triage'
  | 'breached_metric_investigation'
  | 'duplicate_monitors'
  | 'triggered_investigation'
  | 'scheduled_investigation';

type SeerWorkflowError = {code: string; message: string};

/**
 * Something an execution produced, e.g. a linked investigation
 */
type ExecutionOutput = {id: string; title: string; type: 'investigation'};

type SeerWorkflowExecutionBase = {
  dateAdded: string;
  dateCompleted: string | null;
  dateUpdated: string;
  id: string;
  outputs: ExecutionOutput[];
  seerRunId: string | null;
};

type SeerWorkflowExecution = SeerWorkflowExecutionBase &
  (
    | {
        /**
         * Null for historical rows recorded before run lifecycle tracking
         */
        status: 'queued' | 'running' | 'complete' | null;
      }
    | {error: SeerWorkflowError; status: 'failed'}
  );

/**
 * The metric monitor breach that started a run
 */
type MonitorTrigger = {
  /**
   * The monitor may have since been deleted
   */
  detectorId: string;
  /**
   * Null when the monitor is deleted, moved out of the trigger's project, or the
   * viewer can't access it
   */
  detectorName: string | null;
  environment: string | null;
  eventId: string;
  /**
   * False once the triggering issue is deleted
   */
  groupExists: boolean;
  groupId: string;
  observedAt: string;
  occurrenceId: string;
  projectId: string;
  type: 'monitor';
  groupShortId?: string | null;
};

type IssueRunTrigger = {
  groupExists: boolean;
  groupId: string;
  groupShortId: string | null;
  projectId: string;
  trigger: IssueTrigger;
  type: 'issue';
};

/**
 * A scheduled run
 */
type CronTrigger = {type: 'cron'};

/**
 * A run a user started by hand
 */
type ManualTrigger = {
  type: 'manual';
  /**
   * The user who started the run, when known
   */
  userId?: string | null;
};

/**
 * What started a run. Discriminated by `type`; add new trigger variants to this union.
 */
type WorkflowTrigger = MonitorTrigger | IssueRunTrigger | CronTrigger | ManualTrigger;

type SeerAutomationRunBase = {
  configId: string;
  /**
   * The automation's user-supplied name. Null when unnamed
   */
  configName: string | null;
  dateAdded: string;
  dateCompleted: string | null;
  dateUpdated: string;
  executions: SeerWorkflowExecution[];
  id: string;
  strategy: string;
  trigger: WorkflowTrigger | null;
};

export type SeerAutomationRun = SeerAutomationRunBase &
  (
    | {
        /**
         * Null for historical rows recorded before run lifecycle tracking
         */
        status: 'queued' | 'running' | 'complete' | null;
      }
    | {
        // Null when failed executions carry the error details.
        error: SeerWorkflowError | null;
        status: 'failed' | 'rejected';
      }
  );

export type SeerAutomationRunStatus = SeerAutomationRun['status'];

export type SeerAutomationRunsResponse = {runs: SeerAutomationRun[]};

export type WorkflowDisplayStatus =
  | 'succeeded'
  | 'failed'
  | 'skipped'
  | 'running'
  | 'partial';

export type SeerServiceAccountResponse = {
  allProjects: boolean;
  projectIds: number[];
  scopes: string[];
  serviceAccountId: string;
};

export type SeerWorkflowSlackChannel = {
  channelId: string;
  channelName: string;
  integrationId: string;
};

type SeerWorkflowSlackChannelRequest = {integrationId: string} & (
  | {channelId: string; channelName?: string}
  | {channelName: string; channelId?: string}
);

type SeerWorkflowActionSettings =
  | {prompt: string}
  | {skill: 'agentic_triage'}
  | Record<string, never>;

export type SeerWorkflowConfigResponse = {
  actionSettings: SeerWorkflowActionSettings;
  /**
   * When a scheduled automation runs. Null when it has no saved schedules
   */
  cronSchedules: WorkflowCronSchedule[] | null;
  dateAdded: string;
  dateUpdated: string;
  enabled: boolean;
  /**
   * Empty means all environments
   */
  environments: string[];
  filters: Record<string, unknown>;
  id: string;
  /**
   * Workflow engine filter conditions an issue must match
   */
  issueFilters: IssueFilter[];
  monitorIds: number[];
  /**
   * When the automation next starts on its schedule. Null when it is paused or has
   * nothing scheduled
   */
  nextFireAt: string | null;
  outputPolicy: Record<string, unknown>;
  /**
   * [-1] for all projects, [] for none, otherwise selected project IDs
   */
  projects: number[];
  seededDefault: string | null;
  serviceAccount: SeerServiceAccountResponse | null;
  slackChannel: SeerWorkflowSlackChannel | null;
  strategy: string;
  triggers: IssueTrigger[] | null;
  version: number;
  /**
   * ID of the user who created the config. Omitted if unset
   */
  createdBy?: string;
  /**
   * When the latest visible run started. Omitted if there are none
   */
  dateLastRun?: string;
  /**
   * Status of the latest visible run. Omitted if there are none
   */
  lastRunStatus?: SeerAutomationRunStatus;
  name?: string;
  /**
   * ID of the user who last updated the config. Omitted if unset
   */
  updatedBy?: string;
};

/**
 * Service account settings sent when creating or updating a workflow config
 */
type SeerServiceAccountRequest = {
  allProjects: boolean;
  projectIds: number[];
  scopes: string[];
};

/**
 * Body of a POST to create a workflow config
 */
/**
 * When a scheduled automation runs
 */
type WorkflowCronSchedule = {
  /**
   * Five field crontab expression, e.g. `0 0 * * *`
   */
  crontab: string;
  /**
   * IANA timezone the crontab is evaluated in, e.g. `America/New_York`
   */
  timezone: string;
};

type SeerWorkflowConfigCreateFields = {
  serviceAccount: SeerServiceAccountRequest;
  enabled?: boolean;
  /**
   * Empty means all environments
   */
  environments?: string[];
  name?: string | null;
  slackChannel?: SeerWorkflowSlackChannelRequest | null;
};

export type SeerWorkflowConfigCreateRequest = SeerWorkflowConfigCreateFields &
  (
    | {
        cronSchedules: WorkflowCronSchedule[];
        strategy: 'scheduled_investigation';
        actionSettings?: SeerWorkflowActionSettings;
        /**
         * [-1] for all projects, otherwise selected project IDs. Omitted means none
         */
        projectIds?: number[];
      }
    | {
        actionSettings: {prompt: string};
        strategy: 'triggered_investigation';
        triggers: IssueTrigger[];
        issueFilters?: IssueFilter[];
        monitorIds?: number[];
        projectIds?: number[];
      }
    | {
        strategy: 'breached_metric_investigation';
        /**
         * Their projects come from the connected monitors
         */
        monitorIds?: number[];
      }
  );

type SeerWorkflowConfigUpdateFields = {
  enabled?: boolean;
  /**
   * Empty means all environments
   */
  environments?: string[];
  name?: string;
  serviceAccount?: SeerServiceAccountRequest;
  slackChannel?: SeerWorkflowSlackChannelRequest | null;
};

// A PUT body has no strategy to key on, so each side rules out the other's fields
export type SeerWorkflowConfigUpdateRequest = SeerWorkflowConfigUpdateFields &
  (
    | {
        actionSettings?: SeerWorkflowActionSettings;
        cronSchedules?: WorkflowCronSchedule[];
        issueFilters?: never;
        monitorIds?: never;
        /**
         * [-1] for all projects, otherwise selected project IDs
         */
        projectIds?: number[];
        triggers?: never;
      }
    | {
        actionSettings?: {prompt: string};
        cronSchedules?: never;
        issueFilters?: IssueFilter[];
        /**
         * Replaces the monitors whose issues start a run
         */
        monitorIds?: number[];
        projectIds?: never;
        triggers?: IssueTrigger[];
      }
    | {
        actionSettings?: never;
        cronSchedules?: never;
        issueFilters?: never;
        monitorIds?: number[];
        projectIds?: never;
        triggers?: never;
      }
  );

export type SeerWorkflowConfigsResponse = {configs: SeerWorkflowConfigResponse[]};
