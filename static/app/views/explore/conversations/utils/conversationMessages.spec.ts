import {ConversationFixture} from 'sentry-fixture/conversation';

import {annotate} from '@sentry/scraps/markdown/annotation';

import {SpanFields} from 'sentry/views/insights/types';

import {
  attachSubConversations,
  buildConversationTurns,
  callContainsNode,
  embeddingSpansToMessages,
  enrichAgentMessages,
  evaluationSpansToMessages,
  extractionSpansToMessages,
  extractMessagesFromNodes,
  getInputMessageStats,
  getNodeTimestamp,
  hasCapturedMessageContent,
  type ConversationMessage,
  memorySpansToMessages,
  mergeEmptyTurns,
  messagesToMarkdown,
  NOT_REPORTED,
  parseAssistantContent,
  parseSystemPrompt,
  parseUserContent,
  partitionSpansByType,
  someMessageDeep,
  type SubAgentCall,
  turnsToMessages,
} from './conversationMessages';

// How the conversation view marks a value that PII scrubbing replaced entirely.
const MARKED_FILTERED = annotate(
  '[Filtered]',
  JSON.stringify({ruleId: '@password:filter', remark: 's'})
);

function createMockNode(overrides: {
  id: string;
  attributes?: Record<string, string | number>;
  endTimestamp?: number;
  startTimestamp?: number;
}) {
  const {id, attributes = {}, startTimestamp = 1000, endTimestamp} = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.generate',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {[SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client', ...attributes},
    errors: new Set(),
  };
}

function createMockToolNode(overrides: {
  id: string;
  toolName: string;
  endTimestamp?: number;
  startTimestamp?: number;
}) {
  const {id, toolName, startTimestamp = 1000, endTimestamp} = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.execute_tool',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'tool',
      [SpanFields.GEN_AI_TOOL_NAME]: toolName,
    },
    errors: new Set(),
  };
}

function createMockEmbeddingNode(overrides: {
  id: string;
  endTimestamp?: number;
  input?: string;
  model?: string;
  startTimestamp?: number;
  tokens?: number;
}) {
  const {
    id,
    input = 'search query',
    model = 'text-embedding-005',
    startTimestamp = 1000,
    endTimestamp,
    tokens,
  } = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.embeddings',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'embeddings',
      [SpanFields.GEN_AI_EMBEDDINGS_INPUT]: input,
      [SpanFields.GEN_AI_RESPONSE_MODEL]: model,
      ...(tokens === undefined ? {} : {[SpanFields.GEN_AI_USAGE_TOTAL_TOKENS]: tokens}),
    },
    errors: new Set(),
  };
}

// Mirrors the node `useConversation` produces for an evaluation span: it reports
// gen_ai.operation.type "ai_client" like an LLM call and is recognized by
// gen_ai.operation.name.
function createMockEvaluationNode(overrides: {id: string; startTimestamp?: number}) {
  const {id, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 500;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.evaluate',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'evaluate',
      [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
        {
          type: 'evaluation',
          state: 'I cannot log in.',
          questions: {urgency: {type: 'score', criteria: ['low', 'medium', 'high']}},
        },
      ]),
      [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
        {type: 'evaluation', answers: {urgency: {type: 'score', score: 1.6}}},
      ]),
    },
    errors: new Set(),
  };
}

// Mirrors the node `useConversation` produces for an extraction span: it reports
// gen_ai.operation.type "ai_client" like an LLM call and is recognized by
// gen_ai.operation.name.
function createMockExtractionNode(overrides: {id: string; startTimestamp?: number}) {
  const {id, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 500;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.extract',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'extract',
      [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
        {
          state: 'Invoice INV-2291',
          fields: {invoice_number: {type: 'text'}, po_number: {type: 'text'}},
        },
      ]),
      [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
        {
          answers: {
            invoice_number: {type: 'text', span: [8, 16], value: 'INV-2291'},
            po_number: {type: 'text', value: null},
          },
        },
      ]),
    },
    errors: new Set(),
  };
}

// Mirrors the node `useConversation` produces for a memory span: until Relay
// sets a dedicated operation.type it reports "ai_client" like an LLM call and is
// recognized by gen_ai.operation.name.
function createMockMemoryNode(overrides: {
  id: string;
  records?: string;
  startTimestamp?: number;
}) {
  const {id, records, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.search_memory',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'search_memory',
      [SpanFields.GEN_AI_MEMORY_STORE_ID]: 'user-prefs',
      [SpanFields.GEN_AI_MEMORY_QUERY_TEXT]: 'dietary preferences',
      ...(records === undefined ? {} : {[SpanFields.GEN_AI_MEMORY_RECORDS]: records}),
    },
    errors: new Set(),
  };
}

type Turn = Parameters<typeof turnsToMessages>[0][number];

function makeTurn(overrides: Partial<Turn> = {}): Turn {
  return {
    generation: {id: 'gen-1', value: {start_timestamp: 1000, end_timestamp: 1100}} as any,
    userContent: null,
    assistantContent: null,
    toolCalls: [],
    reasoning: null,
    userEmail: undefined,
    ...overrides,
  };
}

// A span with any operation type and an optional parent, for tests that
// depend on the span hierarchy.
function createSpan(overrides: {
  id: string;
  opType: string;
  attributes?: Record<string, string | number>;
  endTimestamp?: number;
  name?: string;
  parentId?: string;
  startTimestamp?: number;
}) {
  const {
    id,
    opType,
    attributes = {},
    name = 'gen_ai.generate',
    parentId,
    startTimestamp = 1000,
    endTimestamp,
  } = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: name,
    startTimestamp,
    endTimestamp: end,
    value: {
      start_timestamp: startTimestamp,
      end_timestamp: end,
      parent_span_id: parentId,
      name,
    },
    attributes: {[SpanFields.GEN_AI_OPERATION_TYPE]: opType, ...attributes},
    errors: new Set(),
  } as any;
}

describe('conversationMessages utilities', () => {
  describe('getNodeTimestamp', () => {
    it('returns end_timestamp from node value', () => {
      const node = createMockNode({
        id: 'node-1',
        startTimestamp: 1500,
        endTimestamp: 1600,
      });
      expect(getNodeTimestamp(node as any)).toBe(1600);
    });

    it('returns 0 when no timestamp is present', () => {
      const node = {id: 'node-1', value: {}} as any;
      expect(getNodeTimestamp(node)).toBe(0);
    });
  });

  describe('parseUserContent', () => {
    it('parses user message from gen_ai.input.messages', () => {
      const messages = JSON.stringify([{role: 'user', content: 'User input'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBe('User input');
    });

    it('falls back to gen_ai.request.messages', () => {
      const messages = JSON.stringify([{role: 'user', content: 'Request message'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_REQUEST_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBe('Request message');
    });

    it('prefers gen_ai.input.messages over gen_ai.request.messages', () => {
      const inputMessages = JSON.stringify([{role: 'user', content: 'Input wins'}]);
      const requestMessages = JSON.stringify([{role: 'user', content: 'Request loses'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: inputMessages,
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        },
      });
      expect(parseUserContent(node as any)).toBe('Input wins');
    });

    it('falls back to request.messages when input.messages is empty string', () => {
      const requestMessages = JSON.stringify([
        {role: 'user', content: 'Request fallback'},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: '',
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        },
      });
      expect(parseUserContent(node as any)).toBe('Request fallback');
    });

    it('finds last user message in array', () => {
      const messages = JSON.stringify([
        {role: 'system', content: 'System prompt'},
        {role: 'user', content: 'First user'},
        {role: 'assistant', content: 'Response'},
        {role: 'user', content: 'Last user'},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBe('Last user');
    });

    it('returns null when no user message exists', () => {
      const messages = JSON.stringify([{role: 'system', content: 'System only'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBeNull();
    });

    it('treats a plain string as the user message', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: 'not valid json'},
      });
      expect(parseUserContent(node as any)).toBe('not valid json');
    });

    it('returns null when request messages JSON is truncated', () => {
      const truncatedJson =
        '[{"role":"assistant","content":[{"type":"tool_use","name":"search","input":"{}"}]},{"role":"user","content":[{"type":"tool_result","tool_use_id":"toolu_123","content":"GoCD API 401 Unautho';
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_REQUEST_MESSAGES]: truncatedJson},
      });
      expect(parseUserContent(node as any)).toBeNull();
    });

    it('returns null when no messages attribute', () => {
      const node = createMockNode({id: 'node-1'});
      expect(parseUserContent(node as any)).toBeNull();
    });

    it('returns [Filtered] when input messages are scrubbed', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: '[Filtered]'},
      });
      expect(parseUserContent(node as any)).toBe('[Filtered]');
    });

    it('keeps the marks of scrubbed input messages', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: MARKED_FILTERED},
      });
      expect(parseUserContent(node as any)).toBe(MARKED_FILTERED);
      expect(getInputMessageStats(node as any)).toEqual({
        totalMessageCount: 0,
        userMessageCount: 0,
      });
    });

    it('parses parts-format user messages', () => {
      const messages = JSON.stringify([
        {role: 'user', parts: [{type: 'text', content: 'Parts question'}]},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBe('Parts question');
    });

    it('unwraps OpenRouter-style {messages: [...]} wrapper', () => {
      const messages = JSON.stringify({
        messages: [{role: 'user', content: 'Wrapped question'}],
      });
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_REQUEST_MESSAGES]: messages},
      });
      expect(parseUserContent(node as any)).toBe('Wrapped question');
    });
  });

  describe('getInputMessageStats', () => {
    it.each([
      {
        name: 'counts total and user messages in a cumulative history',
        input: JSON.stringify([
          {role: 'user', content: 'First'},
          {role: 'assistant', content: 'Reply'},
          {role: 'user', content: 'Second'},
        ]),
        expected: {totalMessageCount: 3, userMessageCount: 2},
      },
      {
        name: 'reports a single-message input as non-cumulative',
        input: JSON.stringify([{role: 'user', content: 'Only message'}]),
        expected: {totalMessageCount: 1, userMessageCount: 1},
      },
      {
        name: 'excludes system messages from counts',
        input: JSON.stringify([
          {role: 'system', content: 'You are a helpful assistant'},
          {role: 'user', content: 'Hello'},
        ]),
        expected: {totalMessageCount: 1, userMessageCount: 1},
      },
      {
        name: 'counts tool requests as history but not tool results as user turns',
        input: JSON.stringify([
          {role: 'user', content: 'Hello'},
          {
            role: 'assistant',
            content: [{type: 'tool_use', id: 'toolu_1', name: 'search', input: {}}],
          },
          {
            role: 'user',
            content: [{type: 'tool_result', tool_use_id: 'toolu_1', content: 'Found it'}],
          },
        ]),
        expected: {totalMessageCount: 3, userMessageCount: 1},
      },
      {
        name: 'returns zeroes when input is scrubbed',
        input: '[Filtered]',
        expected: {totalMessageCount: 0, userMessageCount: 0},
      },
    ])('$name', ({input, expected}) => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_INPUT_MESSAGES]: input},
      });
      expect(getInputMessageStats(node as any)).toEqual(expected);
    });

    it('returns zeroes when input is missing', () => {
      const node = createMockNode({id: 'node-1'});
      expect(getInputMessageStats(node as any)).toEqual({
        totalMessageCount: 0,
        userMessageCount: 0,
      });
    });
  });

  describe('parseAssistantContent', () => {
    it('parses assistant message from gen_ai.output.messages', () => {
      const messages = JSON.stringify([{role: 'assistant', content: 'Output response'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      expect(parseAssistantContent(node as any).content).toBe('Output response');
    });

    it('falls back to gen_ai.response.text', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_RESPONSE_TEXT]: 'Response text fallback'},
      });
      expect(parseAssistantContent(node as any).content).toBe('Response text fallback');
    });

    it('falls back to gen_ai.response.object', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_RESPONSE_OBJECT]: 'Response object fallback'},
      });
      expect(parseAssistantContent(node as any).content).toBe('Response object fallback');
    });

    it('prefers gen_ai.output.messages over response.text', () => {
      const outputMessages = JSON.stringify([
        {role: 'assistant', content: 'Output wins'},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: outputMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Response loses',
        },
      });
      expect(parseAssistantContent(node as any).content).toBe('Output wins');
    });

    it('returns null content when no assistant content', () => {
      const node = createMockNode({id: 'node-1'});
      expect(parseAssistantContent(node as any).content).toBeNull();
    });

    it('extracts content from non-array JSON object in output messages', () => {
      const outputObj = JSON.stringify({content: 'Object content response'});
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: outputObj},
      });
      expect(parseAssistantContent(node as any).content).toBe('Object content response');
    });

    it('falls back to response.text when output messages is object without content', () => {
      const outputObj = JSON.stringify({other: 'no content key'});
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: outputObj,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Fallback text',
        },
      });
      expect(parseAssistantContent(node as any).content).toBe('Fallback text');
    });

    it('returns [Filtered] when output messages are scrubbed', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: '[Filtered]'},
      });
      expect(parseAssistantContent(node as any).content).toBe('[Filtered]');
    });

    it('keeps the marks of scrubbed output messages', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: MARKED_FILTERED},
      });
      expect(parseAssistantContent(node as any)).toEqual({
        content: MARKED_FILTERED,
        reasoning: null,
      });
    });

    it('treats a plain string output.messages as the assistant response', () => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: 'just a plain response'},
      });
      expect(parseAssistantContent(node as any).content).toBe('just a plain response');
    });

    it('parses parts-format assistant messages', () => {
      const messages = JSON.stringify([
        {role: 'assistant', parts: [{type: 'text', text: 'Parts response'}]},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      expect(parseAssistantContent(node as any).content).toBe('Parts response');
    });

    it('falls back to response.text when output.messages has no assistant role', () => {
      const messages = JSON.stringify([{role: 'user', content: 'no assistant here'}]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'fallback text',
        },
      });
      expect(parseAssistantContent(node as any).content).toBe('fallback text');
    });

    it('returns null content when output.messages has tool calls but no text', () => {
      const messages = JSON.stringify([
        {
          role: 'assistant',
          parts: [{type: 'tool_call', toolCallId: 'tc-1', toolName: 'search', args: {}}],
        },
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages,
          [SpanFields.GEN_AI_RESPONSE_OBJECT]: '{"tool_calls": [{"name": "search"}]}',
        },
      });
      // Should NOT fall through to gen_ai.response.object
      expect(parseAssistantContent(node as any).content).toBeNull();
    });

    it.each([
      {
        name: 'object content',
        output: [{role: 'assistant', content: {city: 'Sydney', temp: 21}}],
        expected: {city: 'Sydney', temp: 21},
      },
      {
        name: 'JSON string content',
        output: [{role: 'assistant', content: '{"city":"Sydney"}'}],
        expected: {city: 'Sydney'},
      },
      {
        name: 'object parts',
        output: [
          {role: 'assistant', parts: [{type: 'object', content: {city: 'Sydney'}}]},
        ],
        expected: {type: 'object', content: {city: 'Sydney'}},
      },
    ])('returns structured output.messages with $name as JSON', ({output, expected}) => {
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify(output)},
      });
      const {content} = parseAssistantContent(node as any);
      expect(JSON.parse(content!)).toEqual(expected);
    });

    it('prefers text over structured output in output.messages', () => {
      const messages = JSON.stringify([
        {
          role: 'assistant',
          parts: [
            {type: 'text', text: 'Here is the forecast'},
            {type: 'object', content: {city: 'Sydney'}},
          ],
        },
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      expect(parseAssistantContent(node as any).content).toBe('Here is the forecast');
    });

    it('returns text when output.messages has both text and tool calls', () => {
      const messages = JSON.stringify([
        {
          role: 'assistant',
          parts: [
            {type: 'text', text: 'Let me search for that'},
            {type: 'tool_call', toolCallId: 'tc-1', toolName: 'search', args: {}},
          ],
        },
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      expect(parseAssistantContent(node as any).content).toBe('Let me search for that');
    });
  });

  describe('partitionSpansByType', () => {
    it('separates generation and tool spans', () => {
      const generationNode = createMockNode({id: 'gen-1', startTimestamp: 1000});
      const toolNode = createMockToolNode({
        id: 'tool-1',
        toolName: 'search',
        startTimestamp: 1500,
      });
      const result = partitionSpansByType([generationNode, toolNode] as any);

      expect(result.generationSpans).toHaveLength(1);
      expect(result.toolSpans).toHaveLength(1);
      expect(result.generationSpans[0]?.id).toBe('gen-1');
      expect(result.toolSpans[0]?.id).toBe('tool-1');
    });

    it('sorts by end timestamp, not start timestamp', () => {
      // gen-1 starts later but ends first
      const gen1 = createMockNode({
        id: 'gen-1',
        startTimestamp: 2000,
        endTimestamp: 2100,
      });
      // gen-2 starts earlier but ends later
      const gen2 = createMockNode({
        id: 'gen-2',
        startTimestamp: 1000,
        endTimestamp: 3000,
      });
      const tool1 = createMockToolNode({
        id: 'tool-1',
        toolName: 'a',
        startTimestamp: 3000,
        endTimestamp: 3500,
      });
      const tool2 = createMockToolNode({
        id: 'tool-2',
        toolName: 'b',
        startTimestamp: 1500,
        endTimestamp: 1600,
      });

      const result = partitionSpansByType([gen1, gen2, tool1, tool2] as any);

      // Sorted by end_timestamp: gen-1 (2100) before gen-2 (3000)
      expect(result.generationSpans.map(s => s.id)).toEqual(['gen-1', 'gen-2']);
      expect(result.toolSpans.map(s => s.id)).toEqual(['tool-2', 'tool-1']);
    });

    it('ignores spans without recognized operation type', () => {
      const unknownNode = {
        id: 'unknown',
        value: {start_timestamp: 1000},
        attributes: {[SpanFields.GEN_AI_OPERATION_TYPE]: 'unknown'},
        errors: new Set(),
      };
      const genNode = createMockNode({id: 'gen-1'});

      const result = partitionSpansByType([unknownNode, genNode] as any);

      expect(result.generationSpans).toHaveLength(1);
      expect(result.toolSpans).toHaveLength(0);
    });

    it('separates embeddings spans from generation and tool spans', () => {
      const generationNode = createMockNode({id: 'gen-1', startTimestamp: 1000});
      const toolNode = createMockToolNode({
        id: 'tool-1',
        toolName: 'search',
        startTimestamp: 1500,
      });
      const embeddingNode = createMockEmbeddingNode({
        id: 'embed-1',
        startTimestamp: 2000,
      });

      const result = partitionSpansByType([
        generationNode,
        toolNode,
        embeddingNode,
      ] as any);

      expect(result.generationSpans.map(s => s.id)).toEqual(['gen-1']);
      expect(result.toolSpans.map(s => s.id)).toEqual(['tool-1']);
      expect(result.embeddingSpans.map(s => s.id)).toEqual(['embed-1']);
    });

    it('recognizes an embeddings span by its operation name even though operation.type reports ai_client', () => {
      const embeddingNode = createMockEmbeddingNode({id: 'embed-1'});

      const result = partitionSpansByType([embeddingNode] as any);

      expect(result.embeddingSpans.map(s => s.id)).toEqual(['embed-1']);
      expect(result.generationSpans).toHaveLength(0);
    });

    it('separates evaluation spans from generations even though operation.type reports ai_client', () => {
      const result = partitionSpansByType([
        createMockNode({id: 'gen-1'}),
        createMockEvaluationNode({id: 'eval-1'}),
      ] as any);

      expect(result.evaluationSpans.map(s => s.id)).toEqual(['eval-1']);
      expect(result.generationSpans.map(s => s.id)).toEqual(['gen-1']);
    });

    it('separates extraction spans from generations even though operation.type reports ai_client', () => {
      const result = partitionSpansByType([
        createMockNode({id: 'gen-1'}),
        createMockExtractionNode({id: 'extract-1'}),
      ] as any);

      expect(result.extractionSpans.map(s => s.id)).toEqual(['extract-1']);
      expect(result.generationSpans.map(s => s.id)).toEqual(['gen-1']);
    });

    it('separates memory spans from generations even though operation.type reports ai_client', () => {
      const result = partitionSpansByType([
        createMockNode({id: 'gen-1'}),
        createMockMemoryNode({id: 'mem-1'}),
      ] as any);

      expect(result.memorySpans.map(s => s.id)).toEqual(['mem-1']);
      expect(result.generationSpans.map(s => s.id)).toEqual(['gen-1']);
    });
  });

  describe('evaluationSpansToMessages', () => {
    it('maps an evaluation span to a standalone message', () => {
      const [message] = evaluationSpansToMessages([
        createMockEvaluationNode({id: 'eval-1'}) as any,
      ]);

      expect(message).toMatchObject({
        id: 'evaluation-eval-1',
        role: 'evaluation',
        content: '',
        nodeId: 'eval-1',
        duration: 500,
      });
      expect(message?.evaluation?.input?.state).toEqual([
        {parts: [{kind: 'text', text: 'I cannot log in.'}]},
      ]);
      expect(message?.evaluation?.answers).toEqual([
        {kind: 'score', key: 'urgency', score: 1.6},
      ]);
    });
  });

  describe('extractionSpansToMessages', () => {
    it('maps an extraction span to a standalone message', () => {
      const [message] = extractionSpansToMessages([
        createMockExtractionNode({id: 'extract-1'}) as any,
      ]);

      expect(message).toMatchObject({
        id: 'extraction-extract-1',
        role: 'extraction',
        content: '',
        nodeId: 'extract-1',
        duration: 500,
      });
      expect(message?.extraction?.source).toBe('Invoice INV-2291');
      expect(message?.extraction?.answers?.map(answer => answer.key)).toEqual([
        'invoice_number',
        'po_number',
      ]);
    });
  });

  describe('memorySpansToMessages', () => {
    it('maps a memory span to a standalone message with parsed records', () => {
      const records = JSON.stringify([{content: 'User prefers dark mode', score: 0.95}]);
      const [message] = memorySpansToMessages([
        createMockMemoryNode({id: 'mem-1', records}) as any,
      ]);

      expect(message).toMatchObject({
        id: 'memory-mem-1',
        role: 'memory',
        content: '',
        nodeId: 'mem-1',
        duration: 100,
      });
      expect(message?.memory?.operation).toBe('search_memory');
      expect(message?.memory?.query).toBe('dietary preferences');
      expect(message?.memory?.records).toEqual([
        {content: 'User prefers dark mode', score: 0.95},
      ]);
    });
  });

  describe('embeddingSpansToMessages', () => {
    it('maps an embeddings span to a standalone message', () => {
      const node = createMockEmbeddingNode({
        id: 'embed-1',
        input: 'search query',
        tokens: 6,
        startTimestamp: 1000,
        endTimestamp: 1200,
      });

      const messages = embeddingSpansToMessages([node as any]);

      expect(messages).toHaveLength(1);
      expect(messages[0]).toMatchObject({
        id: 'embedding-embed-1',
        role: 'embedding',
        content: '',
        nodeId: 'embed-1',
        embeddingInput: 'search query',
        embeddingTokens: 6,
        embeddingHasError: false,
        duration: 200,
      });
    });

    it('skips spans with no captured input', () => {
      const node = {
        id: 'embed-1',
        value: {start_timestamp: 1000, end_timestamp: 1200},
        attributes: {
          [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
          [SpanFields.GEN_AI_OPERATION_NAME]: 'embeddings',
          [SpanFields.GEN_AI_RESPONSE_MODEL]: 'text-embedding-005',
        },
        errors: new Set(),
      };

      expect(embeddingSpansToMessages([node as any])).toEqual([]);
    });
  });

  describe('buildConversationTurns', () => {
    it('builds turns with user and assistant content', () => {
      const requestMessages = JSON.stringify([{role: 'user', content: 'Hello'}]);
      const genNode = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hi there',
        },
      });

      const turns = buildConversationTurns([genNode as any], []);

      expect(turns).toHaveLength(1);
      expect(turns[0]?.userContent).toBe('Hello');
      expect(turns[0]?.assistantContent).toBe('Hi there');
    });

    it('assigns tool calls to correct generation', () => {
      const gen1 = createMockNode({id: 'gen-1', startTimestamp: 1000});
      const tool = createMockToolNode({
        id: 'tool-1',
        toolName: 'search',
        startTimestamp: 1500,
      });
      const gen2 = createMockNode({id: 'gen-2', startTimestamp: 2000});

      const turns = buildConversationTurns([gen1, gen2] as any, [tool] as any);

      expect(turns[0]?.toolCalls).toHaveLength(0);
      expect(turns[1]?.toolCalls).toHaveLength(1);
      expect(turns[1]?.toolCalls[0]?.name).toBe('search');
    });

    it('treats whitespace-only content as absent so no blank bubble renders', () => {
      const requestMessages = JSON.stringify([{role: 'user', content: '   '}]);
      const genNode = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: '\n\n',
        },
      });

      const turns = buildConversationTurns([genNode as any], []);

      expect(turns[0]?.userContent).toBeNull();
      expect(turns[0]?.assistantContent).toBeNull();
    });
  });

  describe('mergeEmptyTurns', () => {
    it('merges tool calls from empty turns into next turn', () => {
      const turns = [
        makeTurn({
          generation: {id: 'gen-1'} as any,
          userContent: 'Question 1',
          toolCalls: [{name: 'search', nodeId: 'tool-1', hasError: false}],
        }),
        makeTurn({
          generation: {id: 'gen-2'} as any,
          userContent: 'Question 2',
          assistantContent: 'Answer',
          toolCalls: [{name: 'calc', nodeId: 'tool-2', hasError: false}],
        }),
      ];

      const merged = mergeEmptyTurns(turns);

      expect(merged).toHaveLength(2);
      expect(merged[1]?.toolCalls).toHaveLength(2);
      expect(merged[1]?.toolCalls.map(t => t.name)).toEqual(['search', 'calc']);
    });

    it('chains multiple empty turns', () => {
      const turns = [
        makeTurn({
          generation: {id: 'gen-1'} as any,
          userContent: 'Q1',
          toolCalls: [{name: 'tool-a', nodeId: 't-1', hasError: false}],
        }),
        makeTurn({
          generation: {id: 'gen-2'} as any,
          toolCalls: [{name: 'tool-b', nodeId: 't-2', hasError: false}],
        }),
        makeTurn({
          generation: {id: 'gen-3'} as any,
          userContent: 'Q2',
          assistantContent: 'Final answer',
          toolCalls: [{name: 'tool-c', nodeId: 't-3', hasError: false}],
        }),
      ];

      const merged = mergeEmptyTurns(turns);

      // Turn 1 keeps user content but no tool calls (they moved to turn 3)
      // Turn 2 is skipped (no user content, no assistant content)
      // Turn 3 has all tool calls merged
      expect(merged).toHaveLength(2);
      expect(merged[1]?.toolCalls).toHaveLength(3);
      expect(merged[1]?.toolCalls.map(t => t.name)).toEqual([
        'tool-a',
        'tool-b',
        'tool-c',
      ]);
    });

    it('flushes pending tool calls onto last turn when no subsequent turn has content', () => {
      const turns = [
        makeTurn({
          generation: {id: 'gen-1'} as any,
          userContent: 'Question',
          assistantContent: 'Answer',
        }),
        makeTurn({
          generation: {id: 'gen-2'} as any,
          toolCalls: [{name: 'search', nodeId: 'tool-1', hasError: false}],
        }),
      ];

      const merged = mergeEmptyTurns(turns);

      // The pending tool call should be flushed onto the last result turn
      expect(merged).toHaveLength(1);
      expect(merged[0]?.toolCalls).toHaveLength(1);
      expect(merged[0]?.toolCalls[0]?.name).toBe('search');
    });

    it('keeps tool calls on a reasoning-only turn instead of carrying them forward', () => {
      // A think→tool→think→tool loop: each generation reasons but emits no
      // assistant text. The tool calls must stay attached to their reasoning
      // turn, not pile onto the final turn.
      const turns = [
        makeTurn({generation: {id: 'gen-1'} as any, reasoning: 'Thinking 1'}),
        makeTurn({
          generation: {id: 'gen-2'} as any,
          reasoning: 'Thinking 2',
          toolCalls: [{name: 'search', nodeId: 'tool-1', hasError: false}],
        }),
        makeTurn({
          generation: {id: 'gen-3'} as any,
          reasoning: 'Thinking 3',
          assistantContent: 'Done',
          toolCalls: [{name: 'calc', nodeId: 'tool-2', hasError: false}],
        }),
      ];

      const merged = mergeEmptyTurns(turns);

      expect(merged).toHaveLength(3);
      expect(merged[0]?.toolCalls.map(t => t.name)).toEqual([]);
      expect(merged[1]?.toolCalls.map(t => t.name)).toEqual(['search']);
      expect(merged[2]?.toolCalls.map(t => t.name)).toEqual(['calc']);
    });

    it('preserves user content turns even without assistant response', () => {
      const turns = [
        makeTurn({
          generation: {id: 'gen-1'} as any,
          userContent: 'Question without answer',
        }),
      ];

      const merged = mergeEmptyTurns(turns);

      expect(merged).toHaveLength(1);
      expect(merged[0]?.userContent).toBe('Question without answer');
    });
  });

  describe('turnsToMessages', () => {
    it('creates user and assistant messages from turns', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Hello',
          assistantContent: 'Hi there',
          userEmail: 'user@example.com',
        }),
      ];

      const messages = turnsToMessages(turns);

      expect(messages).toHaveLength(2);
      expect(messages[0]).toMatchObject({
        role: 'user',
        content: 'Hello',
        userEmail: 'user@example.com',
      });
      expect(messages[1]).toMatchObject({role: 'assistant', content: 'Hi there'});
    });

    // Same user text in two turns: collapse only for a cumulative tool loop.
    it.each([
      {
        name: 'keeps a repeat when the cumulative user-message count grows',
        turn1: {assistantContent: 'A1', userMessageCount: 1},
        turn2: {assistantContent: 'A2', userMessageCount: 2},
        users: 2,
      },
      {
        name: 'keeps a repeat from non-cumulative single-message inputs',
        turn1: {assistantContent: 'A', hasInputHistory: false},
        turn2: {assistantContent: 'A', hasInputHistory: false},
        users: 2,
      },
      {
        name: 'collapses a repeat carried across a tool loop (stable count)',
        turn1: {
          toolCalls: [{name: 'weather', nodeId: 'tool-1', hasError: false}],
          userMessageCount: 1,
        },
        turn2: {assistantContent: 'A', userMessageCount: 1},
        users: 1,
      },
    ])('deduplicates user messages: $name', ({turn1, turn2, users}) => {
      const messages = turnsToMessages([
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Hello',
          ...turn1,
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 2000, end_timestamp: 2100},
          } as any,
          userContent: 'Hello',
          ...turn2,
        }),
      ]);

      expect(messages.filter(m => m.role === 'user')).toHaveLength(users);
    });

    it('does not deduplicate user messages with different whitespace or case', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Hello',
          assistantContent: 'Response 1',
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 2000, end_timestamp: 2100},
          } as any,
          userContent: '  HELLO  ', // Different due to whitespace and case
          assistantContent: 'Response 2',
        }),
      ];

      const messages = turnsToMessages(turns);

      const userMessages = messages.filter(m => m.role === 'user');
      expect(userMessages).toHaveLength(2);
    });

    it('deduplicates assistant messages by exact content', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Question 1',
          assistantContent: 'Same response',
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 2000, end_timestamp: 2100},
          } as any,
          userContent: 'Question 2',
          assistantContent: 'Same response', // Exact same content
        }),
      ];

      const messages = turnsToMessages(turns);

      const assistantMessages = messages.filter(m => m.role === 'assistant');
      expect(assistantMessages).toHaveLength(1);
    });

    it.each([
      ['[Filtered]', '[Filtered]'],
      ['marked [Filtered]', MARKED_FILTERED],
    ])('does not deduplicate %s messages across turns', (_, filtered) => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: filtered,
          assistantContent: filtered,
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 2000, end_timestamp: 2100},
          } as any,
          userContent: filtered,
          assistantContent: filtered,
        }),
      ];

      const messages = turnsToMessages(turns);

      const userMessages = messages.filter(m => m.role === 'user');
      const assistantMessages = messages.filter(m => m.role === 'assistant');

      expect(userMessages).toHaveLength(2);
      expect(assistantMessages).toHaveLength(2);
    });

    function assistantFromAttributes(attributes: Record<string, string>) {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
            attributes,
          } as any,
          userContent: 'Hello',
          assistantContent: 'Hi',
        }),
      ];
      return turnsToMessages(turns).find(m => m.role === 'assistant');
    }

    it('resolves agentName from agent.name, then function_id, preferring agent.name', () => {
      expect(
        assistantFromAttributes({[SpanFields.GEN_AI_AGENT_NAME]: 'my-agent'})?.agentName
      ).toBe('my-agent');
      expect(
        assistantFromAttributes({[SpanFields.GEN_AI_FUNCTION_ID]: 'vercel-func'})
          ?.agentName
      ).toBe('vercel-func');
      expect(
        assistantFromAttributes({
          [SpanFields.GEN_AI_AGENT_NAME]: 'preferred-agent',
          [SpanFields.GEN_AI_FUNCTION_ID]: 'fallback-func',
        })?.agentName
      ).toBe('preferred-agent');
    });

    it('resolves modelName from gen_ai.response.model, undefined when unset', () => {
      expect(
        assistantFromAttributes({[SpanFields.GEN_AI_RESPONSE_MODEL]: 'gpt-4o'})?.modelName
      ).toBe('gpt-4o');
      const assistant = assistantFromAttributes({});
      expect(assistant?.agentName).toBeUndefined();
      expect(assistant?.modelName).toBeUndefined();
    });

    it('attaches tool calls to assistant messages', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Question',
          assistantContent: 'Answer',
          toolCalls: [{name: 'search', nodeId: 'tool-1', hasError: false}],
        }),
      ];

      const messages = turnsToMessages(turns);

      const assistantMessage = messages.find(m => m.role === 'assistant');
      expect(assistantMessage?.toolCalls).toHaveLength(1);
      expect(assistantMessage?.toolCalls?.[0]?.name).toBe('search');
    });

    it('sorts messages by timestamp', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 2000, end_timestamp: 2100},
          } as any,
          userContent: 'Second',
          assistantContent: 'Second response',
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'First',
          assistantContent: 'First response',
        }),
      ];

      const messages = turnsToMessages(turns);

      expect(messages[0]?.content).toBe('First');
      expect(messages[1]?.content).toBe('First response');
      expect(messages[2]?.content).toBe('Second');
      expect(messages[3]?.content).toBe('Second response');
    });

    it('creates assistant message for tool-call-only turns without text', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Do something',
          toolCalls: [{name: 'search', nodeId: 'tool-1', hasError: false}],
        }),
      ];

      const messages = turnsToMessages(turns);

      const assistantMessages = messages.filter(m => m.role === 'assistant');
      expect(assistantMessages).toHaveLength(1);
      expect(assistantMessages[0]?.content).toBe('');
      expect(assistantMessages[0]?.toolCalls).toHaveLength(1);
      expect(assistantMessages[0]?.toolCalls?.[0]?.name).toBe('search');
    });

    it('does not create assistant message when no content and no tool calls', () => {
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 1000, end_timestamp: 1100},
          } as any,
          userContent: 'Hello',
        }),
      ];

      const messages = turnsToMessages(turns);

      const assistantMessages = messages.filter(m => m.role === 'assistant');
      expect(assistantMessages).toHaveLength(0);
    });

    it('keeps user→assistant pairing across back-to-back turns under one second apart', () => {
      // Turns complete within ~1s of each other; user is anchored at span
      // start, assistant at span end, so pairing must hold even when turns
      // are tightly packed.
      const turns = [
        makeTurn({
          generation: {
            id: 'gen-1',
            value: {start_timestamp: 0, end_timestamp: 1.1},
          } as any,
          userContent: 'Q1',
          assistantContent: 'A1',
        }),
        makeTurn({
          generation: {
            id: 'gen-2',
            value: {start_timestamp: 1.2, end_timestamp: 1.97},
          } as any,
          userContent: 'Q2',
          assistantContent: 'A2',
        }),
        makeTurn({
          generation: {
            id: 'gen-3',
            value: {start_timestamp: 2, end_timestamp: 2.64},
          } as any,
          userContent: 'Q3',
          assistantContent: 'A3',
        }),
      ];

      const messages = turnsToMessages(turns);

      expect(messages.map(m => m.content)).toEqual(['Q1', 'A1', 'Q2', 'A2', 'Q3', 'A3']);
    });

    it('attaches reasoning to the assistant message', () => {
      const turns = [
        makeTurn({
          userContent: 'Question',
          assistantContent: 'Answer',
          reasoning: 'Let me think step by step...',
        }),
      ];

      const assistant = turnsToMessages(turns).find(m => m.role === 'assistant');
      expect(assistant?.reasoning).toBe('Let me think step by step...');
    });

    it('creates an assistant message for reasoning-only turns without content or tool calls', () => {
      const turns = [makeTurn({userContent: 'Question', reasoning: 'Thinking only...'})];

      const messages = turnsToMessages(turns);
      const assistant = messages.find(m => m.role === 'assistant');
      expect(assistant).toBeDefined();
      expect(assistant?.content).toBe('');
      expect(assistant?.reasoning).toBe('Thinking only...');
    });
  });

  describe('extractMessagesFromNodes (integration)', () => {
    it('extracts messages from a simple conversation', () => {
      const requestMessages = JSON.stringify([{role: 'user', content: 'Hello'}]);
      const node = createMockNode({
        id: 'span-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hi there',
        },
      });

      const messages = extractMessagesFromNodes([node as any]);

      expect(messages).toHaveLength(2);
      expect(messages[0]).toMatchObject({role: 'user', content: 'Hello'});
      expect(messages[1]).toMatchObject({role: 'assistant', content: 'Hi there'});
    });

    it('handles tool calls between generations', () => {
      const requestMessages = JSON.stringify([{role: 'user', content: 'Check weather'}]);

      const gen1 = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me check',
        },
      });

      const tool = createMockToolNode({
        id: 'tool-1',
        toolName: 'weather',
        startTimestamp: 1500,
      });

      const gen2 = createMockNode({
        id: 'gen-2',
        startTimestamp: 2000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'The weather is sunny',
        },
      });

      const messages = extractMessagesFromNodes([gen1, tool, gen2] as any);

      const secondAssistant = messages.find(
        m => m.role === 'assistant' && m.content === 'The weather is sunny'
      );
      expect(secondAssistant?.toolCalls).toHaveLength(1);
      expect(secondAssistant?.toolCalls?.[0]?.name).toBe('weather');
    });

    it('carries forward tool calls from spans without text', () => {
      const requestMessages = JSON.stringify([
        {role: 'user', content: 'Compare weather'},
      ]);

      // First generation with response
      const gen1 = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me check Spain',
        },
      });

      // Tool calls
      const tool1 = createMockToolNode({
        id: 'tool-1',
        toolName: 'weather',
        startTimestamp: 1500,
      });
      const tool2 = createMockToolNode({
        id: 'tool-2',
        toolName: 'weather',
        startTimestamp: 1600,
      });

      // Generation WITHOUT text response
      const gen2 = createMockNode({
        id: 'gen-2',
        startTimestamp: 2000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          // No response text
        },
      });

      // Another tool call
      const tool3 = createMockToolNode({
        id: 'tool-3',
        toolName: 'calculator',
        startTimestamp: 2500,
      });

      // Final generation with response
      const gen3 = createMockNode({
        id: 'gen-3',
        startTimestamp: 3000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here is the comparison',
        },
      });

      const messages = extractMessagesFromNodes([
        gen1,
        tool1,
        tool2,
        gen2,
        tool3,
        gen3,
      ] as any);

      // The final message should have all tool calls
      const finalAssistant = messages.find(
        m => m.role === 'assistant' && m.content === 'Here is the comparison'
      );
      expect(finalAssistant?.toolCalls).toHaveLength(3);
      expect(finalAssistant?.toolCalls?.map(t => t.name)).toEqual([
        'weather',
        'weather',
        'calculator',
      ]);
    });

    it('interleaves thinking and tool calls in a reasoning tool loop', () => {
      // Each generation reasons and requests a tool but emits no assistant text
      // until the last one. Tool calls must land on their own reasoning turn, so
      // the transcript reads thinking→tool→thinking→tool rather than all the
      // thinking rows first and every tool call dumped at the end.
      const reasoningOutput = (thought: string) =>
        JSON.stringify([
          {role: 'assistant', parts: [{type: 'reasoning', content: thought}]},
        ]);

      const gen1 = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        endTimestamp: 1100,
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: reasoningOutput('Thinking 1')},
      });
      const tool1 = createMockToolNode({
        id: 'tool-1',
        toolName: 'search',
        startTimestamp: 1200,
        endTimestamp: 1300,
      });
      const gen2 = createMockNode({
        id: 'gen-2',
        startTimestamp: 1400,
        endTimestamp: 1500,
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: reasoningOutput('Thinking 2')},
      });
      const tool2 = createMockToolNode({
        id: 'tool-2',
        toolName: 'calc',
        startTimestamp: 1600,
        endTimestamp: 1700,
      });
      const gen3 = createMockNode({
        id: 'gen-3',
        startTimestamp: 1800,
        endTimestamp: 1900,
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
            {
              role: 'assistant',
              parts: [
                {type: 'reasoning', content: 'Thinking 3'},
                {type: 'text', text: 'Done'},
              ],
            },
          ]),
        },
      });

      const messages = extractMessagesFromNodes([gen1, tool1, gen2, tool2, gen3] as any);

      const assistants = messages.filter(m => m.role === 'assistant');
      expect(
        assistants.map(m => ({
          reasoning: m.reasoning,
          tools: m.toolCalls?.map(t => t.name) ?? [],
          content: m.content,
        }))
      ).toEqual([
        {reasoning: 'Thinking 1', tools: [], content: ''},
        {reasoning: 'Thinking 2', tools: ['search'], content: ''},
        {reasoning: 'Thinking 3', tools: ['calc'], content: 'Done'},
      ]);
    });

    // Same question in two spans: collapse only for a cumulative tool loop.
    const Q = 'How is the weather in Vienna?';
    it.each([
      {
        name: 'collapses a last message replayed across a cumulative tool loop',
        input2: [
          {role: 'user', content: Q},
          {role: 'assistant', content: 'R1'},
        ],
        users: 1,
      },
      {
        name: 'keeps repeats from non-cumulative single-message inputs',
        input2: [{role: 'user', content: Q}],
        users: 2,
      },
      {
        name: 'keeps a repeat when the cumulative history gains a user message',
        input2: [
          {role: 'user', content: Q},
          {role: 'assistant', content: 'R1'},
          {role: 'user', content: Q},
        ],
        users: 2,
      },
    ])('message dedup end to end: $name', ({input2, users}) => {
      const node1 = createMockNode({
        id: 'span-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
            {role: 'user', content: Q},
          ]),
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'R1',
        },
      });
      const node2 = createMockNode({
        id: 'span-2',
        startTimestamp: 2000,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify(input2),
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'R1',
        },
      });

      const messages = extractMessagesFromNodes([node1, node2] as any);

      expect(messages.filter(m => m.role === 'user')).toHaveLength(users);
      expect(messages.filter(m => m.role === 'assistant')).toHaveLength(users);
    });

    it('keeps an assistant reply that repeats an earlier reply after another turn', () => {
      const history = [
        {role: 'user', content: 'Please send a reminder.'},
        {role: 'assistant', content: 'I will send it.'},
        {role: 'user', content: 'Has it been sent?'},
        {role: 'assistant', content: 'Not yet.'},
        {role: 'user', content: 'Please send it now.'},
        {role: 'assistant', content: 'I will send it.'},
      ];
      const nodes = [0, 2, 4].map((index, turn) =>
        createMockNode({
          id: `span-${turn}`,
          startTimestamp: (turn + 1) * 1000,
          attributes: {
            [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify(
              history.slice(0, index + 1)
            ),
            [SpanFields.GEN_AI_RESPONSE_TEXT]: history[index + 1]!.content,
          },
        })
      );

      const messages = extractMessagesFromNodes(nodes as any);

      expect(messages.filter(m => m.role === 'assistant').map(m => m.content)).toEqual([
        'I will send it.',
        'Not yet.',
        'I will send it.',
      ]);
    });

    it('keeps repeated user messages from non-cumulative inputs with a system prompt', () => {
      const sysInput = (userText: string) =>
        JSON.stringify([
          {role: 'system', content: 'You are helpful'},
          {role: 'user', content: userText},
        ]);

      const node1 = createMockNode({
        id: 'span-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: sysInput(Q),
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'R1',
        },
      });
      const node2 = createMockNode({
        id: 'span-2',
        startTimestamp: 2000,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: sysInput(Q),
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'R2',
        },
      });

      const messages = extractMessagesFromNodes([node1, node2] as any);
      expect(messages.filter(m => m.role === 'user')).toHaveLength(2);
    });

    it('returns empty array for empty input', () => {
      expect(extractMessagesFromNodes([])).toEqual([]);
    });

    it('returns empty array when no generation spans', () => {
      const tool = createMockToolNode({id: 'tool-1', toolName: 'search'});
      expect(extractMessagesFromNodes([tool as any])).toEqual([]);
    });

    it('positions an embeddings span between the turns around it by timestamp', () => {
      const requestMessages = JSON.stringify([{role: 'user', content: 'Find docs'}]);
      const gen1 = createMockNode({
        id: 'gen-1',
        startTimestamp: 1000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me search',
        },
      });
      const embedding = createMockEmbeddingNode({
        id: 'embed-1',
        input: 'find docs',
        startTimestamp: 1500,
      });
      const gen2 = createMockNode({
        id: 'gen-2',
        startTimestamp: 2000,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
          [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here is what I found',
        },
      });

      const messages = extractMessagesFromNodes([gen1, embedding, gen2] as any);

      const embeddingIndex = messages.findIndex(m => m.role === 'embedding');
      expect(messages[embeddingIndex]).toMatchObject({
        role: 'embedding',
        embeddingInput: 'find docs',
      });
      // Sits between the two assistant turns, matching its timestamp.
      expect(messages[embeddingIndex - 1]).toMatchObject({
        role: 'assistant',
        content: 'Let me search',
      });
      expect(messages[embeddingIndex + 1]?.timestamp).toBeGreaterThanOrEqual(
        messages[embeddingIndex]!.timestamp
      );
    });

    it('renders embeddings spans even with no generation spans in the conversation', () => {
      const embedding1 = createMockEmbeddingNode({
        id: 'embed-1',
        input: 'doc one',
        startTimestamp: 1000,
      });
      const embedding2 = createMockEmbeddingNode({
        id: 'embed-2',
        input: 'doc two',
        startTimestamp: 2000,
      });

      const messages = extractMessagesFromNodes([embedding2, embedding1] as any);

      expect(messages).toHaveLength(2);
      expect(messages.every(m => m.role === 'embedding')).toBe(true);
      expect(messages.map(m => m.embeddingInput)).toEqual(['doc one', 'doc two']);
    });
  });

  describe('parseAssistantContent with reasoning', () => {
    it('extracts reasoning separately from content', () => {
      const messages = JSON.stringify([
        {
          role: 'assistant',
          parts: [
            {type: 'reasoning', content: 'Let me think...'},
            {type: 'text', text: 'The answer is 42'},
          ],
        },
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      const result = parseAssistantContent(node as any);
      expect(result.content).toBe('The answer is 42');
      expect(result.reasoning).toBe('Let me think...');
    });

    it('returns null reasoning when no reasoning parts', () => {
      const messages = JSON.stringify([
        {role: 'assistant', parts: [{type: 'text', text: 'Just text'}]},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      const result = parseAssistantContent(node as any);
      expect(result.content).toBe('Just text');
      expect(result.reasoning).toBeNull();
    });

    it('returns reasoning even with no text content', () => {
      const messages = JSON.stringify([
        {
          role: 'assistant',
          parts: [
            {type: 'reasoning', content: 'Thinking only...'},
            {type: 'tool_call', toolCallId: 'tc-1', toolName: 'search', args: {}},
          ],
        },
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {[SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages},
      });
      const result = parseAssistantContent(node as any);
      expect(result.content).toBeNull();
      expect(result.reasoning).toBe('Thinking only...');
    });

    it('does not fall through to gen_ai.response.object for reasoning-only output', () => {
      const messages = JSON.stringify([
        {role: 'assistant', parts: [{type: 'reasoning', content: 'Thinking only...'}]},
      ]);
      const node = createMockNode({
        id: 'node-1',
        attributes: {
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: messages,
          [SpanFields.GEN_AI_RESPONSE_OBJECT]: JSON.stringify([
            {
              role: 'assistant',
              parts: [{type: 'reasoning', content: 'Thinking only...'}],
            },
          ]),
        },
      });
      const result = parseAssistantContent(node as any);
      expect(result.content).toBeNull();
      expect(result.reasoning).toBe('Thinking only...');
    });
  });

  describe('messagesToMarkdown', () => {
    it('formats evaluations with the evaluated text and answers', () => {
      const messages = evaluationSpansToMessages([
        createMockEvaluationNode({id: 'eval-1'}) as any,
      ]);

      expect(messagesToMarkdown(messages)).toBe(
        '### Evaluation\n\n> I cannot log in.\n\n- urgency: high (1.6)'
      );
    });

    it('formats extractions with the source and the values found', () => {
      const messages = extractionSpansToMessages([
        createMockExtractionNode({id: 'extract-1'}) as any,
      ]);

      expect(messagesToMarkdown(messages)).toBe(
        '### Extraction\n\n> Invoice INV-2291\n\n- invoice_number: INV-2291'
      );
    });

    it('formats extractions from files with the file count', () => {
      const node = createMockExtractionNode({id: 'extract-1'});
      node.attributes[SpanFields.GEN_AI_INPUT_MESSAGES] = JSON.stringify([
        {
          documents: ['[Blob substitute]'],
          images: ['[Blob substitute]', '[Blob substitute]'],
          fields: {invoice_number: {type: 'text'}},
        },
      ]);

      expect(messagesToMarkdown(extractionSpansToMessages([node as any]))).toBe(
        '### Extraction\n\nAttached files: 1 document, 2 images\n\n- invoice_number: INV-2291'
      );
    });

    it('formats user messages with email', () => {
      const result = messagesToMarkdown([
        {
          id: 'user-1',
          role: 'user',
          content: 'Hello world',
          timestamp: 1000,
          nodeId: 'n1',
          userEmail: 'dev@example.com',
        },
      ]);
      expect(result).toBe('### dev@example.com\n\nHello world');
    });

    it('formats user messages without email as User', () => {
      const result = messagesToMarkdown([
        {id: 'user-1', role: 'user', content: 'Hello', timestamp: 1000, nodeId: 'n1'},
      ]);
      expect(result).toBe('### User\n\nHello');
    });

    it('formats assistant messages with model and duration', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'Here is the answer',
          timestamp: 1000,
          nodeId: 'n1',
          modelName: 'claude-sonnet-4-20250514',
          duration: 2.5,
        },
      ]);
      expect(result).toBe('### claude-sonnet-4-20250514 — 2.5s\n\nHere is the answer');
    });

    it('formats assistant messages with agent name', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'Done',
          timestamp: 1000,
          nodeId: 'n1',
          agentName: 'My Agent',
        },
      ]);
      expect(result).toBe('### My Agent\n\nDone');
    });

    it('includes tool calls', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'I ran the tools',
          timestamp: 1000,
          nodeId: 'n1',
          toolCalls: [
            {name: 'bash', nodeId: 't1', hasError: false},
            {name: 'read', nodeId: 't2', hasError: false},
          ],
        },
      ]);
      expect(result).toContain('> Called tools: `bash`, `read`');
      expect(result).toContain('I ran the tools');
    });

    it('formats embedding messages', () => {
      const result = messagesToMarkdown([
        {
          id: 'embedding-1',
          role: 'embedding',
          content: '',
          timestamp: 1000,
          nodeId: 'n1',
          embeddingInput: 'search query',
        },
      ]);
      expect(result).toBe('### Embedding\n\n> search query');
    });

    it('formats memory messages', () => {
      const result = messagesToMarkdown([
        {
          id: 'memory-1',
          role: 'memory',
          content: '',
          timestamp: 1000,
          nodeId: 'n1',
          memory: {
            operation: 'search_memory',
            query: 'dietary preferences',
            rawRecords: undefined,
            recordCount: undefined,
            recordId: undefined,
            records: null,
            storeId: 'user-prefs',
          },
        },
      ]);
      expect(result).toBe('### Memory\n\n> search_memory: “dietary preferences”');
    });

    it('formats a full conversation with separators between messages', () => {
      const result = messagesToMarkdown([
        {
          id: 'user-1',
          role: 'user',
          content: 'What files?',
          timestamp: 1000,
          nodeId: 'n1',
          userEmail: 'dev@example.com',
        },
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'Here they are',
          timestamp: 1001,
          nodeId: 'n1',
          modelName: 'gpt-4o',
          duration: 1.2,
        },
      ]);
      expect(result).toBe(
        [
          '### dev@example.com',
          '',
          'What files?',
          '',
          '---',
          '',
          '### gpt-4o — 1.2s',
          '',
          'Here they are',
        ].join('\n')
      );
    });

    it('returns empty string for empty messages', () => {
      expect(messagesToMarkdown([])).toBe('');
    });

    it('includes reasoning as a Thinking blockquote', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'The answer is 42',
          timestamp: 1000,
          nodeId: 'n1',
          reasoning: 'Let me think step by step...',
        },
      ]);
      expect(result).toContain('> Thinking:');
      expect(result).toContain('> Let me think step by step...');
      expect(result).toContain('The answer is 42');
    });

    it('prefixes every line of multi-line reasoning with a blockquote marker', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'Done',
          timestamp: 1000,
          nodeId: 'n1',
          reasoning: 'First I check the input.\nThen I compute the result.',
        },
      ]);
      expect(result).toContain(
        '> Thinking:\n> First I check the input.\n> Then I compute the result.'
      );
    });

    it('omits the Thinking blockquote when there is no reasoning', () => {
      const result = messagesToMarkdown([
        {
          id: 'assistant-1',
          role: 'assistant',
          content: 'The answer is 42',
          timestamp: 1000,
          nodeId: 'n1',
        },
      ]);
      expect(result).not.toContain('Thinking:');
    });
  });

  describe('enrichAgentMessages', () => {
    const AGENT_INPUT = JSON.stringify([
      {role: 'user', parts: [{type: 'text', content: 'Weather in Vienna?'}]},
    ]);
    // One assistant step per generation, interleaved with a tool result.
    const AGENT_OUTPUT = JSON.stringify([
      {
        role: 'assistant',
        parts: [
          {type: 'text', content: "I'll look it up."},
          {type: 'tool_call', id: 'tc1', name: 'web_fetch'},
        ],
      },
      {role: 'tool', parts: [{type: 'tool_call_response', id: 'tc1'}]},
      {role: 'assistant', parts: [{type: 'text', content: 'Sunny, 20°C'}]},
    ]);

    function createAgentTurn(
      agentId: string,
      overrides: {input?: string; output?: string} = {}
    ) {
      const agent = createSpan({
        id: agentId,
        opType: 'agent',
        name: 'gen_ai.invoke_agent',
        startTimestamp: 1000,
        endTimestamp: 1300,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: overrides.input ?? AGENT_INPUT,
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: overrides.output ?? AGENT_OUTPUT,
        },
      });
      const gen1 = createSpan({
        id: `${agentId}-gen1`,
        opType: 'ai_client',
        parentId: agentId,
        startTimestamp: 1000,
        endTimestamp: 1100,
      });
      const tool = createSpan({
        id: `${agentId}-tool`,
        opType: 'tool',
        name: 'gen_ai.execute_tool web_fetch',
        parentId: agentId,
        startTimestamp: 1120,
        endTimestamp: 1180,
        attributes: {[SpanFields.GEN_AI_TOOL_NAME]: 'web_fetch'},
      });
      const gen2 = createSpan({
        id: `${agentId}-gen2`,
        opType: 'ai_client',
        parentId: agentId,
        startTimestamp: 1200,
        endTimestamp: 1300,
      });
      return {agent, gen1, tool, gen2};
    }

    it('renders a full transcript from generation spans that carry no messages', () => {
      const {agent, gen1, tool, gen2} = createAgentTurn('agent-1');

      const messages = extractMessagesFromNodes([agent, gen1, tool, gen2]);

      expect(messages.map(m => [m.role, m.content])).toEqual([
        ['user', 'Weather in Vienna?'],
        ['assistant', "I'll look it up."],
        ['assistant', 'Sunny, 20°C'],
      ]);
      // The web_fetch tool span attaches to the generation whose window it falls
      // in, keeping its real timeline position.
      expect(messages[1]!.toolCalls).toBeUndefined();
      expect(messages[2]!.toolCalls?.map(t => t.name)).toEqual(['web_fetch']);
      // Anchored on the real generation spans, so ordering is by their timestamps.
      expect(messages.map(m => m.nodeId)).toEqual([
        'agent-1-gen1',
        'agent-1-gen1',
        'agent-1-gen2',
      ]);
    });

    it('backfills the k-th assistant step onto the k-th generation, user onto the first', () => {
      const {agent, gen1, tool, gen2} = createAgentTurn('agent-1');

      const enriched = enrichAgentMessages([agent, gen1, tool, gen2]);
      const attrsOf = (id: string): Record<string, string> =>
        (enriched.find(n => n.id === id) as any).attributes;

      expect(attrsOf('agent-1-gen1')[SpanFields.GEN_AI_INPUT_MESSAGES]).toBe(AGENT_INPUT);
      expect(
        JSON.parse(attrsOf('agent-1-gen1')[SpanFields.GEN_AI_OUTPUT_MESSAGES]!)
      ).toEqual([JSON.parse(AGENT_OUTPUT)[0]]);
      // The second generation gets the final assistant step, and no user input
      // (so the user message is not duplicated per generation).
      expect(attrsOf('agent-1-gen2')[SpanFields.GEN_AI_INPUT_MESSAGES]).toBeUndefined();
      expect(
        JSON.parse(attrsOf('agent-1-gen2')[SpanFields.GEN_AI_OUTPUT_MESSAGES]!)
      ).toEqual([JSON.parse(AGENT_OUTPUT)[2]]);
    });

    it('leaves nodes untouched when the parent span is not an agent', () => {
      const {agent, gen1, tool, gen2} = createAgentTurn('agent-1');
      agent.attributes[SpanFields.GEN_AI_OPERATION_TYPE] = 'workflow';
      const nodes = [agent, gen1, tool, gen2];

      expect(enrichAgentMessages(nodes)).toBe(nodes);
    });

    it.each([
      ['[Filtered]', '[Filtered]'],
      ['marked [Filtered]', MARKED_FILTERED],
    ])('does not backfill from an agent whose output is %s', (_, filtered) => {
      const {agent, gen1, tool, gen2} = createAgentTurn('agent-1');
      agent.attributes[SpanFields.GEN_AI_OUTPUT_MESSAGES] = filtered;
      const nodes = [agent, gen1, tool, gen2];

      expect(enrichAgentMessages(nodes)).toBe(nodes);
    });

    it('keeps generation spans as the source when a child has its own messages', () => {
      const {agent, gen1, tool, gen2} = createAgentTurn('agent-1');
      gen1.attributes[SpanFields.GEN_AI_OUTPUT_MESSAGES] = JSON.stringify([
        {role: 'assistant', content: 'own message'},
      ]);
      const nodes = [agent, gen1, tool, gen2];

      expect(enrichAgentMessages(nodes)).toBe(nodes);
    });

    it('falls back to user-first, full-output-last when steps do not map 1:1', () => {
      // Three assistant steps but only two generation spans.
      const output = JSON.stringify([
        {role: 'assistant', parts: [{type: 'tool_call', id: 'a', name: 'web_fetch'}]},
        {role: 'assistant', parts: [{type: 'tool_call', id: 'b', name: 'web_fetch'}]},
        {role: 'assistant', parts: [{type: 'text', content: 'Final answer'}]},
      ]);
      const {agent, gen1, gen2} = createAgentTurn('agent-1', {output});

      const enriched = enrichAgentMessages([agent, gen1, gen2]);
      const attrsOf = (id: string): Record<string, string> =>
        (enriched.find(n => n.id === id) as any).attributes;

      expect(attrsOf('agent-1-gen1')[SpanFields.GEN_AI_INPUT_MESSAGES]).toBe(AGENT_INPUT);
      expect(attrsOf('agent-1-gen2')[SpanFields.GEN_AI_OUTPUT_MESSAGES]).toBe(output);
    });
  });

  describe('extractMessagesFromNodes without captured content', () => {
    const INPUT_TOKENS = {[SpanFields.GEN_AI_USAGE_INPUT_TOKENS]: 10};

    it('renders each agent span as a not-reported exchange with its tool calls', () => {
      const nodes = [
        createSpan({
          id: 'agent-a',
          opType: 'agent',
          startTimestamp: 1000,
          endTimestamp: 1500,
        }),
        createSpan({
          id: 'gen-1',
          opType: 'ai_client',
          parentId: 'agent-a',
          startTimestamp: 1000,
          endTimestamp: 1100,
          attributes: {
            ...INPUT_TOKENS,
            [SpanFields.GEN_AI_USAGE_REASONING_OUTPUT_TOKENS]: 5,
          },
        }),
        createSpan({
          id: 'tool-1',
          opType: 'tool',
          parentId: 'agent-a',
          startTimestamp: 1100,
          endTimestamp: 1200,
          attributes: {[SpanFields.GEN_AI_TOOL_NAME]: 'search'},
        }),
        // A sub-agent's generations form their own exchange inside its row.
        createSpan({
          id: 'sub-agent',
          opType: 'agent',
          parentId: 'agent-a',
          startTimestamp: 1200,
          endTimestamp: 1400,
        }),
        createSpan({
          id: 'gen-2',
          opType: 'ai_client',
          parentId: 'sub-agent',
          startTimestamp: 1200,
          endTimestamp: 1300,
          attributes: INPUT_TOKENS,
        }),
        createSpan({
          id: 'gen-3',
          opType: 'ai_client',
          parentId: 'agent-a',
          startTimestamp: 1400,
          endTimestamp: 1500,
          attributes: INPUT_TOKENS,
        }),
        createSpan({
          id: 'agent-b',
          opType: 'agent',
          startTimestamp: 2000,
          endTimestamp: 2100,
        }),
        createSpan({
          id: 'gen-4',
          opType: 'ai_client',
          parentId: 'agent-b',
          startTimestamp: 2000,
          endTimestamp: 2100,
          attributes: INPUT_TOKENS,
        }),
      ];

      const messages = extractMessagesFromNodes(nodes);

      expect(
        messages.map(m => ({
          id: m.id,
          content: m.content,
          reasoning: m.reasoning,
          tools: m.toolCalls?.map(tc => tc.name),
        }))
      ).toEqual([
        {id: 'user-gen-1', content: NOT_REPORTED, reasoning: undefined, tools: undefined},
        {id: 'assistant-gen-1', content: '', reasoning: NOT_REPORTED, tools: undefined},
        {
          id: 'assistant-gen-3',
          content: NOT_REPORTED,
          reasoning: undefined,
          tools: ['search', 'agent'],
        },
        {id: 'user-gen-4', content: NOT_REPORTED, reasoning: undefined, tools: undefined},
        {
          id: 'assistant-gen-4',
          content: NOT_REPORTED,
          reasoning: undefined,
          tools: undefined,
        },
      ]);
      const subAgent = messages
        .find(m => m.id === 'assistant-gen-3')
        ?.toolCalls?.find(call => call.nodeId === 'sub-agent') as SubAgentCall;
      expect(subAgent?.messages.map(m => [m.id, m.content])).toEqual([
        ['user-gen-2', NOT_REPORTED],
        ['assistant-gen-2', NOT_REPORTED],
      ]);
    });

    it('treats generations without an agent span as one run', () => {
      const nodes = [
        createSpan({
          id: 'gen-1',
          opType: 'ai_client',
          startTimestamp: 1000,
          endTimestamp: 1100,
          attributes: INPUT_TOKENS,
        }),
        createSpan({
          id: 'gen-2',
          opType: 'ai_client',
          startTimestamp: 1200,
          endTimestamp: 1300,
          attributes: INPUT_TOKENS,
        }),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => [m.id, m.content])).toEqual([
        ['user-gen-1', NOT_REPORTED],
        ['assistant-gen-2', NOT_REPORTED],
      ]);
    });

    it('omits the user placeholder when the generation reports no input tokens', () => {
      const nodes = [
        createSpan({id: 'gen-1', opType: 'ai_client', startTimestamp: 1000}),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => [m.id, m.content])).toEqual([
        ['assistant-gen-1', NOT_REPORTED],
      ]);
    });

    it('keeps merging empty turns when any generation captured content', () => {
      const nodes = [
        createSpan({
          id: 'gen-1',
          opType: 'ai_client',
          startTimestamp: 1000,
          endTimestamp: 1100,
          attributes: INPUT_TOKENS,
        }),
        createSpan({
          id: 'gen-2',
          opType: 'ai_client',
          startTimestamp: 1200,
          endTimestamp: 1300,
          attributes: {...INPUT_TOKENS, [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Done'},
        }),
      ];

      const messages = extractMessagesFromNodes(nodes);

      expect(messages.map(m => [m.id, m.content])).toEqual([['assistant-gen-2', 'Done']]);
    });
  });
  describe('extractMessagesFromNodes with agent hierarchy', () => {
    function agent(
      id: string,
      name: string,
      start: number,
      end: number,
      parentId?: string
    ) {
      return createSpan({
        id,
        opType: 'agent',
        parentId,
        startTimestamp: start,
        endTimestamp: end,
        attributes: {[SpanFields.GEN_AI_AGENT_NAME]: name},
      });
    }

    function tool(
      id: string,
      name: string,
      start: number,
      end: number,
      parentId: string,
      result?: string
    ) {
      return createSpan({
        id,
        opType: 'tool',
        parentId,
        startTimestamp: start,
        endTimestamp: end,
        attributes: {
          [SpanFields.GEN_AI_TOOL_NAME]: name,
          ...(result ? {'gen_ai.tool.call.result': result} : {}),
        },
      });
    }

    // `input` is a list of [role, content] pairs; a single user message by default.
    function generation(
      id: string,
      start: number,
      end: number,
      parentId: string | undefined,
      {input, output}: {input?: Array<[string, string]> | string; output?: string}
    ) {
      const messages =
        typeof input === 'string' ? [['user', input] as [string, string]] : input;
      return createSpan({
        id,
        opType: 'ai_client',
        parentId,
        startTimestamp: start,
        endTimestamp: end,
        attributes: {
          ...(messages
            ? {
                [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify(
                  messages.map(([role, content]) => ({role, content}))
                ),
              }
            : {}),
          ...(output ? {[SpanFields.GEN_AI_RESPONSE_TEXT]: output} : {}),
        },
      });
    }

    function onlyMessage(messages: ConversationMessage[], id: string) {
      const message = messages.find(m => m.id === id);
      expect(message).toBeDefined();
      return message!;
    }

    // A parent agent that calls a sub-agent through a tool, like a dashboard
    // agent running a query agent from its "Execute Sentry Data Query" tool.
    function agentAsToolNodes() {
      return [
        agent('dash', 'dashboard_generation', 0, 60),
        generation('g1', 0, 10, 'dash', {input: 'Build a dashboard'}),
        tool('t1', 'Execute Sentry Data Query', 11, 40, 'dash', 'Finalized query'),
        agent('query', 'assisted_query', 12, 39, 't1'),
        generation('q1', 12, 20, 'query', {input: 'find c2pa', output: '.'}),
        tool('qt1', 'query_api', 21, 25, 'query'),
        generation('q2', 26, 38, 'query', {
          input: [
            ['user', 'find c2pa'],
            ['assistant', '.'],
          ],
          output: 'Finalized',
        }),
        generation('g2', 41, 60, 'dash', {output: 'Here is your dashboard'}),
      ];
    }

    it('renders a sub-agent called through a tool in place of that tool call', () => {
      const messages = extractMessagesFromNodes(agentAsToolNodes());

      expect(messages.map(m => [m.id, m.content])).toEqual([
        ['user-g1', 'Build a dashboard'],
        ['assistant-g2', 'Here is your dashboard'],
      ]);
      const call = onlyMessage(messages, 'assistant-g2').toolCalls?.[0] as SubAgentCall;
      expect(call).toMatchObject({
        kind: 'subagent',
        nodeId: 'query',
        name: 'assisted_query',
        viaNodeId: 't1',
        preview: 'find c2pa',
        duration: 27,
      });
      // The task is the sub-agent's user message, and the tool's result is
      // what it returned to the parent.
      expect(
        call.messages.map(m => [m.id, m.role, m.content, m.toolCalls?.map(tc => tc.name)])
      ).toEqual([
        ['user-q1', 'user', 'find c2pa', undefined],
        ['assistant-q1', 'assistant', '.', undefined],
        ['assistant-q2', 'assistant', 'Finalized', ['query_api']],
        ['result-t1', 'assistant', 'Finalized query', undefined],
      ]);
    });

    it('keeps parallel sub-agents and their tool calls apart', () => {
      const nodes = [
        agent('dash', 'dashboard_generation', 0, 60),
        generation('g1', 0, 10, 'dash', {input: 'Compare errors and traces'}),
        tool('t1', 'Execute Sentry Data Query', 11, 40, 'dash'),
        tool('t2', 'Execute Sentry Data Query', 11, 40, 'dash'),
        agent('errors', 'assisted_query', 12, 39, 't1'),
        agent('traces', 'assisted_query', 12.5, 39, 't2'),
        generation('e1', 12, 20, 'errors', {input: 'errors', output: '.'}),
        generation('t-1', 12.5, 18, 'traces', {input: 'traces', output: '.'}),
        tool('trace-tool', 'query_api', 19, 24, 'traces'),
        tool('error-tool', 'query_api', 21, 22, 'errors'),
        generation('t-2', 25, 35, 'traces', {
          input: [
            ['user', 'traces'],
            ['assistant', '.'],
          ],
          output: 'traces done',
        }),
        generation('e2', 23, 30, 'errors', {
          input: [
            ['user', 'errors'],
            ['assistant', '.'],
          ],
          output: 'errors done',
        }),
        generation('g2', 41, 60, 'dash', {output: 'Compared'}),
      ];

      const calls = onlyMessage(extractMessagesFromNodes(nodes), 'assistant-g2')
        .toolCalls as SubAgentCall[];

      expect(calls.map(call => [call.nodeId, call.preview])).toEqual([
        ['errors', 'errors'],
        ['traces', 'traces'],
      ]);
      expect(
        calls[0]!.messages.flatMap(m => m.toolCalls ?? []).map(c => c.nodeId)
      ).toEqual(['error-tool']);
      expect(
        calls[1]!.messages.flatMap(m => m.toolCalls ?? []).map(c => c.nodeId)
      ).toEqual(['trace-tool']);
    });

    it("orders a sub-agent without a tool among the next turn's tool calls", () => {
      const nodes = [
        agent('main', 'orchestrator', 0, 50),
        generation('g1', 0, 10, 'main', {input: 'Plan a trip', output: 'Delegating'}),
        tool('search', 'search', 11, 12, 'main'),
        agent('sub', 'researcher', 13, 30, 'main'),
        generation('s1', 14, 29, 'sub', {input: 'Find flights', output: 'Found 3'}),
        tool('book', 'book', 31, 32, 'main'),
        generation('g2', 33, 40, 'main', {output: 'Booked'}),
      ];

      const messages = extractMessagesFromNodes(nodes);

      expect(messages.map(m => m.id)).toEqual([
        'user-g1',
        'assistant-g1',
        'assistant-g2',
      ]);
      const calls = onlyMessage(messages, 'assistant-g2').toolCalls!;
      expect(calls.map(call => [call.kind ?? 'tool', call.nodeId])).toEqual([
        ['tool', 'search'],
        ['subagent', 'sub'],
        ['tool', 'book'],
      ]);
      const subAgent = calls[1] as SubAgentCall;
      expect(subAgent).toMatchObject({name: 'researcher', preview: 'Find flights'});
      expect(subAgent.viaNodeId).toBeUndefined();
      expect(subAgent.messages.map(m => [m.id, m.content])).toEqual([
        ['user-s1', 'Find flights'],
        ['assistant-s1', 'Found 3'],
      ]);
    });

    it('keeps a sub-agent that no turn follows as its own row', () => {
      const nodes = [
        agent('main', 'orchestrator', 0, 40),
        generation('g1', 0, 10, 'main', {input: 'Plan a trip', output: 'Delegating'}),
        agent('sub', 'researcher', 11, 30, 'main'),
        generation('s1', 12, 29, 'sub', {input: 'Find flights', output: 'Found 3'}),
      ];

      expect(
        extractMessagesFromNodes(nodes).map(m => [m.id, m.role, m.subAgent?.name])
      ).toEqual([
        ['user-g1', 'user', undefined],
        ['assistant-g1', 'assistant', undefined],
        ['subagent-sub', 'subagent', 'researcher'],
      ]);
    });

    it('nests sub-agents of sub-agents', () => {
      const nodes = [
        ...agentAsToolNodes(),
        tool('qt2', 'lookup', 27, 37, 'query'),
        agent('deep', 'lookup_agent', 28, 36, 'qt2'),
        generation('d1', 28, 35, 'deep', {input: 'look up c2pa', output: 'c2pa'}),
      ];

      const call = onlyMessage(extractMessagesFromNodes(nodes), 'assistant-g2')
        .toolCalls?.[0] as SubAgentCall;
      const nested = call.messages.flatMap(m => m.toolCalls ?? []);

      expect(nested.map(c => [c.kind ?? 'tool', c.nodeId])).toEqual([
        ['tool', 'qt1'],
        ['subagent', 'deep'],
      ]);
    });

    it('keeps generations outside an agent turn as regular turns', () => {
      const nodes = [
        generation('pre', 0, 5, undefined, {
          input: 'Classify the query',
          output: 'dashboard',
        }),
        agent('main', 'dashboard_generation', 6, 50),
        generation('g1', 6, 10, 'main', {input: 'Build a dashboard'}),
        tool('t1', 'Summarize Results', 11, 20, 'main'),
        generation('summary', 12, 19, 't1', {input: 'Summarize', output: 'Summary'}),
        generation('g2', 21, 30, 'main', {output: 'Done'}),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => [m.id, m.content])).toEqual([
        ['user-pre', 'Classify the query'],
        ['assistant-pre', 'dashboard'],
        ['user-g1', 'Build a dashboard'],
        ['user-summary', 'Summarize'],
        ['assistant-summary', 'Summary'],
        ['assistant-g2', 'Done'],
      ]);
    });

    it('keeps generations under a non-tool span as turns of their agent', () => {
      const nodes = [
        agent('main', 'chat', 0, 20),
        createSpan({
          id: 'chain',
          opType: 'chain',
          parentId: 'main',
          startTimestamp: 0,
          endTimestamp: 20,
        }),
        generation('g1', 0, 10, 'chain', {input: 'Hi', output: 'Hello'}),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => m.id)).toEqual([
        'user-g1',
        'assistant-g1',
      ]);
    });

    it('keeps handed-off peer agents in the main flow with shared dedup', () => {
      const nodes = [
        agent('triage', 'triage', 0, 20),
        generation('a1', 0, 10, 'triage', {input: 'Refund me', output: 'Transferring'}),
        agent('billing', 'billing', 21, 40),
        generation('b1', 21, 30, 'billing', {
          input: [
            ['user', 'Refund me'],
            ['assistant', 'Transferring'],
          ],
          output: 'Refund issued',
        }),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => [m.id, m.content])).toEqual([
        ['user-a1', 'Refund me'],
        ['assistant-a1', 'Transferring'],
        ['assistant-b1', 'Refund issued'],
      ]);
    });

    it('treats agents with cyclic parent links as top-level', () => {
      const nodes = [
        agent('a', 'a', 0, 20, 'b'),
        agent('b', 'b', 0, 20, 'a'),
        generation('g1', 0, 10, 'a', {input: 'Hi', output: 'Hello'}),
      ];

      expect(extractMessagesFromNodes(nodes).map(m => m.id)).toEqual([
        'user-g1',
        'assistant-g1',
      ]);
    });

    it('finds spans and placeholders inside sub-agents', () => {
      const messages = extractMessagesFromNodes(agentAsToolNodes());
      const call = onlyMessage(messages, 'assistant-g2').toolCalls![0]!;

      expect(callContainsNode(call, 'query')).toBe(true);
      // The tool call it replaced, and spans in its own transcript.
      expect(callContainsNode(call, 't1')).toBe(true);
      expect(callContainsNode(call, 'q2')).toBe(true);
      expect(callContainsNode(call, 'qt1')).toBe(true);
      expect(callContainsNode(call, 'g1')).toBe(false);
      expect(someMessageDeep(messages, m => m.content === 'Finalized')).toBe(true);
      expect(messages.some(m => m.content === 'Finalized')).toBe(false);
    });

    it('exports sub-agents as nested sections', () => {
      const markdown = messagesToMarkdown(extractMessagesFromNodes(agentAsToolNodes()));

      expect(markdown).toContain('> ### Sub-agent: assisted_query');
      expect(markdown).toContain('> > ### User\n> > \n> > find c2pa');
      expect(markdown).toContain('> > ### assisted_query\n> > \n> > Finalized query');
      expect(markdown).not.toContain('`Execute Sentry Data Query`');
    });
  });
});

describe('parseSystemPrompt', () => {
  it('reads the system message of the input', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'system', content: 'Sort emails.'},
          {role: 'user', content: 'Hi'},
        ]),
      },
    });
    expect(parseSystemPrompt(node as any)).toBe('Sort emails.');
  });

  it('reads gen_ai.system_instructions', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_SYSTEM_INSTRUCTIONS]: JSON.stringify([
          {type: 'text', content: 'Be concise.'},
        ]),
      },
    });
    expect(parseSystemPrompt(node as any)).toBe('Be concise.');
  });

  it('returns null without a system prompt', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hi'},
        ]),
      },
    });
    expect(parseSystemPrompt(node as any)).toBeNull();
  });
});

describe('hasCapturedMessageContent', () => {
  it('is true when an LLM call captured its messages', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hi'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hello',
      },
    });
    expect(hasCapturedMessageContent(extractMessagesFromNodes([node] as any))).toBe(true);
  });

  it('is false for a transcript of placeholders', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {[SpanFields.GEN_AI_USAGE_INPUT_TOKENS]: 10},
    });
    const messages = extractMessagesFromNodes([node] as any);
    expect(messages.some(message => message.content === NOT_REPORTED)).toBe(true);
    expect(hasCapturedMessageContent(messages)).toBe(false);
  });

  it('is false without any messages', () => {
    expect(hasCapturedMessageContent([])).toBe(false);
  });

  it('is false when only embeddings were captured', () => {
    const messages = extractMessagesFromNodes([
      createMockEmbeddingNode({id: 'embed-1'}),
    ] as any);
    expect(messages.some(message => message.role === 'embedding')).toBe(true);
    expect(hasCapturedMessageContent(messages)).toBe(false);
  });

  it('is true when an LLM call captured its messages alongside embeddings', () => {
    const llmCall = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hi'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hello',
      },
    });
    const messages = extractMessagesFromNodes([
      createMockEmbeddingNode({id: 'embed-1'}),
      llmCall,
    ] as any);
    expect(hasCapturedMessageContent(messages)).toBe(true);
  });
});

describe('attachSubConversations', () => {
  function generation(id: string, start: number, end: number, output: string) {
    return createSpan({
      id,
      opType: 'ai_client',
      startTimestamp: start,
      endTimestamp: end,
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: `Question for ${id}`},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: output,
      },
    });
  }

  // A reply ends at 11.4s; the next turn's `task` tool starts the sub-conversation
  // at 11.6s, which the list reports as 11s.
  const nodes = [
    generation('g1', 0, 11.4, 'Delegating'),
    createSpan({
      id: 't1',
      opType: 'tool',
      startTimestamp: 11.5,
      endTimestamp: 40,
      attributes: {[SpanFields.GEN_AI_TOOL_NAME]: 'task'},
    }),
    generation('g2', 41, 60, 'Done'),
  ];

  function subConversation(startTimestamp: number) {
    return ConversationFixture({
      conversationId: 'child',
      flow: ['researcher'],
      startTimestamp,
      endTimestamp: startTimestamp + 2000,
      timeSpan: 2000,
      errors: 1,
    });
  }

  it('joins the turn whose tool call started it, after that tool call', () => {
    const messages = attachSubConversations(
      extractMessagesFromNodes(nodes),
      [subConversation(11_000)],
      nodes
    );

    const turns = messages.filter(message => message.role === 'assistant');
    expect(turns.map(turn => turn.toolCalls?.map(call => call.nodeId))).toEqual([
      undefined,
      ['t1', 'subconversation-child'],
    ]);
    expect(turns[1]?.toolCalls?.[1]).toMatchObject({
      kind: 'subconversation',
      name: 'researcher',
      hasError: true,
      duration: 2,
      conversation: {conversationId: 'child'},
    });
  });

  it('becomes its own message when no turn follows it', () => {
    const messages = attachSubConversations(
      extractMessagesFromNodes(nodes),
      [subConversation(70_000)],
      nodes
    );

    expect(messages.at(-1)).toMatchObject({
      id: 'subconversation-child',
      role: 'subconversation',
      subConversation: {conversation: {conversationId: 'child'}},
    });
    expect(messagesToMarkdown(messages)).toContain(
      '### Sub-conversation: researcher (child)'
    );
  });

  it('leaves the transcript alone without sub-conversations', () => {
    const messages = extractMessagesFromNodes(nodes);
    expect(attachSubConversations(messages, [], nodes)).toBe(messages);
  });
});
