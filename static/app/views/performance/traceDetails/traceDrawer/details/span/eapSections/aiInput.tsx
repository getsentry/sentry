import type {EventTransaction} from 'sentry/types/event';
import {isRecord} from 'sentry/utils/object/isRecord';
import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import type {AIMessage} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {normalizeToMessages} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {getTraceNodeAttribute} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';

import {tryParsePythonDict} from './aiContentDetection';

const INPUT_ATTRIBUTES = [
  'gen_ai.input.messages',
  'gen_ai.request.messages',
  'ai.input_messages',
  'ai.prompt',
] as const;

/**
 * Gets AI input messages, checking attributes in priority order:
 * `gen_ai.input.messages` > `gen_ai.request.messages` > `ai.input_messages` > `ai.prompt`.
 *
 * Every attribute runs through the same normalizer, so any supported shape
 * (parts, content, {system, prompt}, {messages: ...}, plain string) works on
 * any attribute. System instructions are prepended to the resulting array.
 */
export function getAIInputMessages(
  node: EapSpanNode,
  attributes?: TraceItemResponseAttribute[],
  event?: EventTransaction
): {fixedInvalidJson: boolean; messages: AIMessage[] | null} {
  const systemInstructions = getTraceNodeAttribute(
    'gen_ai.system_instructions',
    node,
    event,
    attributes
  );

  for (const key of INPUT_ATTRIBUTES) {
    const raw = getTraceNodeAttribute(key, node, event, attributes);
    if (!raw) {
      continue;
    }
    const {messages, fixedInvalidJson} = normalizeToMessages(raw.toString(), {
      defaultRole: 'user',
    });
    if (messages && messages.length > 0) {
      return {
        messages: prependSystemInstructions(messages, systemInstructions?.toString()),
        fixedInvalidJson,
      };
    }
  }

  if (systemInstructions) {
    return {
      messages: [
        {role: 'system', content: unwrapStructuredContent(systemInstructions.toString())},
      ],
      fixedInvalidJson: false,
    };
  }

  return {messages: null, fixedInvalidJson: false};
}

function prependSystemInstructions(
  messages: AIMessage[],
  systemInstructions: string | undefined
): AIMessage[] {
  if (!systemInstructions) {
    return messages;
  }
  if (messages.length > 0 && messages[0]!.role === 'system') {
    return messages;
  }
  return [
    {role: 'system', content: unwrapStructuredContent(systemInstructions)},
    ...messages,
  ];
}

/**
 * Extracts text from structured content blocks like
 * `[{type: 'text', content: '...'}]` (Anthropic-style system prompts).
 * Falls back to the raw string when the format is unrecognized.
 */
function unwrapStructuredContent(raw: string): string {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    parsed = tryParsePythonDict(raw);
  }

  if (Array.isArray(parsed)) {
    const texts: string[] = [];
    for (const item of parsed) {
      if (isRecord(item)) {
        const text =
          typeof item.text === 'string'
            ? item.text
            : typeof item.content === 'string'
              ? item.content
              : null;
        if (text) {
          texts.push(text);
        }
      }
    }
    if (texts.length > 0) {
      return texts.join('\n');
    }
  }

  return raw;
}

export function getAIToolInput(
  node: EapSpanNode,
  attributes?: TraceItemResponseAttribute[],
  event?: EventTransaction
) {
  return (
    getTraceNodeAttribute('gen_ai.tool.call.arguments', node, event, attributes) ??
    getTraceNodeAttribute('gen_ai.tool.input', node, event, attributes)
  );
}
