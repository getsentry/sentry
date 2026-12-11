import type {EventTransaction} from 'sentry/types/event';
import {isRecord} from 'sentry/utils/object/isRecord';
import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {extractAssistantOutput} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {getTraceNodeAttribute} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {
  LEGACY_TOOL_OUTPUT_ATTRIBUTE,
  TOOL_CALL_RESULT_ATTRIBUTE,
} from 'sentry/views/insights/pages/agents/utils/toolOutput';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';

interface AIOutputData {
  reasoningText: string | null;
  responseObject: string | null;
  responseText: string | null;
  toolCalls: string | null;
}

const OUTPUT_ATTRIBUTES = ['gen_ai.output.messages', 'gen_ai.response.text'] as const;

/**
 * Gets AI output data, checking attributes in priority order:
 * `gen_ai.output.messages` > `gen_ai.response.text`.
 *
 * Every attribute runs through the same normalizer, so any supported shape
 * (parts, content, {messages: ...}, plain string) works on any attribute.
 * When neither structured attribute yields data, the dedicated
 * `gen_ai.response.object` / `gen_ai.response.tool_calls` fields are used as
 * supplementary fallbacks.
 */
export function getAIOutputData(
  node: EapSpanNode,
  attributes?: TraceItemResponseAttribute[],
  event?: EventTransaction
): AIOutputData {
  for (const key of OUTPUT_ATTRIBUTES) {
    const raw = getTraceNodeAttribute(key, node, event, attributes);
    if (!raw) {
      continue;
    }
    const extracted = extractAssistantOutput(raw.toString(), {defaultRole: 'assistant'});
    if (
      extracted.reasoningText ||
      extracted.responseText ||
      extracted.responseObject ||
      extracted.toolCalls
    ) {
      return {
        reasoningText: extracted.reasoningText,
        responseText: extracted.responseText,
        responseObject: extracted.responseObject,
        toolCalls: extracted.toolCalls,
      };
    }
  }

  const responseObject = getTraceNodeAttribute(
    'gen_ai.response.object',
    node,
    event,
    attributes
  );
  const toolCalls = getTraceNodeAttribute(
    'gen_ai.response.tool_calls',
    node,
    event,
    attributes
  );

  return {
    reasoningText: null,
    responseText: null,
    responseObject: responseObject?.toString() ?? null,
    toolCalls: toolCalls?.toString() ?? null,
  };
}

export function getAIToolOutput(
  node: EapSpanNode,
  attributes?: TraceItemResponseAttribute[],
  event?: EventTransaction
) {
  const result = getTraceNodeAttribute(
    TOOL_CALL_RESULT_ATTRIBUTE,
    node,
    event,
    attributes
  );
  if (result === undefined || result === null) {
    return getTraceNodeAttribute(LEGACY_TOOL_OUTPUT_ATTRIBUTE, node, event, attributes);
  }

  let parsed: unknown = result;
  if (typeof result === 'string') {
    try {
      parsed = JSON.parse(result);
    } catch {
      return result;
    }
  }

  if (isRecord(parsed) && 'input' in parsed && 'output' in parsed) {
    // Serialize even scalar outputs so false, 0, null, and empty strings remain visible.
    return JSON.stringify(parsed.output);
  }
  return result;
}
