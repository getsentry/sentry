import type {AvatarUser} from 'sentry/types/user';
import type {SnubaQuery} from 'sentry/types/workflowEngine/detectors';
import type {ToolResult} from 'sentry/views/seerExplorer/types';

import type {
  ActionRequestError,
  ActionRequestFollowUp,
  CannotApplyReason,
  InvestigationDetectorValues,
} from './api';

/**
 * The scalar head of an agentic run, served inline with an investigation so a
 * caller can tell one apart without a second request.
 *
 * This is the only marker an investigation carries for being agentic: it is
 * `null` on manual and template investigations, whose orchestration endpoint
 * 404s. Anything that needs the full run state fetches the projection.
 */
type InvestigationOrchestrationSummary = {
  heartbeatAt: string | null;
  notebookRevision: number;
  phase: InvestigationOrchestrationPhase;
  status: InvestigationOrchestrationStatus;
};

/**
 * What started an investigation: the automation run that created it, else the
 * user who did.
 */
export type InvestigationTrigger =
  | {
      automation: {id: string; name: string | null; strategy: string};
      runId: string;
      type: 'automation';
    }
  | {type: 'user'; user: AvatarUser};

export type InvestigationListItem = {
  blockCount: number;
  createdBy: string | null;
  dateCreated: string;
  dateUpdated: string;
  id: string;
  isFavorited: boolean;
  sourceType: string;
  status: string;
  summary: string | null;
  summaryDescription: string | null;
  title: string;
  version: number;
  orchestration?: InvestigationOrchestrationSummary | null;
  trigger?: InvestigationTrigger | null;
  workflowStatus?: WorkflowReport['status'];
};

// Expand this response type as the detail UI begins consuming additional fields.
// The complete server response is retained at runtime in the query cache.
export type InvestigationBlock = {
  config: Record<string, unknown>;
  content: string;
  createdBy: string | null;
  currentExecution: InvestigationBlockExecution | null;
  dependencies: string[];
  display: Record<string, unknown>;
  generatedContent: string;
  generationPrompt: string;
  id: string;
  kind: InvestigationBlockKind;
  lastEditedBy: string | null;
  output: unknown;
  outputStatus: InvestigationExecutionStatus;
  parameterKeys: string[];
  position: number;
  staleAt: string | null;
  title: string;
  version: number;
  embed?: {body: Record<string, unknown>; name: string} | null;
  embedSource?: string | null;
  embedSummary?: string | null;
  producerKey?: string | null;
};

export type InvestigationBlockKind = 'embed' | 'query' | 'text';

export type InvestigationViewer = {active: boolean; lastSeen: string; userId: string};

export type InvestigationComment = {
  /** Null once the author's account is deleted. */
  author: AvatarUser | null;
  /** Null for a comment on the investigation as a whole. */
  blockId: string | null;
  body: string;
  dateCreated: string;
  dateUpdated: string;
  id: string;
  mentions: Array<{actor_type: 'User' | 'Team'; id: number; slug: string | null}>;
};

export type InvestigationExecutionStatus =
  | 'notRun'
  | 'available'
  | 'restricted'
  | 'pending'
  | 'running'
  | 'awaiting_input'
  | 'stopping'
  | 'completed'
  | 'failed'
  | 'cancelled';

type InvestigationBlockExecution = {
  completedAt: string | null;
  error: {code?: string; message?: string} | null;
  id: string;
  startedAt: string | null;
  status: InvestigationExecutionStatus;
  executor?: string;
  schemaVersion?: number;
};

export type InvestigationTranscriptBlock = {
  artifacts: Array<{data: Record<string, unknown> | null; key: string; reason: string}>;
  id: string;
  loading: boolean;
  message: {
    content: string | null;
    role: 'user' | 'assistant' | 'tool_use';
    metadata?: Record<string, string> | null;
    thinking_content?: string | null;
    tool_calls?: Array<{args: string; function: string; id?: string | null}> | null;
  };
  timestamp: string;
  toolLinks: Array<{kind: string; params: Record<string, unknown>} | null> | null;
  toolResults: Array<{
    content: string;
    tool_call_function: string;
    tool_call_id: string;
    structuredContent?: ToolResult['structuredContent'];
  } | null> | null;
};

type InvestigationPendingUserInput = {
  data: Record<string, unknown>;
  id: string;
  input_type: 'ask_user_question';
};

export type InvestigationExecutionDetail = {
  blocks: InvestigationTranscriptBlock[];
  error: {code?: string; message?: string} | null;
  id: string;
  partialMarkdown: string | null;
  pendingUserInput: InvestigationPendingUserInput | null;
  status: InvestigationExecutionStatus;
  transcriptTruncated: boolean;
};

export type InvestigationQueryOutput = {
  chart: Record<string, unknown> | null;
  chartUnavailableReason: string | null;
  isEmpty: boolean;
  preferredView: 'chart' | 'table';
  queryLinks: Array<{kind: string; params: Record<string, unknown>}>;
  schemaVersion: number;
  tableMarkdown: string;
};

export type WorkflowReport = {
  active: boolean;
  activity: string[];
  hypotheses: InvestigationHypothesis[];
  hypothesisBlockKeys: string[];
  runId: string;
  summary: string | null;
  activeSeconds?: number | null;
  awaitingHypotheses?: boolean;
  canCommand?: boolean;
  canSteer?: boolean;
  clockRunning?: boolean;
  currentActivity?: Array<
    InvestigationToolActivity | {id: string; kind: 'thought'; text: string}
  >;
  elapsedSeconds?: number | null;
  error?: string | null;
  nextStepStatus?: string | null;
  participants?: Array<{name: string; email?: string}>;
  pendingInputs?: Array<{inputId: string; nodeId: string; questions: string[]}>;
  phase?: InvestigationOrchestrationPhase;
  primaryHypothesisId?: string | null;
  queued?: boolean;
  reportReady?: boolean;
  status?:
    | 'pending'
    | 'running'
    | 'awaiting_input'
    | 'succeeded'
    | 'failed'
    | 'cancelled';
  titlePreview?: string | null;
};

export type InvestigationHighlightQuery = {
  end: string;
  projectId: string;
  snubaQuery: Omit<SnubaQuery, 'id'>;
  start: string;
  title: string;
  monitorId?: string;
  requestsQuery?: Omit<SnubaQuery, 'id'>;
};

export type InvestigationDetail = InvestigationListItem & {
  actionRequests?: InvestigationActionRequest[];
  blocks?: InvestigationBlock[];
  filters?: Record<string, unknown>;
  parameters?: unknown[];
  projectIds?: number[];
  source?: {
    ref: Record<string, unknown>;
    revision: number | null;
    type: string;
    highlightQuery?: InvestigationHighlightQuery;
    snapshot?: Record<string, unknown>;
  };
  workflowLaunch?: {detail: string; status: 'starting' | 'unconfirmed' | 'failed'};
  workflowReport?: WorkflowReport;
};

export type MetricOpenPeriodInvestigationSource = {
  ref: {groupId: string; openPeriodId: string};
  type: 'metric_open_period';
};

export type ManualInvestigationSource = {
  type: 'manual';
  /** Without a non-blank prompt, the run waits for input. */
  prompt?: string;
  /** Context forwarded to the investigation agent as evidence. */
  seed?: Record<string, unknown>;
  /** Timezone-aware ISO-8601 range for the run to look at. */
  timeRange?: {end: string; start: string};
};

export type InvestigationCandidate = (
  | {status: 'investigate'}
  | {status: 'unavailable'}
  | {investigationId: string; status: 'view'}
) & {workflowInvestigationId?: string};

// The orchestration projection: the whole live state of an agentic run, which
// Seer pushes as one JSON blob on every orchestration event and Sentry serves
// from `/investigations/$notebookId/orchestration/`. The server contract
// lives in `src/sentry/investigations/contracts.py` — keep these types in step
// with it.
//
// Those serializers are deliberately relaxed: fields Sentry does not know about
// pass straight through instead of failing validation, so Seer can ship a new
// field ahead of a Sentry deploy. `InvestigationOrchestrationOpenString` encodes
// the same tolerance for enum values — a status Sentry has never heard of still
// typechecks, so a `switch` over one has to keep its default branch.

/** A known set of string values that still accepts one Seer added later. */
type InvestigationOrchestrationOpenString<T extends string> = T | (string & {});

export type InvestigationOrchestrationPhase = InvestigationOrchestrationOpenString<
  | 'intake'
  | 'broad_scan'
  | 'planning'
  | 'investigating'
  | 'judging'
  | 'reporting'
  | 'metadata'
  | 'completed'
  | 'failed'
  | 'cancelled'
>;

export type InvestigationOrchestrationStatus = InvestigationOrchestrationOpenString<
  'pending' | 'processing' | 'awaiting_input' | 'completed' | 'failed' | 'cancelled'
>;

/** Lifecycle of agent work, including skipped verification checks. */
type InvestigationOrchestrationWorkStatus = InvestigationOrchestrationOpenString<
  | 'not_started'
  | 'queued'
  | 'running'
  | 'blocked'
  | 'reauth_required'
  | 'stalled'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'skipped'
>;

/**
 * What the UI shows for a hypothesis. The server folds the agent's verdict and
 * the user's disposition into the run status to produce this, so it — not
 * `status` — is what a hypothesis card renders.
 * Mirrors `EFFECTIVE_HYPOTHESIS_STATUSES`.
 */
export type InvestigationHypothesisStatus = InvestigationOrchestrationOpenString<
  | 'pending'
  | 'investigating'
  | 'supported'
  | 'refuted'
  | 'inconclusive'
  | 'accepted'
  | 'rejected'
  | 'failed'
  | 'cancelled'
>;

export type InvestigationDetectorChangeKey = keyof InvestigationDetectorValues;

export type InvestigationUpdateDetectorAction = {
  before: InvestigationDetectorValues;
  changes: InvestigationDetectorValues;
  detectorId: string;
  kind: 'update_detector';
};

export type InvestigationConnectTelemetryAction = {
  kind: 'connect_telemetry';
  provider: 'datadog' | 'gcp' | 'grafana';
};

export type InvestigationAction =
  | InvestigationUpdateDetectorAction
  | InvestigationConnectTelemetryAction;

export type InvestigationActionRequestAnchor = {
  blockId: string | null;
  id: string;
  type: InvestigationOrchestrationOpenString<'block' | 'hypothesis'>;
};

export type InvestigationActionRequest = {
  action: InvestigationAction | null;
  anchor: InvestigationActionRequestAnchor | null;
  appliedBy: AvatarUser | null;
  appliedDetails: Record<string, unknown> | null;
  canApply: boolean;
  cannotApplyReason: InvestigationOrchestrationOpenString<CannotApplyReason> | null;
  dateApplied: string | null;
  dateCreated: string;
  error: ActionRequestError | null;
  followUp: ActionRequestFollowUp | null;
  id: string;
  impact: string | null;
  key: string;
  primary: boolean;
  rationale: string;
  reason: string | null;
  reportRevision: number;
  state: InvestigationOrchestrationOpenString<
    'suggested' | 'applied' | 'failed' | 'superseded' | 'withdrawn'
  >;
  title: string;
};

export type InvestigationActionRequestApplyResponse = {
  actionRequest: InvestigationActionRequest;
};

type InvestigationOrchestrationError = {
  code: string;
  message: string;
  retryable: boolean;
  occurredAt?: string;
  requestId?: string;
  source?: string | null;
};

export type InvestigationToolActivity = {
  id: string;
  kind: InvestigationOrchestrationOpenString<'api' | 'library' | 'step' | 'tool'>;
  status: InvestigationOrchestrationOpenString<
    'queued' | 'running' | 'completed' | 'failed'
  >;
  title: string;
};

/** The agent's reasoning before the calls that follow it in the same phase. */
export type InvestigationThought = {
  id: string;
  text: string;
  /** The tool activity entry this came before; null until a call follows it. */
  beforeActivityId?: string | null;
};

type InvestigationOrchestrationEvidence = {
  data: Record<string, unknown>;
  id: string;
  kind: InvestigationOrchestrationOpenString<
    | 'issue'
    | 'event'
    | 'trace'
    | 'profile'
    | 'replay'
    | 'query'
    | 'chart'
    | 'release'
    | 'monitor'
    | 'external'
    | 'other'
  >;
  title: string;
  reference?: string | null;
  summary?: string | null;
  url?: string | null;
};

/** One check planned against a hypothesis, including checks skipped by the agent. */
export type InvestigationVerificationStep = {
  error: InvestigationOrchestrationError | null;
  evidence: InvestigationOrchestrationEvidence[];
  id: string;
  method: string;
  objective: string;
  order: number;
  result: string | null;
  status: InvestigationOrchestrationWorkStatus;
  title: string;
};

type InvestigationAgentVerdict = {
  confidence: number;
  rationale: string;
  refutingEvidenceIds: string[];
  remainingGaps: string[];
  supportingEvidenceIds: string[];
  verdict: InvestigationOrchestrationOpenString<'supported' | 'refuted' | 'inconclusive'>;
};

export type InvestigationHypothesis = {
  confidence: number | null;
  decisionSource: InvestigationOrchestrationOpenString<'none' | 'agent' | 'user'>;
  effectiveStatus: InvestigationHypothesisStatus;
  error: InvestigationOrchestrationError | null;
  evidence: InvestigationOrchestrationEvidence[];
  id: string;
  order: number;
  rationale: string;
  statement: string;
  status: InvestigationOrchestrationWorkStatus;
  agentVerdict?: InvestigationAgentVerdict | null;
  attempt?: number;
  automaticRetryCount?: number;
  heartbeatAt?: string | null;
  investigatorRunId?: number | null;
  notebookBlockKey?: string;
  thoughts?: InvestigationThought[];
  toolActivity?: InvestigationToolActivity[];
  /**
   * Absent, not empty, until the agent has planned any checks: the contract
   * declares this `required=False` with no default, so DRF omits the key
   * entirely rather than sending `[]`.
   */
  verificationSteps?: InvestigationVerificationStep[];
};

type InvestigationOrchestrationReport = {
  currentBlockKey: string | null;
  error: InvestigationOrchestrationError | null;
  includedHypothesisIds: string[];
  metadata: {
    error: InvestigationOrchestrationError | null;
    status: InvestigationOrchestrationOpenString<
      'not_started' | 'generating' | 'completed' | 'failed'
    >;
    summary: string | null;
    summaryDescription: string | null;
    title: string | null;
  };
  notebookRevision: number;
  primaryHypothesisId: string | null;
  revision: number;
  status: InvestigationOrchestrationOpenString<
    | 'not_started'
    | 'waiting'
    | 'composing'
    | 'completed'
    | 'partial_failed'
    | 'failed'
    | 'cancelled'
  >;
  automaticRetryCount?: number;
  currentBlockStatus?: InvestigationOrchestrationWorkStatus | null;
  currentBlockThoughts?: InvestigationThought[];
  currentBlockToolActivity?: InvestigationToolActivity[];
  heartbeatAt?: string | null;
  nextStep?: {
    error: InvestigationOrchestrationError | null;
    status: InvestigationOrchestrationOpenString<
      'not_started' | 'generating' | 'completed' | 'failed'
    >;
    automaticRetryCount?: number;
  } | null;
  suggestedHypotheses?: Array<{statement: string; rationale?: string | null}>;
};

export type InvestigationOrchestration = {
  broadScan: {
    error: InvestigationOrchestrationError | null;
    status: InvestigationOrchestrationWorkStatus;
    summary: string | null;
    attempt?: number;
    automaticRetryCount?: number;
    heartbeatAt?: string | null;
    runId?: number | string | null;
    thoughts?: InvestigationThought[];
    toolActivity?: InvestigationToolActivity[];
  };
  errors: InvestigationOrchestrationError[];
  generation: number;
  heartbeatAt: string | null;
  hypotheses: InvestigationHypothesis[];
  investigationId: string;
  notebookRevision: number;
  phase: InvestigationOrchestrationPhase;
  report: InvestigationOrchestrationReport;
  runId: string | null;
  sourceType: InvestigationOrchestrationOpenString<'manual' | 'breached_metric'>;
  status: InvestigationOrchestrationStatus;
  updatedAt: string;
  workflowVersion: number;
  activeSince?: string | null;
  /** Active work only; absent on runs created before timing was tracked. */
  activeTimeElapsedSeconds?: number | null;
  finishedAt?: string | null;
  pendingInput?: {
    prompt: string;
    /** What the run is waiting for. Optional on the wire. */
    missingFields?: Array<'prompt' | 'time_range'>;
  } | null;
  /** Fresh API server time, independent of the projection's last update. */
  serverTime?: string;
  startedAt?: string | null;
  steeringIntents?: Array<{
    createdAt: string;
    id: string;
    instruction: string;
    requestId: string;
    target: InvestigationOrchestrationOpenString<
      'workflow' | 'hypothesis' | 'report' | 'block'
    >;
    targetId: string | null;
  }>;
};

/**
 * A viewer-issued instruction to a running workflow, from `COMMAND_VALIDATORS`.
 * Only `provide_input` is sent from here; the others are left out until
 * something sends them. The inner payload stays camelCase because the server
 * only case-converts the envelope keys.
 */
export type InvestigationOrchestrationCommand = {
  type: 'provide_input';
  prompt?: string;
  timeRange?: {end: string; start: string};
};

export type InvestigationOrchestrationCommandVariables = {
  command: InvestigationOrchestrationCommand;
  /**
   * The version the caller believes it is acting on. The server rejects the
   * command with a 409 if the workflow has moved on, so pass the version from
   * the projection this command was composed against.
   */
  expectedWorkflowVersion: number;
  /**
   * Idempotency key. A repeat of the same id is accepted and reported back as a
   * duplicate rather than applied twice.
   */
  requestId: string;
};

export type InvestigationOrchestrationCommandResponse = {
  accepted: boolean;
  duplicate: boolean;
  projection: InvestigationOrchestration;
  requestId: string;
  runId: string | null;
  workflowVersion: number;
};
