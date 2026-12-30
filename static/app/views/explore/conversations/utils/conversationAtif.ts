import {isRecord} from 'sentry/utils/object/isRecord';
import {EMPTY_TEXT_CONTENT} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {
  buildAiSpanTree,
  type AiSpanTreeNode,
} from 'sentry/views/insights/pages/agents/utils/aiSpanTree';
import {
  hasError,
  getNumberAttr,
  getStringAttr,
  resolveAgentName,
} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {getTokenBreakdown} from 'sentry/views/insights/pages/agents/utils/tokenBreakdown';
import {getRawToolOutput} from 'sentry/views/insights/pages/agents/utils/toolOutput';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {SpanFields} from 'sentry/views/insights/types';

import {
  buildConversationTurns,
  enrichAgentMessages,
  getConversationSystemPrompt,
  getNodeStartTimestamp,
  getNodeTimestamp,
  parseAssistantContent,
  partitionSpansByType,
  turnsToMessages,
} from './conversationMessages';

const FILTERED = '[Filtered]';
const EXTENSION_NAMESPACE = 'io.sentry';
const UNKNOWN_NAME = 'unknown';

type Extensions = Record<string, Record<string, unknown>>;
type ModifiedFields = Record<
  string,
  {redactions: Array<{strategy: 'masked' | 'omitted'}>}
>;

interface AtifContentPart {
  type: 'text' | 'reasoning' | 'data' | 'action';
  action_id?: string;
  data?: Record<string, unknown>;
  modified_fields?: ModifiedFields;
  reasoning?: {text: string};
  text?: string;
}

interface AtifStepMetrics {
  duration_ms: number;
  cache_read_tokens?: number;
  cache_write_tokens?: number;
  cost_source?: 'estimated';
  cost_usd?: number;
  input_tokens?: number;
  output_tokens?: number;
  reasoning_tokens?: number;
}

interface AtifFinalMetrics {
  total_llm_calls: number;
  total_steps: number;
  cost_source?: 'estimated';
  total_cache_read_tokens?: number;
  total_cache_write_tokens?: number;
  total_cost_usd?: number;
  total_duration_ms?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_reasoning_tokens?: number;
}

interface AtifAction {
  action_id: string;
  end_time: string;
  extensions: Extensions;
  name: string;
  start_time: string;
  type: 'tool';
  arguments?: Record<string, unknown>;
  canonical?: {subagent: {agent_name: string; trajectory_id: string}; type: 'subagent'};
  errored?: true;
  modified_fields?: ModifiedFields;
  output?: AtifContentPart[];
  parent_action_id?: string;
}

interface AtifStep {
  end_time: string;
  source: 'user' | 'agent';
  start_time: string;
  step_id: number;
  actions?: AtifAction[];
  content?: AtifContentPart[];
  extensions?: Extensions;
  metrics?: AtifStepMetrics;
  model?: {name: string};
  stop_reason?: 'errored';
}

interface AtifTrajectory {
  agent: {
    name: string;
    model?: {name: string};
    modified_fields?: ModifiedFields;
    system_instructions?: string;
  };
  ancestor_trajectory_ids: string[];
  child_trajectory_ids: string[];
  final_metrics: AtifFinalMetrics;
  step_count: number;
  trajectory_depth: number;
  end_time?: string;
  extensions?: Extensions;
  first_step_id?: number;
  parent_action_id?: string;
  parent_reason?: 'subagent';
  parent_step_id?: number;
  parent_trajectory_id?: string;
  start_time?: string;
  status?: 'completed' | 'failed';
}

interface ConversationAtifOptions {
  conversationId: string;
  nodeTraceMap: Map<string, string>;
  nodes: AITraceSpanNode[];
  title: string | null;
}

/** Where a span sits among the conversation's agents and tool calls. */
interface Placement {
  /** The nearest agent span above it. */
  agentId: string | null;
  /** The nearest tool span between it and that agent. */
  toolId: string | null;
}

/** A step before it is numbered, with the spans needed to place tool calls. */
interface DraftStep {
  actions: AtifAction[];
  end: number;
  source: 'user' | 'agent';
  start: number;
  content?: AtifContentPart[];
  generation?: AITraceSpanNode;
}

interface DraftTrajectory {
  agentName: string;
  ancestorIds: string[];
  childIds: string[];
  id: string;
  nodes: AITraceSpanNode[];
  steps: DraftStep[];
  /** Only sub-agents have one. */
  parent?: {agent: AITraceSpanNode; trajectory: DraftTrajectory};
}

/**
 * Converts a conversation to an ATIF v2.0 "trajectories" document, one JSON
 * record per line. See https://atif.harborframework.com/spec/v2.0.
 *
 * The conversation is the session. The top-level runs of an agent, usually one
 * per user message, share a trajectory. Every run of a sub-agent gets its own.
 * Each LLM call is a step that holds the tool calls it made.
 *
 * This reads the spans rather than the rendered transcript, which shows tool
 * calls on the turn after the LLM call that made them and drops token usage.
 */
export function conversationToAtif({
  conversationId,
  nodes,
  nodeTraceMap,
  title,
}: ConversationAtifOptions): string {
  const tree = buildAiSpanTree(nodes, {
    compareSiblings: (a, b) => getNodeStartTimestamp(a) - getNodeStartTimestamp(b),
  });
  const placements = new Map(
    tree.list.map(treeNode => [treeNode.node.id, getPlacement(treeNode)])
  );
  const enrichedById = new Map(enrichAgentMessages(nodes).map(node => [node.id, node]));

  const trajectories = new Map<string, DraftTrajectory>();
  const trajectoryByNodeId = new Map<string, DraftTrajectory>();
  let lastRoot: DraftTrajectory | undefined;
  // Depth-first, so a parent trajectory always comes before its children.
  for (const {node, parent} of tree.list) {
    const {agentId, toolId} = placements.get(node.id)!;
    let trajectory = parent && trajectoryByNodeId.get(parent.node.id);
    // The calling agent's span can be missing: it is only sent when the run ends.
    if (trajectory && isAgent(node) && (agentId || toolId)) {
      trajectory.childIds.push(node.id);
      trajectory = {
        id: node.id,
        agentName: getAgentName(node) ?? UNKNOWN_NAME,
        ancestorIds: [...trajectory.ancestorIds, trajectory.id],
        childIds: [],
        nodes: [],
        parent: {agent: node, trajectory},
        steps: [],
      };
      trajectories.set(trajectory.id, trajectory);
    } else if (!trajectory) {
      const name = getAgentName(node);
      // Not every SDK names the agent on its tool calls.
      trajectory = !name && isTool(node) ? lastRoot : undefined;
      const agentName = name ?? UNKNOWN_NAME;
      const id = `${conversationId}#${agentName}`;
      trajectory ??= trajectories.get(id) ?? {
        id,
        agentName,
        ancestorIds: [],
        childIds: [],
        nodes: [],
        steps: [],
      };
      trajectories.set(trajectory.id, trajectory);
      lastRoot = trajectory;
    }
    trajectoryByNodeId.set(node.id, trajectory);
    trajectory.nodes.push(enrichedById.get(node.id)!);
  }

  const spanExtension = (node: AITraceSpanNode): Extensions => ({
    [EXTENSION_NAMESPACE]: {trace_id: nodeTraceMap.get(node.id), span_id: node.id},
  });

  const stepByActionId = new Map<string, DraftStep>();
  const actionsById = new Map<string, AtifAction>();
  let exportedSpanCount = 0;
  for (const trajectory of trajectories.values()) {
    const {generationSpans, toolSpans} = partitionSpansByType(
      trajectory.nodes.filter(node => !isRerank(node))
    );
    exportedSpanCount += generationSpans.length + toolSpans.length;
    trajectory.steps = buildGenerationSteps(generationSpans);

    // In tree order, so an enclosing tool call is placed before the nested ones.
    const toolIds = new Set(toolSpans.map(tool => tool.id));
    for (const tool of trajectory.nodes.filter(node => toolIds.has(node.id))) {
      const {toolId, agentId} = placements.get(tool.id)!;
      const parentStep = toolId ? stepByActionId.get(toolId) : undefined;
      let step =
        parentStep ??
        trajectory.steps.findLast(
          ({generation}) =>
            generation &&
            getNodeStartTimestamp(generation) <= getNodeStartTimestamp(tool) &&
            placements.get(generation.id)?.agentId === agentId &&
            !placements.get(generation.id)?.toolId
        );
      if (!step) {
        // The LLM call that made it wasn't captured.
        step = {
          source: 'agent',
          start: getNodeStartTimestamp(tool),
          end: getNodeTimestamp(tool),
          actions: [],
        };
        trajectory.steps.push(step);
      }
      const action = toAction(tool, parentStep ? toolId : null, spanExtension(tool));
      step.actions.push(action);
      step.end = Math.max(step.end, getNodeTimestamp(tool));
      stepByActionId.set(tool.id, step);
      actionsById.set(tool.id, action);
    }
    trajectory.steps.sort((a, b) => a.start - b.start);
  }

  const exported = [...trajectories.values()].filter(
    ({steps, childIds, parent}) => steps.length > 0 || childIds.length > 0 || parent
  );
  const records = exported.map(draft => {
    const {agentName} = draft;
    const model = draft.steps.map(getStepModel).find(Boolean);
    const systemPrompt = getConversationSystemPrompt(draft.nodes)?.prompt;
    const steps = draft.steps.map((step, index) =>
      toStep(step, index + 1, {model, spanExtension})
    );
    const {start, end} = getTimeRange(draft.steps);

    const trajectory: AtifTrajectory = {
      ancestor_trajectory_ids: draft.ancestorIds,
      child_trajectory_ids: draft.childIds,
      trajectory_depth: draft.ancestorIds.length,
      agent: {
        name: agentName,
        ...(model && {model: {name: model}}),
        ...(systemPrompt && {system_instructions: systemPrompt}),
        ...(systemPrompt === FILTERED && {
          modified_fields: {system_instructions: {redactions: [{strategy: 'masked'}]}},
        }),
      },
      step_count: steps.length,
      ...(steps.length > 0 && {
        first_step_id: 1,
        start_time: toTimestamp(start),
        end_time: toTimestamp(end),
      }),
      final_metrics: sumMetrics(steps, start, end),
    };

    if (draft.parent) {
      const {agent: agentSpan, trajectory: parent} = draft.parent;
      const {toolId} = placements.get(agentSpan.id)!;
      const spawnAction = toolId ? actionsById.get(toolId) : undefined;
      const spawnStep =
        (spawnAction && stepByActionId.get(spawnAction.action_id)) ??
        parent.steps.findLast(step => step.start <= getNodeStartTimestamp(agentSpan));

      Object.assign(trajectory, {
        parent_trajectory_id: parent.id,
        parent_reason: 'subagent',
        ...(spawnAction && {parent_action_id: spawnAction.action_id}),
        ...(spawnStep && {parent_step_id: parent.steps.indexOf(spawnStep) + 1}),
        status: hasError(agentSpan) ? 'failed' : 'completed',
        extensions: spanExtension(agentSpan),
      } satisfies Partial<AtifTrajectory>);

      if (spawnAction) {
        spawnAction.canonical ??= {
          type: 'subagent',
          subagent: {trajectory_id: draft.id, agent_name: agentName},
        };
      }
    }
    return {draft, steps, trajectory};
  });

  const allSteps = exported.flatMap(({steps}) => steps);
  const {start: sessionStart, end: sessionEnd} = getTimeRange(allSteps);
  const sessionRecord = {
    type: 'session',
    session_id: conversationId,
    session: {
      ...(title && {title}),
      ...(allSteps.length > 0 && {
        start_time: toTimestamp(sessionStart),
        end_time: toTimestamp(sessionEnd),
      }),
      final_metrics: sumMetrics(
        records.flatMap(({steps}) => steps),
        sessionStart,
        sessionEnd
      ),
    },
  };
  const toTrajectoryRecord = (id: string, trajectory: AtifTrajectory) => ({
    type: 'trajectory',
    session_id: conversationId,
    trajectory_id: id,
    trajectory,
  });
  const omittedSpanCount =
    nodes.filter(node => !isAgent(node)).length - exportedSpanCount;

  return [
    {
      type: 'meta',
      meta: {
        schema_version: 'ATIF-v2.0',
        document_type: 'trajectories',
        create_time: new Date().toISOString(),
        manifest: {
          sessions: [sessionRecord],
          trajectories: records.map(({draft, trajectory}) => {
            const {name, model} = trajectory.agent;
            return toTrajectoryRecord(draft.id, {
              ...trajectory,
              agent: {name, ...(model && {model})},
            });
          }),
        },
        // Embeddings, reranks, evaluations, extractions, memory operations and handoffs.
        ...(omittedSpanCount > 0 && {
          extensions: {[EXTENSION_NAMESPACE]: {omitted_span_count: omittedSpanCount}},
        }),
      },
    },
    sessionRecord,
    ...records.flatMap(({draft, steps, trajectory}) => [
      toTrajectoryRecord(draft.id, trajectory),
      ...steps.map(step => ({
        type: 'step',
        session_id: conversationId,
        trajectory_id: draft.id,
        step,
      })),
    ]),
  ]
    .map(record => `${JSON.stringify(record)}\n`)
    .join('');
}

function getPlacement(treeNode: AiSpanTreeNode): Placement {
  let toolId: string | null = null;
  for (let parent = treeNode.parent; parent; parent = parent.parent) {
    if (isAgent(parent.node)) {
      return {agentId: parent.node.id, toolId};
    }
    if (isTool(parent.node)) {
      toolId ??= parent.node.id;
    }
  }
  return {agentId: null, toolId};
}

/** One agent step per LLM call, after a user step when it has a new user message. */
function buildGenerationSteps(generationSpans: AITraceSpanNode[]): DraftStep[] {
  // LLM calls resend the whole history. The transcript already works out which
  // of them carry a new user message.
  const userContentById = new Map(
    turnsToMessages(buildConversationTurns(generationSpans, []))
      .filter(message => message.role === 'user')
      .map(message => [message.nodeId, message.content])
  );

  return generationSpans
    .toSorted((a, b) => getNodeStartTimestamp(a) - getNodeStartTimestamp(b))
    .flatMap(generation => {
      const start = getNodeStartTimestamp(generation);
      const steps: DraftStep[] = [];
      const userText = toTextPart(userContentById.get(generation.id));
      if (userText) {
        steps.push({source: 'user', start, end: start, content: [userText], actions: []});
      }
      const {content, reasoning} = parseAssistantContent(generation);
      const text = toTextPart(content);
      steps.push({
        source: 'agent',
        start,
        end: getNodeTimestamp(generation),
        generation,
        content: [
          ...(reasoning
            ? [{type: 'reasoning' as const, reasoning: {text: reasoning}}]
            : []),
          ...(text ? [text] : []),
        ],
        actions: [],
      });
      return steps;
    });
}

function toStep(
  {source, start, end, content = [], actions, generation}: DraftStep,
  stepId: number,
  {
    model,
    spanExtension,
  }: {model: string | undefined; spanExtension: (node: AITraceSpanNode) => Extensions}
): AtifStep {
  const stepModel = generation && getModelName(generation);
  // Nested tool calls were made by the enclosing tool, not by the LLM.
  const actionParts: AtifContentPart[] = actions
    .filter(action => !action.parent_action_id)
    .map(action => ({type: 'action', action_id: action.action_id}));
  const parts = [...content, ...actionParts];

  return {
    step_id: stepId,
    source,
    start_time: toTimestamp(start),
    end_time: toTimestamp(end),
    ...(stepModel && stepModel !== model && {model: {name: stepModel}}),
    ...(parts.length > 0 && {content: parts}),
    ...(actions.length > 0 && {actions}),
    ...(generation && {
      ...(hasError(generation) && {stop_reason: 'errored'}),
      metrics: toStepMetrics(generation),
      extensions: spanExtension(generation),
    }),
  };
}

function toAction(
  tool: AITraceSpanNode,
  parentToolId: string | null,
  extensions: Extensions
): AtifAction {
  const rawArguments =
    getStringAttr(tool, 'gen_ai.tool.call.arguments') ||
    getStringAttr(tool, 'gen_ai.tool.input');
  const output = toOutputPart(getRawToolOutput(key => tool.attributes?.[key]));

  return {
    action_id: tool.id,
    ...(parentToolId && {parent_action_id: parentToolId}),
    type: 'tool',
    name:
      getStringAttr(tool, SpanFields.GEN_AI_TOOL_NAME) ||
      tool.description ||
      UNKNOWN_NAME,
    start_time: toTimestamp(getNodeStartTimestamp(tool)),
    end_time: toTimestamp(getNodeTimestamp(tool)),
    ...(rawArguments === FILTERED
      ? {modified_fields: {arguments: {redactions: [{strategy: 'omitted'}]}}}
      : rawArguments && {arguments: parseRecord(rawArguments) ?? {input: rawArguments}}),
    ...(output && {output: [output]}),
    ...(hasError(tool) && {errored: true}),
    extensions,
  };
}

function toOutputPart(
  output: string | number | boolean | undefined
): AtifContentPart | null {
  const text = output === undefined ? '' : String(output);
  const data = parseRecord(text);
  return data ? {type: 'data', data} : toTextPart(text);
}

function toTextPart(text: string | null | undefined): AtifContentPart | null {
  if (!text?.trim() || text === EMPTY_TEXT_CONTENT) {
    return null;
  }
  return {
    type: 'text',
    text,
    ...(text === FILTERED && {
      modified_fields: {text: {redactions: [{strategy: 'masked'}]}},
    }),
  };
}

function parseRecord(value: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(value);
    return isRecord(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

function toStepMetrics(generation: AITraceSpanNode): AtifStepMetrics {
  const inputTokens = getNumberAttr(generation, SpanFields.GEN_AI_USAGE_INPUT_TOKENS);
  const outputTokens = getNumberAttr(generation, SpanFields.GEN_AI_USAGE_OUTPUT_TOKENS);
  const reasoningTokens =
    getNumberAttr(generation, SpanFields.GEN_AI_USAGE_REASONING_OUTPUT_TOKENS) ?? 0;
  const cost = getNumberAttr(generation, SpanFields.GEN_AI_COST_TOTAL_TOKENS) ?? 0;
  // ATIF requires input to include cached tokens and output to include reasoning
  // tokens, which not every SDK reports that way.
  const {netNewInput, cached, cacheWrite, output} = getTokenBreakdown({
    inputTokens: inputTokens ?? 0,
    cachedTokens:
      getNumberAttr(generation, SpanFields.GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS) ?? 0,
    cacheWriteTokens: getNumberAttr(
      generation,
      'gen_ai.usage.cache_creation.input_tokens'
    ),
    outputTokens: outputTokens ?? 0,
    reasoningTokens,
    totalTokens: getNumberAttr(generation, SpanFields.GEN_AI_USAGE_TOTAL_TOKENS) ?? 0,
  });

  return {
    ...(inputTokens !== undefined && {
      input_tokens: netNewInput + cached + cacheWrite,
      ...(cached > 0 && {cache_read_tokens: cached}),
      ...(cacheWrite > 0 && {cache_write_tokens: cacheWrite}),
    }),
    ...(outputTokens !== undefined && {
      output_tokens: Math.max(output, reasoningTokens),
      ...(reasoningTokens > 0 && {reasoning_tokens: reasoningTokens}),
    }),
    // A missing cost arrives as 0.
    ...(cost > 0 && {cost_usd: cost, cost_source: 'estimated'}),
    duration_ms: toMilliseconds(
      getNodeTimestamp(generation) - getNodeStartTimestamp(generation)
    ),
  };
}

function sumMetrics(steps: AtifStep[], start: number, end: number): AtifFinalMetrics {
  const metrics = steps.flatMap(step => step.metrics ?? []);
  const sum = (
    key: Exclude<keyof AtifStepMetrics, 'cost_source' | 'duration_ms'>
  ): number | undefined => {
    const values = metrics.flatMap(metric => metric[key] ?? []);
    return values.length > 0 ? values.reduce((total, value) => total + value) : undefined;
  };
  // A partial cost would read as the full one, so ATIF only allows complete totals.
  const hasCompleteCost =
    metrics.length > 0 && metrics.every(metric => metric.cost_usd !== undefined);

  return {
    total_input_tokens: sum('input_tokens'),
    total_output_tokens: sum('output_tokens'),
    total_cache_read_tokens: sum('cache_read_tokens'),
    total_cache_write_tokens: sum('cache_write_tokens'),
    total_reasoning_tokens: sum('reasoning_tokens'),
    ...(hasCompleteCost && {total_cost_usd: sum('cost_usd'), cost_source: 'estimated'}),
    total_steps: steps.length,
    total_llm_calls: metrics.length,
    ...(steps.length > 0 && {total_duration_ms: toMilliseconds(end - start)}),
  };
}

function isAgent(node: AITraceSpanNode): boolean {
  return getStringAttr(node, SpanFields.GEN_AI_OPERATION_TYPE) === 'agent';
}

function isTool(node: AITraceSpanNode): boolean {
  return getStringAttr(node, SpanFields.GEN_AI_OPERATION_TYPE) === 'tool';
}

// Reranks report the same operation type as LLM calls.
function isRerank(node: AITraceSpanNode): boolean {
  return getStringAttr(node, SpanFields.GEN_AI_OPERATION_NAME) === 'rerank';
}

function getAgentName(node: AITraceSpanNode): string | undefined {
  return resolveAgentName(node.attributes ?? {});
}

function getModelName(node: AITraceSpanNode): string | undefined {
  return (
    getStringAttr(node, SpanFields.GEN_AI_RESPONSE_MODEL) ||
    getStringAttr(node, SpanFields.GEN_AI_REQUEST_MODEL) ||
    undefined
  );
}

function getStepModel({generation}: DraftStep): string | undefined {
  return generation && getModelName(generation);
}

function getTimeRange(steps: DraftStep[]): {end: number; start: number} {
  let start = Infinity;
  let end = -Infinity;
  for (const step of steps) {
    start = Math.min(start, step.start);
    end = Math.max(end, step.end);
  }
  return {start, end};
}

function toMilliseconds(seconds: number): number {
  return Math.max(0, Math.round(seconds * 1000));
}

function toTimestamp(seconds: number): string {
  return new Date(seconds * 1000).toISOString();
}
