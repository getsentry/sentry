import {useCallback, useMemo, useRef, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {useModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {
  getRefusedPRMessage,
  getRefusedStepMessage,
} from 'sentry/components/seer/outOfCredits/messages';
import {t} from 'sentry/locale';
import {useServiceWorker} from 'sentry/serviceWorker/client/serviceWorkerContext';
import type {Group} from 'sentry/types/group';
import type {User} from 'sentry/types/user';
import {isArrayOf, isString} from 'sentry/types/utils';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getDateFromTimestampAssumeUtc} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {isDemoModeActive} from 'sentry/utils/demoMode';
import {
  seerCreditChecksFilter,
  type SeerCreditDenialReason,
} from 'sentry/utils/seer/useSeerCreditCheck';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {makeSeerPathname, makeSeerQuery} from 'sentry/views/issueDetails/autofix/utils';
import {groupQueryFilter} from 'sentry/views/issueDetails/useGroup';
import {
  isArtifact,
  isExplorerCodingAgentState,
  isExplorerFilePatch,
  isRepoPRState,
  type Artifact,
  type Block,
  type ExplorerCodingAgentState,
  type ExplorerFailureReason,
  type ExplorerFilePatch,
  type RepoPRState,
  type SeerExplorerRunId,
} from 'sentry/views/seerExplorer/types';
import {collectArtifacts} from 'sentry/views/seerExplorer/utils';

import {AutofixCursorGithubAccessModal} from './autofixCursorGithubAccessModal';
import {CodingAgentHandoffPermissionsModal} from './autofixGithubAppPermissionsModal';
import {AutofixGithubCopilotPurchaseModal} from './autofixGithubCopilotPurchaseModal';
import {continueRunData, getAutofixRunId, matchesAutofixRunId} from './autofixRunId';
import {CodingAgentStatus} from './types';
import {needsGitHubAuth, type CodingAgentIntegration} from './useAutofix';

/**
 * Available autofix steps that can be triggered via the Explorer.
 */
interface CodingAgentError {
  id: number;
  message: string;
}

export type AutofixExplorerStep =
  | 'root_cause'
  | 'solution'
  | 'code_changes'
  | 'pr_iteration';

/**
 * Artifact data types matching the backend Pydantic schemas.
 */
export interface RootCauseArtifact {
  five_whys: string[];
  one_line_description: string;
  cause?: string;
  reproduction_steps?: string[];
}

export function isLegacyAutofixRun(runState: ExplorerAutofixState | null): boolean {
  return runState !== null && !runState.billing_feature;
}

export function isRootCauseArtifact(
  value: unknown
): value is Artifact<RootCauseArtifact> {
  if (!isArtifact(value)) {
    return false;
  }
  const data = value.data;
  if (data === null || typeof data !== 'object') {
    return false;
  }
  return (
    isString(data.one_line_description) &&
    isArrayOf(data.five_whys, isString) &&
    (!defined(data.reproduction_steps) || isArrayOf(data.reproduction_steps, isString))
  );
}

export interface SingleRunStop {
  reason: string;
  suggestion: string;
}

function isSingleRunStopArtifact(value: unknown): value is Artifact<SingleRunStop> {
  return (
    isArtifact(value) &&
    value.key === SINGLE_RUN_STOP_KEY &&
    isString(value.data?.reason) &&
    isString(value.data?.suggestion)
  );
}

export function getSingleRunStop(section: AutofixSection): SingleRunStop | null {
  if (section.status !== 'completed') {
    return null;
  }
  return section.artifacts.findLast(isSingleRunStopArtifact)?.data ?? null;
}

export interface SolutionStep {
  description: string;
  title: string;
}

function isSolutionStep(value: unknown): value is SolutionStep {
  if (value === null || typeof value !== 'object') {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return isString(obj.title) && isString(obj.description);
}

export interface SolutionArtifact {
  one_line_summary: string;
  steps: SolutionStep[];
}

export function isSolutionArtifact(value: unknown): value is Artifact<SolutionArtifact> {
  if (!isArtifact(value)) {
    return false;
  }
  const data = value.data;
  if (data === null || typeof data !== 'object') {
    return false;
  }
  return isString(data.one_line_summary) && isArrayOf(data.steps, isSolutionStep);
}

export function isCodeChangesArtifact(value: unknown): value is ExplorerFilePatch[] {
  return isArrayOf(value, isExplorerFilePatch) && value.length > 0;
}

export function isPullRequestsArtifact(value: unknown): value is RepoPRState[] {
  return isArrayOf(value, isRepoPRState) && value.length > 0;
}

export function isCodingAgentsArtifact(
  value: unknown
): value is ExplorerCodingAgentState[] {
  return isArrayOf(value, isExplorerCodingAgentState) && value.length > 0;
}

/**
 * State returned from the Explorer autofix endpoint.
 * This extends the SeerExplorer types with autofix-specific data.
 */
/**
 * Feedback source wire types, mirroring the pydantic discriminated union in
 * `src/sentry/seer/autofix/pr_iteration/types.py` (`FeedbackSource`). Each
 * member is keyed by `type`; narrow on it before reading member fields.
 */
interface UserUiFeedbackSource {
  type: 'user-ui';
  user?: User;
  user_feedback?: string;
  user_id?: number;
}

interface GithubPrCommentFeedbackSource {
  type: 'github-pr-comment';
  comment?: {html_url?: string; user?: {login: string}};
}

interface GithubPrReviewCommentFeedbackSource {
  type: 'github-pr-review-comment';
  author_is_bot?: boolean;
  comment?: {html_url?: string; user?: {login: string}};
  // The review this inline comment was submitted as part of. Shared with the
  // review body's `review_id` so the UI can group a review's body and its inline
  // comments under one parent. Optional: absent on feedback serialized before
  // the backend began emitting it, and on comments left outside a review.
  review_id?: number;
}

interface GithubPrReviewBodyFeedbackSource {
  type: 'github-pr-review-body';
  // The review's summary body is its own feedback item, keyed by `review_id` and
  // labelled by `review_state` (approved / changes_requested / commented / …).
  author_is_bot?: boolean;
  body?: string;
  html_url?: string;
  review_id?: number;
  review_state?: string;
  // The review author, carried the same way an inline comment carries its author
  // on `comment.user`, so the UI can render the reviewer's avatar on the review
  // header. Absent on feedback serialized before the backend began emitting it.
  user?: {login?: string};
}

interface CheckSuiteFeedbackSource {
  app_name: string;
  event: {check_suite: {head_sha: string; id: number}; repository: {html_url: string}};
  type: 'check-suite';
}

type RawFeedbackSource =
  | UserUiFeedbackSource
  | GithubPrCommentFeedbackSource
  | GithubPrReviewCommentFeedbackSource
  | GithubPrReviewBodyFeedbackSource
  | CheckSuiteFeedbackSource;
export interface RawFeedback {
  text: string;
  source?: RawFeedbackSource;
  timestamp?: string;
  // Short display label derived from the source, serialized on `Feedback`.
  ui_text?: string;
}

export interface ExplorerAutofixState {
  blocks: Block[];
  run_id: number;
  status: 'processing' | 'completed' | 'error' | 'awaiting_user_input';
  updated_at: string;
  /** The saved SeerBillingFeature. Null means the run has no attribution. */
  billing_feature?: number | null;
  coding_agents?: Record<string, ExplorerCodingAgentState>;
  credit_denial_reason?: SeerCreditDenialReason | null;
  failure_reason?: ExplorerFailureReason | null;
  feature_id?: string | null;
  pending_user_input?: {
    data: Record<string, unknown>;
    id: string;
    input_type: 'file_change_approval' | 'ask_user_question';
  } | null;
  // Credits refused the run's next step, so its queued feedback waits. Null while a turn
  // runs or iteration is paused.
  pr_iteration_out_of_credits?: PrIterationOutOfCredits | null;
  pr_iteration_paused?: boolean;
  queued_feedback?: RawFeedback[];
  repo_pr_states?: Record<string, RepoPRState>;
  sentry_run_id?: string | null;
  warnings?: Array<{warning_type: string; installation_id?: string; repo_name?: string}>;
}

interface PrIterationOutOfCredits {
  denial_reason: SeerCreditDenialReason | null;
  // What the latest PR iteration left unfinished.
  unfinished_action: 'agent_turn' | 'push' | 'branch_moved_retry' | null;
}

/**
 * Response from the autofix endpoint.
 */
export interface ExplorerAutofixResponse {
  autofix: ExplorerAutofixState | null;
  formatted?: {content: string; format: string};
}

/**
 * Poll interval while a run is active, so streaming blocks show up promptly in
 * the drawer.
 */
const ACTIVE_POLL_INTERVAL = 1000;

/**
 * Poll interval while idle and only watching an already created PR. These are
 * slow external events (automated CI iteration pushes, review comments), so
 * polling stays cheap rather than matching the active-run rate.
 */
const PR_POLL_INTERVAL = 10000;

/**
 * Each PR-watch poll reloads the whole run state in Seer, so a tab left open on
 * a long run must not poll it forever. Polling slows down once the run has been
 * quiet for a while and stops after an hour. Focusing the window refetches.
 */
const PR_POLL_IDLE_INTERVAL = 60_000;
const PR_POLL_IDLE_AFTER_MS = 10 * 60_000;
const PR_POLL_STOP_AFTER_MS = 60 * 60_000;

export function explorerAutofixApiOptions(orgSlug: string, groupId: string) {
  return apiOptions.as<ExplorerAutofixResponse>()(
    '/organizations/$organizationIdOrSlug/issues/$issueId/autofix/',
    {
      path: {organizationIdOrSlug: orgSlug, issueId: groupId},
      query: {mode: 'explorer', llmFormat: 'markdown'},
      staleTime: 30_000,
    }
  );
}

const makeInitialExplorerAutofixData = (): ExplorerAutofixResponse => ({autofix: null});

/**
 * Pulls a readable message out of an API error, falling back to `fallback`.
 * Only `{detail: "..."}` is surfaced; serializer validation errors are for us,
 * not for the user, so they fall back too.
 */
function getApiErrorMessage(e: unknown, fallback = 'An error occurred'): string {
  const detail = (e as {responseJSON?: {detail?: unknown}} | null | undefined)
    ?.responseJSON?.detail;
  return isString(detail) ? detail : fallback;
}

/**
 * A step refused because another one is still running on the same run.
 *
 * The endpoint returns several different 409s, and only this one is
 * recoverable, so the machine-readable code decides — the detail text is free
 * to be reworded. The body carries the live run's ids in the shape a success
 * response uses.
 */
function isRunInFlightError(
  e: unknown
): e is {responseJSON: {run_id: number; sentry_run_id?: string | null}} {
  const error = e as
    | {responseJSON?: {code?: unknown; run_id?: unknown}; status?: number}
    | null
    | undefined;
  return (
    error?.status === 409 &&
    error.responseJSON?.code === 'run_in_flight' &&
    defined(error.responseJSON.run_id)
  );
}

/**
 * A new run refused because the organization is missing a supported SCM
 * integration or the project has no connected repositories.
 *
 * Kickoffs are gated on the same Seer setup checks AutofixContent renders, so
 * this 409 should be rare; the machine-readable code decides which check
 * failed, and the detail text is user-facing copy telling the user what to set
 * up. Unlike isRunInFlightError there is no live run to recover by refetching —
 * setup must be completed first.
 */
function isAutofixSetupRequiredError(
  e: unknown
): e is {responseJSON: {code: 'scm_integration_required' | 'repos_not_linked'}} {
  const error = e as
    | {responseJSON?: {code?: unknown}; status?: number}
    | null
    | undefined;
  const code = error?.responseJSON?.code;
  return (
    error?.status === 409 &&
    (code === 'scm_integration_required' || code === 'repos_not_linked')
  );
}

interface OutOfCreditsError {
  responseJSON: {
    code: 'seer_out_of_credits';
    /**
     * Null when billing doesn't say why. Missing from backends that predate it.
     */
    denialReason?: SeerCreditDenialReason | null;
  };
  status: 402;
}

/**
 * A step or PR the backend refused because the organization can't afford it in
 * Seer credits. The triggers' credit checks fail open and can be out of date, so
 * the backend has the final say.
 */
export function isOutOfCreditsError(e: unknown): e is OutOfCreditsError {
  const error = e as
    | {responseJSON?: {code?: unknown}; status?: number}
    | null
    | undefined;
  return error?.status === 402 && error.responseJSON?.code === 'seer_out_of_credits';
}

const makeErrorExplorerAutofixData = (errorMessage: string): ExplorerAutofixResponse => ({
  autofix: {
    run_id: 0,
    blocks: [
      {
        id: 'error',
        message: {role: 'assistant', content: `Error: ${errorMessage}`},
        timestamp: new Date().toISOString(),
        loading: false,
      },
    ],
    status: 'error',
    updated_at: new Date().toISOString(),
  },
});

/**
 * Determines if we're actively processing (fast polling needed).
 */
const isActivelyProcessing = (
  autofixState: ExplorerAutofixState | null,
  runStarted: boolean
): boolean => {
  if (!autofixState) {
    return runStarted;
  }

  // Check if any PR is being created
  const anyPRCreating = Object.values(autofixState.repo_pr_states ?? {}).some(
    state => state.pr_creation_status === 'creating'
  );

  const anyCodingAgentsRunning = Object.values(autofixState.coding_agents ?? {}).some(
    codingAgent =>
      codingAgent.status === CodingAgentStatus.PENDING ||
      codingAgent.status === CodingAgentStatus.RUNNING
  );

  return (
    autofixState.status === 'processing' ||
    autofixState.blocks.some(block => block.loading) ||
    anyPRCreating ||
    anyCodingAgentsRunning
  );
};

const hasQueuedFeedback = (autofixState: ExplorerAutofixState | null): boolean =>
  (autofixState?.queued_feedback ?? []).length > 0;

const hasCreatedPullRequest = (autofixState: ExplorerAutofixState | null): boolean =>
  Object.values(autofixState?.repo_pr_states ?? {}).some(
    state => state.pr_creation_status === 'completed'
  );

/**
 * Gets the appropriate poll interval based on state.
 */
export const getPollInterval = ({
  autofixState,
  runStarted,
  pollPR = false,
}: {
  autofixState: ExplorerAutofixState | null;
  runStarted: boolean;
  pollPR?: boolean;
}): number | false => {
  const shouldPollPR = pollPR && hasCreatedPullRequest(autofixState);
  const shouldPollProcessing =
    isActivelyProcessing(autofixState, runStarted) || hasQueuedFeedback(autofixState);

  if (shouldPollProcessing) {
    return ACTIVE_POLL_INTERVAL;
  }

  if (shouldPollPR) {
    const updatedAt = getDateFromTimestampAssumeUtc(autofixState?.updated_at);
    const idleMs =
      updatedAt && !isNaN(updatedAt.getTime()) ? Date.now() - updatedAt.getTime() : 0;
    if (idleMs >= PR_POLL_STOP_AFTER_MS) {
      return false;
    }
    return idleMs >= PR_POLL_IDLE_AFTER_MS ? PR_POLL_IDLE_INTERVAL : PR_POLL_INTERVAL;
  }

  return false;
};

export interface AutofixSection {
  artifacts: AutofixArtifact[];
  blocks: Block[];
  status: 'processing' | 'completed' | 'error';
  step: string;
  /**
   * Why billing refused credit, on the section a credit stop ended.
   */
  creditDenialReason?: SeerCreditDenialReason | null;
  /**
   * Why the run stopped, on the section it stopped in.
   */
  failureReason?: ExplorerFailureReason | null;
  index?: number;
}

function sectionStepFor(step: string): string {
  return step === 'pr_iteration' ? 'code_changes' : step;
}

function mergeFilePatches(blocks: Block[]): ExplorerFilePatch[] {
  const mergedByFile = new Map<string, ExplorerFilePatch>();
  for (const block of blocks) {
    for (const patch of block.merged_file_patches ?? []) {
      mergedByFile.set(`${patch.repo_name}:${patch.patch.path}`, patch);
    }
  }
  return Array.from(mergedByFile.values());
}

/**
 * Builds a single section from the blocks that belong to it.
 *
 * The section's artifacts are the inline artifacts carried by its blocks plus,
 * for the code_changes section, the cumulative file-patch diff merged from all
 * of its blocks (code changes and every pr_iteration folded in).
 */
function buildSection(
  step: string,
  currentStep: boolean,
  index: number,
  blocks: Block[],
  runState: ExplorerAutofixState | null
): AutofixSection {
  // Both channels: the classic block field and Code Mode's structuredContent
  // (codemode-structured-content-only).
  const artifacts: AutofixArtifact[] = collectArtifacts(blocks);

  const section: AutofixSection = {index, step, blocks, artifacts, status: 'processing'};

  if (currentStep && runState?.status === 'error') {
    section.status = 'error';
    section.failureReason = runState.failure_reason;
    section.creditDenialReason = runState.credit_denial_reason;
  } else if (
    (!currentStep && runState?.status !== 'processing') ||
    isLastBlockOfSection(blocks[blocks.length - 1]) ||
    artifacts.length > 0
  ) {
    section.status = 'completed';
  }

  if (isCodeChangesSection(section)) {
    const patches = mergeFilePatches(blocks);
    if (patches.length) {
      artifacts.push(patches);
    }
  }

  return section;
}

/**
 * Groups a flat list of autofix blocks into ordered sections.
 *
 * Blocks arrive as a flat stream from the backend. Each block may carry a
 * `metadata.step` field that signals which logical section it belongs to
 * (e.g. "root_cause", "code_changes"). The first block always carries a step,
 * and a step-less block belongs to whichever section is currently open. We
 * first bucket the blocks by section — folding `pr_iteration` work into the
 * single `code_changes` section — then build each section from its blocks,
 * attaching the relevant artifacts (file patches, PR states). At most one
 * section exists per step.
 */
export const SINGLE_RUN_FEATURE_ID = 'autofix_single_run';
const SINGLE_RUN_ROOT_CAUSE_KEY = 'single_run_root_cause';
const SINGLE_RUN_STOP_KEY = 'stop';

export function isSingleRunAutofix(runState: ExplorerAutofixState | null): boolean {
  return runState?.feature_id === SINGLE_RUN_FEATURE_ID;
}

function getSingleRunSections(
  blocks: Block[],
  runState: ExplorerAutofixState
): AutofixSection[] {
  const rootCauses: Array<Artifact<RootCauseArtifact>> = collectArtifacts(blocks).flatMap(
    artifact => {
      if (artifact.key !== 'root_cause' && artifact.key !== SINGLE_RUN_ROOT_CAUSE_KEY) {
        return [];
      }
      const headline = artifact.data?.headline;
      const cause = artifact.data?.cause;
      if (!isString(headline) || !isString(cause)) {
        return [];
      }
      return [
        {
          ...artifact,
          key: 'root_cause',
          data: {one_line_description: headline, cause, five_whys: []},
        },
      ];
    }
  );

  const patches = mergeFilePatches(blocks);
  const stops = patches.length
    ? []
    : collectArtifacts(blocks).filter(isSingleRunStopArtifact);

  const sections: AutofixSection[] = [
    {
      index: 0,
      step: 'root_cause',
      blocks,
      artifacts: [...rootCauses, ...stops],
      status: rootCauses.length
        ? 'completed'
        : runState.status === 'error'
          ? 'error'
          : runState.status === 'processing' || runState.status === 'awaiting_user_input'
            ? 'processing'
            : 'completed',
    },
  ];

  const failed = runState.status === 'error';
  if (patches.length) {
    sections.push({
      index: 0,
      step: 'code_changes',
      blocks,
      artifacts: [patches],
      status: failed
        ? 'error'
        : runState.status === 'processing' &&
            !Object.keys(runState.repo_pr_states ?? {}).length
          ? 'processing'
          : 'completed',
    });
  } else if (failed && rootCauses.length) {
    sections.push({
      index: 0,
      step: 'code_changes',
      blocks: [],
      artifacts: [],
      status: 'error',
    });
  }

  // Why the run stopped, on the sections it stopped in.
  for (const section of sections) {
    if (section.status === 'error') {
      section.failureReason = runState.failure_reason;
      section.creditDenialReason = runState.credit_denial_reason;
    }
  }
  return sections;
}

function getStepSections(
  blocks: Block[],
  runState: ExplorerAutofixState | null
): AutofixSection[] {
  // Bucket blocks by section step, preserving first-seen order. Each bucket
  // also records the index of its first block, used as the reset/restart point.
  const buckets = new Map<string, {blocks: Block[]; index: number}>();

  // The section a step-less block belongs to. The first block always carries a
  // step, so this is set before any block is bucketed.
  let currentStep = '';
  let lastStepIndex = -1;

  for (const [i, block] of blocks.entries()) {
    const step = block.message.metadata?.step;
    if (defined(step)) {
      currentStep = sectionStepFor(step);
    }

    const bucket = buckets.get(currentStep);
    if (bucket) {
      bucket.blocks.push(block);
    } else {
      lastStepIndex = i;
      buckets.set(currentStep, {blocks: [block], index: i});
    }
  }

  return Array.from(buckets.entries()).map(([step, {blocks: sectionBlocks, index}]) =>
    buildSection(step, index === lastStepIndex, index, sectionBlocks, runState)
  );
}

export function getOrderedAutofixSections(runState: ExplorerAutofixState | null) {
  const blocks = runState?.blocks ?? [];
  if (!blocks.length) {
    return [];
  }

  const sections =
    runState && isSingleRunAutofix(runState)
      ? getSingleRunSections(blocks, runState)
      : getStepSections(blocks, runState);

  // If there are any PR states, append a synthetic "pull_request" section.
  const pullRequests = Object.values(runState?.repo_pr_states ?? {});
  if (pullRequests.length) {
    sections.push({
      step: 'pull_request',
      artifacts: [pullRequests],
      blocks: [],
      status: pullRequests.some(
        pullRequest => pullRequest.pr_creation_status === 'creating'
      )
        ? 'processing'
        : 'completed',
    });
  }

  const codingAgents = Object.values(runState?.coding_agents ?? {});
  if (codingAgents.length) {
    sections.push({
      step: 'coding_agents',
      artifacts: [codingAgents],
      blocks: [],
      status: codingAgents.some(
        codingAgent =>
          codingAgent.status === CodingAgentStatus.PENDING ||
          codingAgent.status === CodingAgentStatus.RUNNING
      )
        ? 'processing'
        : 'completed',
    });
  }

  return sections;
}

export function isRootCauseSection(section: AutofixSection): boolean {
  return section.step === 'root_cause';
}

export function isSolutionSection(section: AutofixSection): boolean {
  return section.step === 'solution';
}

export function isCodeChangesSection(section: AutofixSection): boolean {
  return section.step === 'code_changes';
}

export function isPrIterationBlock(block: Block): boolean {
  return block.message.metadata?.step === 'pr_iteration';
}

export function isPullRequestsSection(section: AutofixSection): boolean {
  return section.step === 'pull_request';
}

export function isCodingAgentsSection(section: AutofixSection): boolean {
  return section.step === 'coding_agents';
}

/**
 * The step stopped because the organization ran out of Seer credits. Running it
 * again fails the same way until someone adds credits, and the blocks it wrote
 * before stopping are still worth showing.
 */
export function isOutOfCreditsSection(section: AutofixSection): boolean {
  return section.status === 'error' && section.failureReason === 'out_of_credits';
}

/**
 * The step a section stopped in for credits, or null if it didn't. A
 * code_changes section also holds every PR iteration, so the latest step
 * marker says whether the code changes or an iteration on the PR stopped.
 */
export function getOutOfCreditsStep(section: AutofixSection): AutofixExplorerStep | null {
  if (!isOutOfCreditsSection(section)) {
    return null;
  }
  if (isRootCauseSection(section)) {
    return 'root_cause';
  }
  if (isSolutionSection(section)) {
    return 'solution';
  }
  if (!isCodeChangesSection(section)) {
    return null;
  }
  const marker = section.blocks.findLast(block => defined(block.message.metadata?.step));
  return marker && isPrIterationBlock(marker) ? 'pr_iteration' : 'code_changes';
}

/**
 * Whether a single run that stopped for credits in this section is retried
 * from its card, with a new run. Only a stop in the run's first request is.
 * Seer adds a user block for every message it takes, so a second one means a
 * reply or PR feedback is what stopped. The chat resends that message, where
 * a new run would start over without it.
 */
export function hasSingleRunOutOfCreditsRetry(
  section: AutofixSection,
  runState: ExplorerAutofixState | null
): boolean {
  const messages = runState?.blocks.filter(block => block.message.role === 'user') ?? [];
  return isOutOfCreditsSection(section) && messages.length < 2;
}

export function isPrIterationPaused(runState: ExplorerAutofixState | null): boolean {
  return runState?.pr_iteration_paused === true;
}

/**
 * The latest PR iteration's push or retry, when it's waiting for credits.
 */
export function getPrIterationWaitingAction(
  runState: ExplorerAutofixState | null
): 'push' | 'branch_moved_retry' | null {
  const action = runState?.pr_iteration_out_of_credits?.unfinished_action;
  return action === 'push' || action === 'branch_moved_retry' ? action : null;
}

export function isLastStepPrIteration(runState: ExplorerAutofixState | null): boolean {
  // pr_iteration is always the last work to run, so if the most recent block
  // with a step came from one, the run is in the pr_iteration phase (whether it
  // completed or errored).
  const lastBlock = runState?.blocks.findLast(block =>
    defined(block.message.metadata?.step)
  );
  return defined(lastBlock) && isPrIterationBlock(lastBlock);
}

function parseBlockFeedback(raw: string | undefined): RawFeedback[] {
  if (!raw) {
    return [];
  }
  try {
    const parsed: RawFeedback | RawFeedback[] = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch {
    return [];
  }
}

// True when the last pr_iteration was driven only by failing check suites.
// Bot reviews and human feedback (user-ui, comments) do not count.
function lastPrIterationIsCheckSuite(blocks: Block[], start: number): boolean {
  const items = blocks
    .slice(start)
    .flatMap(block => parseBlockFeedback(block.message.metadata?.feedback));
  return items.length > 0 && items.every(item => item.source?.type === 'check-suite');
}

/**
 * If the run died on a CI-driven PR iteration after a successful earlier
 * step, drop that iteration and present the run as completed so the last
 * good code changes stay on screen.
 *
 * Manual failures (user-ui, GitHub comments/reviews — including bots) and a
 * failed PR push are left as `error`. A run whose only step is the failed
 * iteration is also left alone — there is nothing earlier to fall back to.
 */
export function hideErroredPrIteration(
  runState: ExplorerAutofixState | null
): ExplorerAutofixState | null {
  if (runState?.status !== 'error') {
    return runState;
  }

  const pushFailed = Object.values(runState.repo_pr_states ?? {}).some(
    prState => prState.pr_creation_status === 'error'
  );
  if (pushFailed) {
    return runState;
  }

  const blocks = runState.blocks;
  let start: number | null = null;
  for (let i = blocks.length - 1; i >= 0; i--) {
    if (!defined(blocks[i]!.message.metadata?.step)) {
      continue;
    }
    start = isPrIterationBlock(blocks[i]!) ? i : null;
    break;
  }

  if (start === null || start === 0) {
    return runState;
  }

  if (!lastPrIterationIsCheckSuite(blocks, start)) {
    return runState;
  }

  return {...runState, status: 'completed', blocks: blocks.slice(0, start)};
}

export type AutofixArtifact =
  | Artifact<unknown>
  | ExplorerFilePatch[]
  | RepoPRState[]
  | ExplorerCodingAgentState[];

export function getAutofixArtifactFromSection(
  section: AutofixSection
): AutofixArtifact | null {
  if (section.status === 'completed') {
    // these artifacts are only usable once the section has completed running
    if (isRootCauseSection(section)) {
      return section.artifacts.findLast(isRootCauseArtifact) ?? null;
    }
    if (isSolutionSection(section)) {
      return section.artifacts.findLast(isSolutionArtifact) ?? null;
    }
    if (isCodeChangesSection(section)) {
      return section.artifacts.findLast(isCodeChangesArtifact) ?? null;
    }
  }
  if (isPullRequestsSection(section)) {
    return section.artifacts.findLast(isPullRequestsArtifact) ?? null;
  }
  if (isCodingAgentsSection(section)) {
    return section.artifacts.findLast(isCodingAgentsArtifact) ?? null;
  }
  return null;
}

function isLastBlockOfSection(block?: Block): boolean {
  return (
    block?.message?.role === 'assistant' &&
    block?.message?.content !== 'Thinking...' &&
    !block?.message?.tool_calls?.length
  );
}

interface UseExplorerAutofixOptions {
  /**
   * The `source` reported on coding agent handoff analytics.
   * Defaults to 'explorer'.
   */
  codingAgentAnalyticsSource?: 'explorer' | 'overview';
  /**
   * Whether to fetch and poll run state. Action callbacks (startStep, createPR,
   * triggerCodingAgentHandoff) stay live even when false — used by the overview.
   */
  enabled?: boolean;
  /**
   * Called with coding agent launch failure messages. Defaults to
   * accumulating them in `codingAgentErrors` for inline display.
   */
  onCodingAgentError?: (messages: string[]) => void;
  /**
   * Force fast polling while the drawer is mounted. Other observers can keep
   * their processing-aware intervals.
   */
  pollPR?: boolean;
}

/**
 * Hook for managing Explorer-based autofix state and actions.
 *
 * This hook provides:
 * - Polling for autofix state when processing
 * - Starting autofix steps (root_cause, solution, code_changes, etc.)
 * - Creating pull requests from code changes
 */
export function useExplorerAutofix(
  group: Pick<Group, 'id' | 'shortId'>,
  options: UseExplorerAutofixOptions = {}
) {
  const groupId = group.id;
  const {openModal} = useModal();

  const {
    enabled = true,
    pollPR = false,
    codingAgentAnalyticsSource = 'explorer',
    onCodingAgentError,
  } = options;
  const api = useApi();
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const user = useUser();
  const orgSlug = organization.slug;
  const serviceWorker = useServiceWorker();

  const [waitingForResponse, setWaitingForResponse] = useState(false);

  /**
   * Triggering coding agents take a while and explorer state doesn't update until the end.
   * This means while the request on ongoing, we need to disable the UI to prevent users
   * from clicking other steps.
   */
  const [waitingForCodingAgent, setWaitingForCodingAgent] = useState(false);

  const [codingAgentErrors, setCodingAgentErrors] = useState<CodingAgentError[]>([]);
  const nextCodingAgentErrorId = useRef(0);
  const appendCodingAgentErrors = useCallback((messages: string[]) => {
    setCodingAgentErrors(prev => [
      ...prev,
      ...messages.map(message => ({id: nextCodingAgentErrorId.current++, message})),
    ]);
  }, []);
  const reportCodingAgentErrors = onCodingAgentError ?? appendCodingAgentErrors;

  const {
    data: apiData,
    isFetching,
    isPending,
  } = useQuery({
    ...explorerAutofixApiOptions(orgSlug, groupId),
    retry: false,
    enabled,
    refetchOnWindowFocus: pollPR,
    refetchInterval: query => {
      if (!enabled) {
        return false;
      }

      const autofixState = query.state.data?.json?.autofix || null;
      return getPollInterval({autofixState, runStarted: waitingForResponse, pollPR});
    },
  });

  const runState = useMemo(
    () => hideErroredPrIteration(apiData?.autofix ?? null),
    [apiData?.autofix]
  );
  const isReadOnly = isLegacyAutofixRun(runState);
  const refuseLegacyContinuation = useCallback(
    (runId: SeerExplorerRunId) => {
      if (!isReadOnly || !matchesAutofixRunId(runState, runId)) {
        return false;
      }
      toast.error(t('Start a new Autofix run to continue.'));
      return true;
    },
    [isReadOnly, runState]
  );

  const startStep = useCallback(
    async (
      step: AutofixExplorerStep,
      startStepOptions?: {
        /**
         * The index of the block to start the step. If specified, existing blocks from this index onwards is reset.
         */
        insertIndex?: number;
        /**
         * The run id where we want to start the step. If not specified, a new run is created
         */
        runId?: SeerExplorerRunId;
        /**
         * Additional context from the user. If specified, it is added to the builtin prompt
         */
        userContext?: string;
      }
    ) => {
      if (
        defined(startStepOptions?.runId) &&
        refuseLegacyContinuation(startStepOptions.runId)
      ) {
        return;
      }
      setWaitingForResponse(true);

      try {
        const data: Record<string, any> = {step, referrer: 'api.web'};

        if (defined(startStepOptions?.insertIndex)) {
          data.insert_index = startStepOptions.insertIndex;
        }

        if (defined(startStepOptions?.runId)) {
          Object.assign(data, continueRunData(startStepOptions.runId));
        }

        if (startStepOptions?.userContext) {
          data.user_context = startStepOptions.userContext;
        }

        const response = await api.requestPromise(
          getApiUrl('/organizations/$organizationIdOrSlug/issues/$issueId/autofix/', {
            path: {organizationIdOrSlug: orgSlug, issueId: groupId},
          }),
          {method: 'POST', query: {mode: 'explorer'}, data}
        );

        // Invalidate to fetch fresh data
        const invalidation = queryClient.invalidateQueries({
          queryKey: explorerAutofixApiOptions(orgSlug, groupId).queryKey,
        });
        queryClient.invalidateQueries(
          groupQueryFilter({organizationSlug: orgSlug, groupId})
        );

        if (step === 'pr_iteration') {
          await invalidation;
        }

        // The sandbox can start Seer runs to showcase AI, but announcing them
        // to a demo visitor's OS is not part of that pitch.
        if (!isDemoModeActive() && serviceWorker.isServiceWorkerSupported) {
          serviceWorker.controller
            .postMessage({
              type: 'event',
              name: 'autofix.startStep',
              data: {
                issueId: groupId,
                notification: {
                  navigateTo: {
                    pathname: makeSeerPathname(organization, groupId),
                    query: makeSeerQuery(organization),
                  },
                  project: {
                    avatar: 'https://sentry.io/favicon.ico', // TODO(ryan953): Use the project avatar url or base64 encoded bytes
                  },
                  title: {
                    success: `${group.shortId} - ${step.replace('_', ' ')} completed`,
                    error: `${group.shortId} - ${step.replace('_', ' ')} had a problem`,
                  },
                  body: {
                    success: `Click to see the ${step.replace('_', ' ')} results.`,
                    error: 'The autofix run ended with an error.',
                  },
                },
                organizationIdOrSlug: orgSlug,
                step,
                stepOptions: startStepOptions ?? {},
              },
            })
            .catch(error => {
              toast.error(error instanceof Error ? error.message : String(error));
            });
        }

        return {
          runId: getAutofixRunId(response)!,
          isSingleRun: response?.feature_id === SINGLE_RUN_FEATURE_ID,
        };
      } catch (e) {
        setWaitingForResponse(false);
        const queryKey = explorerAutofixApiOptions(orgSlug, groupId).queryKey;

        // The step lost a race against one that is already running. Nothing is
        // wrong from the user's side, so say nothing: refetch and let the live
        // run take the view over. Returning its id keeps the callers that await
        // startStep on their success path, which is what stops them from
        // undoing the UI they just put into a loading state.
        if (isRunInFlightError(e)) {
          await queryClient.invalidateQueries({queryKey});
          queryClient.invalidateQueries(
            groupQueryFilter({organizationSlug: orgSlug, groupId})
          );
          return {runId: getAutofixRunId(e.responseJSON)!, isSingleRun: false};
        }

        // Recheck every credit check, so the credit gates bring up the
        // out-of-credits CTA and hold their buttons back, and say why the step
        // didn't start. A refused kickoff paints no failed run: the start card
        // offers the CTA instead.
        if (isOutOfCreditsError(e)) {
          queryClient.invalidateQueries(seerCreditChecksFilter(organization));
          // A refused PR iteration waits on the queue, so show it.
          if (step === 'pr_iteration') {
            queryClient.invalidateQueries({queryKey});
          }
          toast.error(getRefusedStepMessage(step, e.responseJSON.denialReason ?? null));
          throw e;
        }

        // The kickoff was refused because Seer setup is incomplete. There is no
        // failed run to paint, and unlike the in-flight race there is nothing to
        // recover by refetching — surface the backend's setup copy (it names the
        // check that failed) and rethrow so callers keep their error paths. The
        // sidebar renders the setup UI in AutofixContent; this covers the
        // surfaces that don't (drawer, previews, command palette).
        if (isAutofixSetupRequiredError(e)) {
          toast.error(
            getApiErrorMessage(
              e,
              'Seer Autofix requires additional setup before starting a run'
            )
          );
          throw e;
        }

        const errorMessage = getApiErrorMessage(e);
        // Replacing the cached run would wipe out the blocks of a run that already exists.
        if (defined(queryClient.getQueryData(queryKey)?.json?.autofix)) {
          toast.error(errorMessage);
        } else {
          queryClient.setQueryData(queryKey, prev => ({
            headers: prev?.headers ?? {},
            json: makeErrorExplorerAutofixData(errorMessage),
          }));
        }
        throw e;
      }
    },
    [
      api,
      group.shortId,
      groupId,
      orgSlug,
      organization,
      queryClient,
      refuseLegacyContinuation,
      serviceWorker,
    ]
  );

  /**
   * Create a pull request from the code changes.
   *
   * @param runId - The run ID to create PR for
   * @param repoName - Optional specific repo to create PR for
   */
  const createPR = useCallback(
    async (runId: SeerExplorerRunId, repoName?: string) => {
      if (refuseLegacyContinuation(runId)) {
        return;
      }
      try {
        const data: Record<string, any> = {
          step: 'open_pr',
          referrer: 'api.web',
          ...continueRunData(runId),
        };
        if (repoName) {
          data.repo_name = repoName;
        }
        await api.requestPromise(
          getApiUrl('/organizations/$organizationIdOrSlug/issues/$issueId/autofix/', {
            path: {organizationIdOrSlug: orgSlug, issueId: groupId},
          }),
          {method: 'POST', query: {mode: 'explorer'}, data}
        );

        // Invalidate to trigger polling for status updates
        queryClient.invalidateQueries({
          queryKey: explorerAutofixApiOptions(orgSlug, groupId).queryKey,
        });
      } catch (e) {
        if (!isOutOfCreditsError(e)) {
          toast.error(getApiErrorMessage(e, 'Failed to create PR'));
          throw e;
        }

        // Recheck every credit check, so the credit gates bring up the
        // out-of-credits CTA and hold their buttons back.
        queryClient.invalidateQueries(seerCreditChecksFilter(organization));
        // A retry for a repo whose PR exists pushes to it rather than opening one.
        const repoState = repoName
          ? queryClient.getQueryData(explorerAutofixApiOptions(orgSlug, groupId).queryKey)
              ?.json?.autofix?.repo_pr_states?.[repoName]
          : undefined;
        toast.error(
          getRefusedPRMessage(
            repoName ? (repoState ?? {repo_name: repoName, pr_number: null}) : undefined,
            e.responseJSON.denialReason ?? null
          )
        );
        throw e;
      }
    },
    [api, orgSlug, groupId, organization, queryClient, refuseLegacyContinuation]
  );

  /**
   * Reset the autofix state to start fresh.
   */
  const reset = useCallback(() => {
    setWaitingForResponse(false);
    setWaitingForCodingAgent(false);
    queryClient.setQueryData(
      explorerAutofixApiOptions(orgSlug, groupId).queryKey,
      prev => ({headers: prev?.headers ?? {}, json: makeInitialExplorerAutofixData()})
    );
  }, [queryClient, orgSlug, groupId]);

  /**
   * Trigger coding agent handoff for an existing run.
   */
  const triggerCodingAgentHandoff = useCallback(
    async (runId: SeerExplorerRunId, integration: CodingAgentIntegration) => {
      if (refuseLegacyContinuation(runId)) {
        return;
      }
      setWaitingForCodingAgent(true);

      trackAnalytics('coding_integration.send_to_agent_clicked', {
        organization,
        group_id: groupId,
        provider: integration.provider,
        source: codingAgentAnalyticsSource,
        user_id: user.id,
      });

      toast.loading('Launching coding agent...');

      const data: Record<string, string | number> = {
        step: 'coding_agent_handoff',
        referrer: 'api.web',
        ...continueRunData(runId),
      };

      if (integration.id === null) {
        data.provider = integration.provider;
      } else {
        data.integration_id = parseInt(integration.id, 10);
      }

      try {
        const response: {
          failures: Array<{
            error_message: string;
            repo_name: string;
            failure_type?: string;
            github_installation_url?: string;
          }>;
          successes: unknown[];
        } = await api.requestPromise(
          getApiUrl('/organizations/$organizationIdOrSlug/issues/$issueId/autofix/', {
            path: {organizationIdOrSlug: orgSlug, issueId: groupId},
          }),
          {method: 'POST', query: {mode: 'explorer'}, data}
        );

        // Check for failures in the response
        if (response.failures && response.failures.length > 0) {
          const permissionFailures = response.failures.filter(
            f => f.failure_type === 'github_app_permissions'
          );
          const copilotLicenseFailures = response.failures.filter(
            f => f.failure_type === 'github_copilot_not_licensed'
          );
          const cursorGithubAccessFailures = response.failures.filter(
            f => f.failure_type === 'cursor_github_access'
          );
          const otherFailures = response.failures.filter(
            f =>
              f.failure_type !== 'github_app_permissions' &&
              f.failure_type !== 'github_copilot_not_licensed' &&
              f.failure_type !== 'cursor_github_access'
          );

          if (permissionFailures.length > 0) {
            const installationUrl = permissionFailures[0]?.github_installation_url;
            openModal(deps => (
              <CodingAgentHandoffPermissionsModal
                {...deps}
                installationUrl={installationUrl}
              />
            ));
          }

          if (copilotLicenseFailures.length > 0) {
            openModal(deps => <AutofixGithubCopilotPurchaseModal {...deps} />);
          }

          if (cursorGithubAccessFailures.length > 0) {
            openModal(deps => <AutofixCursorGithubAccessModal {...deps} />);
          }

          if (otherFailures.length > 0) {
            reportCodingAgentErrors(
              otherFailures.map(f => f.error_message ?? 'Failed to launch coding agent')
            );
          }
        }

        // Invalidate to fetch fresh data
        queryClient.invalidateQueries({
          queryKey: explorerAutofixApiOptions(orgSlug, groupId).queryKey,
        });
      } catch (e) {
        if (needsGitHubAuth(e)) {
          const currentUrl = window.location.href;
          window.location.href = `/remote/github-copilot/oauth/?next=${encodeURIComponent(currentUrl)}`;
          return;
        }
        reportCodingAgentErrors([getApiErrorMessage(e, 'Failed to launch coding agent')]);
        throw e;
        // oxlint-disable-next-line react/todo
      } finally {
        toast.dismiss();
        setWaitingForCodingAgent(false);
      }
    },
    [
      api,
      orgSlug,
      groupId,
      queryClient,
      organization,
      user.id,
      codingAgentAnalyticsSource,
      reportCodingAgentErrors,
      openModal,
      refuseLegacyContinuation,
    ]
  );

  if (waitingForResponse && runState) {
    const hasLoadingBlock = runState.blocks.some(block => block.loading);
    if (!hasLoadingBlock && runState.status !== 'processing') {
      setWaitingForResponse(false);
    }
  }

  return {
    /**
     * Current autofix run state, or null if no run exists.
     */
    runState,
    /**
     * Formatted markdown for LLM prompts
     */
    autofixFormatted: apiData?.formatted?.content ?? null,
    /**
     * Whether we're fetching without an existing run to display.
     * This includes background refetches of a cached null response so callers do not
     * treat that stale response as confirmation that no run exists.
     */
    isLoading: isPending || (isFetching && !runState),
    /**
     * Whether a step was started but the backend has not returned its first run state yet.
     */
    isWaitingForRun: waitingForResponse && !runState,
    /**
     * Whether we're actively processing (used for UI indicators).
     */
    isPolling:
      isActivelyProcessing(runState, waitingForResponse) ||
      hasQueuedFeedback(runState) ||
      waitingForCodingAgent,
    /**
     * Whether a user-initiated action is actively processing.
     */
    isProcessing:
      isActivelyProcessing(runState, waitingForResponse) || waitingForCodingAgent,
    /**
     * Start or continue an autofix step.
     */
    startStep,
    /**
     * Create a pull request from code changes.
     */
    createPR,
    /**
     * Reset the autofix state.
     */
    reset,
    /**
     * Trigger coding agent handoff for an existing run.
     */
    triggerCodingAgentHandoff,
    /**
     * Errors from coding agent launch attempts, accumulated across launches and
     * persisted for the lifetime of the hook mount. Displayed inline in the panel.
     */
    codingAgentErrors,
    /**
     * Dismiss a single coding agent error by its id.
     */
    dismissCodingAgentError: (id: number) =>
      setCodingAgentErrors(prev => prev.filter(e => e.id !== id)),
    warnings: runState?.warnings ?? [],
  };
}

export function collectPatches(
  patches: ExplorerFilePatch[]
): Map<string, ExplorerFilePatch[]> {
  const patchesByRepo = new Map<string, ExplorerFilePatch[]>();

  for (const patch of patches) {
    const existing = patchesByRepo.get(patch.repo_name) || [];
    existing.push(patch);
    patchesByRepo.set(patch.repo_name, existing);
  }

  for (const [repoName, repoPatches] of patchesByRepo) {
    const cleanedPatches = cleanPatches(repoPatches);
    if (cleanedPatches.length) {
      patchesByRepo.set(repoName, cleanedPatches);
    } else {
      patchesByRepo.delete(repoName);
    }
  }

  return patchesByRepo;
}

function cleanPatches(patches: ExplorerFilePatch[]): ExplorerFilePatch[] {
  const cleanedPatches: ExplorerFilePatch[] = [];

  const patchedFiles = new Set<string>();

  patches.toReversed().forEach(patch => {
    if (patchedFiles.has(patch.patch.path)) {
      return;
    }
    patchedFiles.add(patch.patch.path);
    cleanedPatches.push(patch);
  });

  return cleanedPatches.reverse().filter(patch => {
    return patch.patch.added > 0 || patch.patch.removed > 0;
  });
}
