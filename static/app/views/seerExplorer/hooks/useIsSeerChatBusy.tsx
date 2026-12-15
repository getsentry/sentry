import {useMutationState} from '@tanstack/react-query';

import type {ChatPrompt} from 'sentry/views/seerExplorer/chatPrompt';
import {useSeerExplorerChatState} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

export const SEND_MESSAGE_MUTATION_KEY = ['seer-explorer', 'send-message'];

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
  sentMessage: SentMessage;
}

export function useSeerChatKey(): SeerExplorerRunId {
  const {runId, newChatId} = useSeerExplorerChatState();
  return runId ?? newChatId;
}

export function useMessageInFlight(): SentMessage | undefined {
  const chatKey = useSeerChatKey();
  const sendsInFlight = useMutationState({
    filters: {mutationKey: SEND_MESSAGE_MUTATION_KEY, status: 'pending'},
    select: mutation => mutation.state.variables as SendVariables | undefined,
  });
  return sendsInFlight.findLast(send => send?.chatKey === chatKey)?.sentMessage;
}

export function useIsSeerChatBusy(): boolean {
  const {runId, chatStates} = useSeerExplorerChatState();
  const isSending = useMessageInFlight() !== undefined;
  const pollingState = runId === null ? undefined : chatStates[runId]?.polling;
  return (
    pollingState === 'polling' || pollingState === 'polling-with-backoff' || isSending
  );
}
