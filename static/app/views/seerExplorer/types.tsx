import {z} from 'zod';

import {isFilePatch, type FilePatch} from 'sentry/components/events/autofix/types';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';
import type {EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

import type {SeerModelSelection} from './chatModels';
import type {ToolParams} from './toolParams';

/**
 * Where the Seer Explorer sidebar docks. `auto` picks right/bottom based on
 * screen size; `right`/`bottom` force a position. Persisted in localStorage.
 */
export type SeerExplorerSidebarPosition = 'auto' | 'right' | 'bottom';

/** The UI entry point that started a chat, recorded on the new run. */
export type SeerExplorerChatReferrer =
  | 'command_palette.tab'
  | 'command_palette.no_results'
  // A message Autofix posts into the chat, e.g. a next step handed to the agent.
  | 'autofix'
  // An "Ask Seer" question; the chat starts with the user's reply to it.
  | 'ask_seer.autofix_step'
  | 'ask_seer.dashboard_widget'
  | 'ask_seer.investigation';

/**
 * z.enum but forward-compatible: accepts any string at runtime while preserving
 * autocomplete for the known values via the `(string & {})` trick.
 */
function zLooseEnum<T extends string>(values: readonly [T, ...T[]]) {
  return z.enum(values).or(z.custom<string & {}>(val => typeof val === 'string'));
}

// Schemas used by runtime type guards

const explorerFilePatchSchema = z.object({
  code_url: z.string().nullish(),
  diff: z.string(),
  patch: z.custom<FilePatch>(isFilePatch),
  repo_name: z.string(),
});

const repoPRStateSchema = z.object({
  branch_name: z.string().nullable(),
  commit_sha: z.string().nullable(),
  credit_denial_reason: zLooseEnum([
    'not_enough_credits',
    'daily_cap_exceeded',
  ]).nullish(),
  pr_creation_error: z.string().nullable(),
  pr_creation_error_code: z.string().nullish(),
  pr_creation_status: zLooseEnum(['creating', 'completed', 'error']).nullable(),
  pr_id: z.union([z.string(), z.number()]).nullable(),
  pr_number: z.number().nullable(),
  pr_url: z.string().nullable(),
  repo_name: z.string(),
  title: z.string().nullable(),
});

const artifactSchema = z.object({
  data: z.record(z.string(), z.unknown()).nullable(),
  key: z.string(),
  reason: z.string(),
});

const codingAgentResultSchema = z.object({
  description: z.string(),
  repo_full_name: z.string(),
  repo_provider: z.string(),
  pr_number: z.number().nullable(),
  pr_url: z.string().nullable(),
});

const explorerCodingAgentStateSchema = z.object({
  id: z.string(),
  name: z.string(),
  provider: z.string(),
  started_at: z.string(),
  status: zLooseEnum(['pending', 'running', 'completed', 'failed']),
  agent_url: z.string().nullable().optional(),
  results: z.array(codingAgentResultSchema).optional(),
});

// Types

export type ExplorerFilePatch = z.infer<typeof explorerFilePatchSchema>;
export type RepoPRState = z.infer<typeof repoPRStateSchema>;
export type ExplorerCodingAgentState = z.infer<typeof explorerCodingAgentStateSchema>;

export interface TodoItem {
  content: string;
  status: 'pending' | 'in_progress' | 'completed';
}

export interface ToolLink {
  kind: string;
  params: ToolParams;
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
  params?: ToolParams;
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

// Runtime type guards

export function isExplorerFilePatch(value: unknown): value is ExplorerFilePatch {
  return explorerFilePatchSchema.safeParse(value).success;
}

export function isRepoPRState(value: unknown): value is RepoPRState {
  return repoPRStateSchema.safeParse(value).success;
}

export function isArtifact(value: unknown): value is Artifact {
  return artifactSchema.safeParse(value).success;
}

export function isExplorerCodingAgentState(
  value: unknown
): value is ExplorerCodingAgentState {
  return explorerCodingAgentStateSchema.safeParse(value).success;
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
    /** The model and effort the chat runs on, set by the latest message that carried one. */
    model_selection?: SeerModelSelection | null;
    owner_user_id?: number | null;
    pending_user_input?: PendingUserInput | null;
    repo_pr_states?: Record<string, RepoPRState>;
  } | null;
  billing_feature?: number | null;
  feature_id?: string | null;
  /** Whether the run is a chat, the only kind of run the user picks the model for. */
  is_chat?: boolean;
  /**
   * Whether session.model_selection shows the model that replaced the chat's retired one.
   * Seer runs the chat on the retired model until a message carries the new selection.
   */
  model_selection_replaced?: boolean;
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
