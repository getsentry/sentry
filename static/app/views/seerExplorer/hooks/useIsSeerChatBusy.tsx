import {useMutationState} from '@tanstack/react-query';

import type {ChatPrompt} from 'sentry/views/seerExplorer/chatPrompt';
import {useSeerExplorerChatState} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

export const SEND_MESSAGE_MUTATION_KEY = ['seer-explorer', 'send-message'];

export const ANSWER_PROMPT_MUTATION_KEY = [...SEND_MESSAGE_MUTATION_KEY, 'answer-prompt'];

export interface SentMessage {
  chatPrompt: ChatPrompt | null;
  insertIndex: number | undefined;
  knownBlockIds: Set<string>;
  loadingPlaceholderContent: string;
  query: string;
  requestId: string;
  sentAt: string;
}

interface SendVariables {
  chatKey: SeerExplorerRunId;
  sentMessage?: SentMessage;
}

export function useSeerChatKey(): SeerExplorerRunId {
  const {runId, newChatId} = useSeerExplorerChatState();
  return runId ?? newChatId;
}

function useSendsInFlight(): SendVariables[] {
  const chatKey = useSeerChatKey();
  const sendsInFlight = useMutationState({
    filters: {mutationKey: SEND_MESSAGE_MUTATION_KEY, status: 'pending'},
    select: mutation => mutation.state.variables as SendVariables,
  });
  return sendsInFlight.filter(send => send.chatKey === chatKey);
}

export function useIsSendingToSeerChat(): boolean {
  return useSendsInFlight().length > 0;
}

export function useMessageInFlight(): SentMessage | undefined {
  return useSendsInFlight().findLast(send => send.sentMessage)?.sentMessage;
}

export function useIsSeerChatBusy(): boolean {
  const {runId, chatStates} = useSeerExplorerChatState();
  const isSending = useIsSendingToSeerChat();
  const pollingState = runId === null ? undefined : chatStates[runId]?.polling;
  return (
    pollingState === 'polling' || pollingState === 'polling-with-backoff' || isSending
  );
}
