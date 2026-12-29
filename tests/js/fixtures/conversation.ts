import type {Conversation} from 'sentry/views/explore/conversations/hooks/useConversations';

export function ConversationFixture(params: Partial<Conversation> = {}): Conversation {
  return {
    conversationId: 'conv-1',
    endTimestamp: 2000,
    errors: 0,
    firstInput: null,
    flow: [],
    generationDuration: 0,
    inputTokens: 0,
    lastOutput: null,
    llmCalls: 1,
    outputTokens: 0,
    projectId: 1,
    startTimestamp: 1000,
    timeSpan: 1000,
    title: null,
    toolCalls: 0,
    toolErrors: 0,
    toolNames: [],
    totalCost: null,
    totalTokens: 0,
    traceCount: 1,
    traceIds: ['trace-1'],
    user: null,
    ...params,
  };
}
