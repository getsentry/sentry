import {skipToken} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';

type ContentPart<StructuredContent> =
  | {text: string; type: 'text'}
  | {arguments: Record<string, unknown>; id: string; name: string; type: 'tool_call'}
  | {
      outcome: 'success' | 'failed' | 'denied' | 'interrupted';
      text: string;
      toolCallId: string;
      toolName: string;
      type: 'tool_result';
      structuredContent?: StructuredContent | null;
    };

export interface HarnessMessage<StructuredContent = Record<string, unknown>> {
  content: Array<ContentPart<StructuredContent>>;
  dateCreated: string;
  id: string;
  role: 'user' | 'assistant' | 'tool';
  status: 'queued' | 'stored';
  actor?: {actorId: number | null; type: string} | null;
}

type RunErrorCode = 'limit_exceeded' | 'execution_error' | 'configuration_error';

// Seer emits the latest run's outcome while nothing has been logged since it.
export type HarnessRunFinishedEvent =
  | {id: string; type: 'run_completed'}
  | {errorCode: RunErrorCode | null; id: string; type: 'run_failed'}
  | {id: string; type: 'run_cancelled'};

export interface HarnessMessagesPage<StructuredContent = Record<string, unknown>> {
  messages: Array<HarnessMessage<StructuredContent>>;
  queuedMessages: Array<HarnessMessage<StructuredContent> | {kind: 'cancel'}>;
  events?: HarnessRunFinishedEvent[];
}

export function harnessMessagesApiOptions<StructuredContent = Record<string, unknown>>(
  orgSlug: string,
  agent: string,
  conversationId?: string,
  limit?: number
) {
  return apiOptions.as<HarnessMessagesPage<StructuredContent>>()(
    '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
    {
      path:
        orgSlug && conversationId
          ? {organizationIdOrSlug: orgSlug, agent, conversationId}
          : skipToken,
      query: limit === undefined ? undefined : {limit},
      staleTime: 0,
    }
  );
}
