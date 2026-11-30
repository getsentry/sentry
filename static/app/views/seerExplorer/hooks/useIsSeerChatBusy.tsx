import {useMutationState} from '@tanstack/react-query';

import {useSeerExplorerChatState} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

/** Identifies chat message sends in the mutation cache, so every send in flight can be found. */
export const SEND_MESSAGE_MUTATION_KEY = ['seer-explorer', 'send-message'];

// Check every send in flight, not only the latest: after sending in one chat and then
// another, going back to the first must still show it busy.
export function useIsSendingToSeerChat(runId: SeerExplorerRunId | null): boolean {
  const runIdsWithSendInFlight = useMutationState({
    filters: {mutationKey: SEND_MESSAGE_MUTATION_KEY, status: 'pending'},
    select: mutation =>
      (mutation.state.variables as {runId: SeerExplorerRunId | null} | undefined)?.runId,
  });
  return runId !== null && runIdsWithSendInFlight.includes(runId);
}

// A poll that lands before the server saves a sent message returns the finished session
// and stops polling, so polling alone can say the chat is idle while the send is in flight.
export function useIsSeerChatBusy(runId: SeerExplorerRunId | null): boolean {
  const {chatStates} = useSeerExplorerChatState();
  const isSending = useIsSendingToSeerChat(runId);
  const pollingState = runId === null ? undefined : chatStates[runId]?.polling;
  return (
    pollingState === 'polling' || pollingState === 'polling-with-backoff' || isSending
  );
}
