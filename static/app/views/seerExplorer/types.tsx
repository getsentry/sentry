import {isFilePatch, type FilePatch} from 'sentry/components/events/autofix/types';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';

/**
 * Where the Seer Explorer sidebar docks. `auto` picks right/bottom based on
 * screen size; `right`/`bottom` force a position. Persisted in localStorage.
 */
export type SeerExplorerSidebarPosition = 'auto' | 'right' | 'bottom';

/**
 * A known value with autocomplete that still accepts any string from a newer
 * Seer, via the `(string & {})` trick.
 */
type LooseEnum<T extends string> = T | (string & {});

// Types

export interface ExplorerFilePatch {
  diff: string;
  patch: FilePatch;
  repo_name: string;
  code_url?: string | null;
}

export interface RepoPRState {
  branch_name: string | null;
  commit_sha: string | null;
  pr_creation_error: string | null;
  pr_creation_status: LooseEnum<'creating' | 'completed' | 'error'> | null;
  pr_id: string | number | null;
  pr_number: number | null;
  pr_url: string | null;
  repo_name: string;
  title: string | null;
  credit_denial_reason?: LooseEnum<'not_enough_credits' | 'daily_cap_exceeded'> | null;
  pr_creation_error_code?: string | null;
}

interface CodingAgentResult {
  description: string;
  pr_number: number | null;
  pr_url: string | null;
  repo_full_name: string;
  repo_provider: string;
}

export interface ExplorerCodingAgentState {
  id: string;
  name: string;
  provider: string;
  started_at: string;
  status: LooseEnum<'pending' | 'running' | 'completed' | 'failed'>;
  agent_url?: string | null;
  results?: CodingAgentResult[];
}

export interface TodoItem {
  content: string;
  status: 'pending' | 'in_progress' | 'completed';
}

export interface ToolLink {
  kind: string;
  params: Record<string, any>;
}

export type AgentWriteApproval = EmbedOutput<'agentWriteApproval'>;

/**
 * One Sentry API or lib call a Code Mode execute made.
 *
 * `sentry_api_execute` is a single tool name covering every action Code Mode can take, so keying
 * rendering on the tool name (as classic tools do) says nothing useful. Seer instead reports the
 * calls themselves and the client decides how to present them.
 *
 * `path` is the *templated* route (`/api/0/.../{issue_id}/`) — the key a handler matches on, and
 * what makes a link buildable from `path_params`. `parent` nests a lib method's HTTP calls under
 * it; `id` is unique within one execute, so correlation never depends on array position.
 *
 * `body` is a bounded preview, not the payload — records live in the run state row, which is
 * re-serialized on every write and re-downloaded by the poll, so seer caps it and flags when it
 * cut it. No response body is carried: it is arbitrary customer data, it can hold a secret a write
 * hands back, and a row reports the request rather than what came back.
 */
export interface CallRecord {
  id: number;
  /**
   * `api` and `lib` are observed calls; `note` is a line the agent wrote itself. Read additively:
   * an unknown kind from a newer seer must be ignored, not break the render.
   */
  kind: 'api' | 'lib' | 'note';
  /** Bounded slice of the request body, if the call had one. */
  body?: string;
  /** Whether `body` was cut short. */
  body_truncated?: boolean;
  /**
   * Why the call failed: a transport-level failure with no HTTP response (`ConnectError`), or a
   * reason a caller rejected a response it did get.
   */
  error?: string;
  /**
   * What the agent said it was trying to accomplish. Carried beside `title`, never instead of it.
   * Named for its author: `title` is generated, this is not.
   */
  llm_description?: string;
  method?: string;
  /** Lib records only. */
  name?: string;
  /**
   * Lib records only: arguments the call was made with, plus values filled in after it returned
   * (e.g. a translated search query). Scalars name the subject at call time; richer values arrive
   * later when the call itself produced them. Untyped wire JSON — narrow at the use site.
   */
  params?: Record<string, unknown>;
  parent?: number | null;
  path?: string;
  path_params?: Record<string, string>;
  /** Which external provider served this call, if any. */
  provider?: string;
  /**
   * `path` with its params interpolated and the query string appended — the literal path that was
   * requested. Seer carries the query only here, so this is the whole URL.
   */
  resolved_path?: string;
  /** HTTP status. Absent when the request never completed. */
  status?: number;
  /** Human name for the operation, from the OpenAPI spec. Absent when it has none. */
  title?: string;
}

/**
 * One in-flight update for a tool call, shaped as an MCP progress notification.
 *
 * `token` is the `tool_call_id`, which is the point: `live_calls` lives on the block and cannot be
 * attributed when several calls are outstanding. Carries a string; full records arrive on the result.
 */
interface ProgressEvent {
  progress: number;
  token: string;
  message?: string;
  total?: number;
}

export interface ToolResult {
  content: string;
  tool_call_function: string;
  tool_call_id: string;
  // MCP-style structured payload carried from seer (codemode-structured-content-only). Code Mode
  // returns every surface it produces here rather than on a bespoke block field, so a renderer
  // resolves a surface from this *and* the legacy field. Keys are optional and additive — absent on
  // old seer responses, in which case only the legacy field is read.
  structuredContent?: {
    agentWriteApproval?: AgentWriteApproval;
    artifacts?: Artifact[];
    calls?: CallRecord[];
    links?: ToolLink[];
    todos?: TodoItem[];
  } | null;
}

export interface ToolCall {
  args: string;
  function: string;
  id?: string | null;
}

interface Message {
  content: string | null;
  role: 'user' | 'assistant' | 'tool_use';
  metadata?: Record<string, string> | null;
  thinking_content?: string | null;
  tool_calls?: ToolCall[] | null;
}

export interface Block {
  id: string;
  message: Message;
  timestamp: string;
  artifacts?: Artifact[];
  file_patches?: ExplorerFilePatch[] | null;
  /**
   * Calls the in-flight Code Mode execute has made so far, written as they happen so a long run
   * shows progress instead of nothing. Superseded by the tool result's `structuredContent.calls`
   * once the execute finishes.
   */
  live_calls?: CallRecord[] | null;
  loading?: boolean;
  merged_file_patches?: ExplorerFilePatch[] | null;
  progress?: ProgressEvent[] | null;
  todos?: TodoItem[] | null;
  tool_links?: Array<ToolLink | null> | null;
  tool_results?: Array<ToolResult | null> | null;
}

export interface ExplorerSession {
  dateCreated: string;
  id: string;
  lastTriggeredAt: string;
  title: string | null;
}

export interface Artifact<T = Record<string, unknown>> {
  data: T | null;
  key: string;
  reason: string;
}

// Runtime type guards. Hand-written so this module, which the whole Seer
// surface imports for its types, does not pull a schema library into the shell.

function isRecord(value: unknown): value is Record<string, unknown> {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isNullable<T>(value: unknown, guard: (v: unknown) => v is T): value is T | null {
  return value === null || guard(value);
}

function isNullish<T>(
  value: unknown,
  guard: (v: unknown) => v is T
): value is T | null | undefined {
  return value === undefined || value === null || guard(value);
}

export function isExplorerFilePatch(value: unknown): value is ExplorerFilePatch {
  return (
    isRecord(value) &&
    isNullish(value.code_url, isString) &&
    isString(value.diff) &&
    isFilePatch(value.patch) &&
    isString(value.repo_name)
  );
}

export function isRepoPRState(value: unknown): value is RepoPRState {
  return (
    isRecord(value) &&
    isNullable(value.branch_name, isString) &&
    isNullable(value.commit_sha, isString) &&
    isNullish(value.credit_denial_reason, isString) &&
    isNullable(value.pr_creation_error, isString) &&
    isNullish(value.pr_creation_error_code, isString) &&
    isNullable(value.pr_creation_status, isString) &&
    (value.pr_id === null || isString(value.pr_id) || isNumber(value.pr_id)) &&
    isNullable(value.pr_number, isNumber) &&
    isNullable(value.pr_url, isString) &&
    isString(value.repo_name) &&
    isNullable(value.title, isString)
  );
}

export function isArtifact(value: unknown): value is Artifact {
  return (
    isRecord(value) &&
    isNullable(value.data, isRecord) &&
    isString(value.key) &&
    isString(value.reason)
  );
}

function isCodingAgentResult(value: unknown): value is CodingAgentResult {
  return (
    isRecord(value) &&
    isString(value.description) &&
    isString(value.repo_full_name) &&
    isString(value.repo_provider) &&
    isNullable(value.pr_number, isNumber) &&
    isNullable(value.pr_url, isString)
  );
}

export function isExplorerCodingAgentState(
  value: unknown
): value is ExplorerCodingAgentState {
  return (
    isRecord(value) &&
    isString(value.id) &&
    isString(value.name) &&
    isString(value.provider) &&
    isString(value.started_at) &&
    isString(value.status) &&
    isNullish(value.agent_url, isString) &&
    (value.results === undefined ||
      (Array.isArray(value.results) && value.results.every(isCodingAgentResult)))
  );
}

export type PendingUserInput = {
  data: Record<string, any>;
  id: string;
  input_type:
    | 'file_change_approval'
    | 'agent_write_approval'
    | 'ask_user_question'
    | 'reauth_monitoring_provider'
    | 'connect_scm';
};

export interface ConnectScmData {
  failure_reason: string;
  /**
   * The repo a call couldn't open. Null when a list of repos came back empty because no source
   * control is connected.
   */
  repo_name: string | null;
}

export interface ReauthMonitoringProviderData {
  auth_method: 'oauth' | 'pat';
  identity_id: number;
  provider_key: string;
}

export type SeerExplorerRunId = number | string;

/**
 * Why a run ended with `status: 'error'`, when Seer knows. `out_of_credits`
 * runs keep the blocks they produced before stopping.
 */
export type ExplorerFailureReason = 'timeout' | 'stalled' | 'out_of_credits';

/**
 * Seer's id prefix for the assistant block it appends when a run fails, whose
 * content is its plain-text error message.
 */
const SEER_ERROR_BLOCK_ID_PREFIX = 'error-';

export function isSeerErrorBlock(block: Block): boolean {
  return (
    block.message.role === 'assistant' && block.id.startsWith(SEER_ERROR_BLOCK_ID_PREFIX)
  );
}

/**
 * A PR create or push that failed because the organization ran out of Seer
 * credits.
 */
export function isOutOfCreditsPRState(state: RepoPRState): boolean {
  return (
    state.pr_creation_status === 'error' &&
    state.pr_creation_error_code === 'out_of_credits'
  );
}

export type SeerExplorerResponse = {
  session: {
    status: 'processing' | 'completed' | 'error' | 'awaiting_user_input';
    updated_at: string;
    blocks?: Block[];
    credit_denial_reason?: SeerCreditDenialReason | null;
    failure_reason?: ExplorerFailureReason | null;
    input_revision?: number | null;
    owner_user_id?: number | null;
    pending_user_input?: PendingUserInput | null;
    repo_pr_states?: Record<string, RepoPRState>;
  } | null;
  billing_feature?: number | null;
  feature_id?: string | null;
  owner_only?: boolean;
  sentry_run_id?: string | null;
};

export type ChatSuggestion = {
  text: string;
  action_type?: string | null;
  kind?: 'question' | 'action';
};

export type RespondToUserInputOptions = {
  /** Called when the response fails to send, so callers can undo optimistic local state. */
  onError?: () => void;
};
