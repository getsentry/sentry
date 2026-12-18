import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  type Dispatch,
  type ReactNode,
} from 'react';

import {uniqueId} from 'sentry/utils/guid';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';

import {useRefreshPageOnSeerWrite} from './hooks/useRefreshPageOnSeerWrite';
import {useSeerExplorerPolling} from './hooks/useSeerExplorerPolling';
import type {ChatPrompt} from './chatPrompt';
import type {SeerExplorerRunId} from './types';
import {SeerExplorerDeepLinkParamProvider} from './utils';

export type PollingState =
  | 'polling'
  | 'polling-with-backoff'
  | 'not-polling'
  | 'timed-out';

type ChatState = {polling: PollingState};

type PendingRestart = {onSubmit: (userContext: string) => Promise<void>};

type SeerExplorerChatState = {
  /** An "Ask Seer" question waiting for the user's reply. Never persisted. */
  chatPrompt: ChatPrompt | null;
  chatStates: Record<SeerExplorerRunId, ChatState>;
  /** Text for the next composer on screen to show, unsent. Never persisted. */
  draftQuery: string | null;
  /** The new chat whose composer a link filled in, until it's sent. Never persisted. */
  linkPromptChatId: string | null;
  /**
   * Changes whenever another conversation opens. Unlike `runId`, it stays the same when the
   * unsaved chat on screen is created on the server.
   */
  newChatId: string;
  pendingRestart: PendingRestart | null;
  runId: SeerExplorerRunId | null;
};

type StoredChatState = Omit<SeerExplorerChatState, 'chatStates'>;

type ChatStateAction =
  | {payload: SeerExplorerRunId | null; type: 'set run id'; newChatId?: string}
  /** The unsaved chat on screen was created on the server; it's the same conversation. */
  | {newChatId: string; payload: SeerExplorerRunId; type: 'set created run id'}
  | {payload: ChatPrompt | null; type: 'set chat prompt'}
  /** Text from outside the chat starts a new one, unless a new chat is already showing. */
  | {payload: string | null; type: 'set draft query'; newChatId?: string}
  /** The user emptied the composer, so what they type next is their own. */
  | {type: 'clear link prompt'}
  | {payload: PendingRestart | null; type: 'set pending restart'}
  /** Puts back a prompt whose send failed, unless a newer one has taken its place. */
  | {payload: ChatPrompt; type: 'restore chat prompt'};

const RUN_ID_STORAGE_KEY = 'seer-explorer-run-id';

function readRunIdFromStorage(): SeerExplorerRunId | null {
  const raw = sessionStorageWrapper.getItem(RUN_ID_STORAGE_KEY);
  if (raw === null || raw === 'undefined') {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    return typeof parsed === 'number' || typeof parsed === 'string' ? parsed : null;
  } catch {
    return null;
  }
}

function initState(): StoredChatState {
  return {
    runId: readRunIdFromStorage(),
    newChatId: uniqueId(),
    chatPrompt: null,
    draftQuery: null,
    linkPromptChatId: null,
    pendingRestart: null,
  };
}

function chatStateReducer(
  state: StoredChatState,
  action: ChatStateAction
): StoredChatState {
  switch (action.type) {
    case 'set run id': {
      const newChatId = action.newChatId ?? state.newChatId;
      if (state.runId === action.payload) {
        return state.runId !== null || state.newChatId === newChatId
          ? state
          : {...state, newChatId};
      }
      // A pending question belongs to the conversation it was asked in.
      return {
        ...state,
        runId: action.payload,
        newChatId,
        chatPrompt: null,
        pendingRestart: null,
      };
    }
    case 'set created run id': {
      if (state.runId !== null || state.newChatId !== action.newChatId) {
        return state;
      }
      return {...state, runId: action.payload};
    }
    case 'set chat prompt': {
      if (state.chatPrompt === action.payload) {
        return state;
      }
      return {...state, chatPrompt: action.payload};
    }
    case 'set draft query': {
      if (action.payload === null) {
        return state.draftQuery === null ? state : {...state, draftQuery: null};
      }
      // Like a run switch, drop what belongs to the chat on screen. Keep a new chat's
      // id, since its first message may still be on its way to becoming a run.
      const newChatId =
        state.runId === null ? state.newChatId : (action.newChatId ?? state.newChatId);
      return {
        ...state,
        draftQuery: action.payload,
        linkPromptChatId: newChatId,
        chatPrompt: null,
        pendingRestart: null,
        runId: null,
        newChatId,
      };
    }
    case 'clear link prompt': {
      return state.linkPromptChatId === null ? state : {...state, linkPromptChatId: null};
    }
    case 'set pending restart': {
      return {...state, pendingRestart: action.payload};
    }
    case 'restore chat prompt': {
      if (state.chatPrompt !== null) {
        return state;
      }
      return {...state, chatPrompt: action.payload};
    }
    default:
      return state;
  }
}

// Exported for stories, which supply a run without the provider's sessionStorage persistence.
export const SeerExplorerChatStateContext = createContext<SeerExplorerChatState>({
  runId: null,
  newChatId: '',
  chatPrompt: null,
  chatStates: {},
  draftQuery: null,
  linkPromptChatId: null,
  pendingRestart: null,
});
export const SeerExplorerChatDispatchContext = createContext<Dispatch<ChatStateAction>>(
  () => {}
);

export function SeerExplorerChatStateProvider({children}: {children: ReactNode}) {
  const [state, dispatchToReducer] = useReducer(chatStateReducer, undefined, initState);
  const {runId} = state;
  const dispatch = useCallback(
    (action: ChatStateAction) =>
      dispatchToReducer(
        action.type === 'set run id' ||
          (action.type === 'set draft query' && action.payload !== null)
          ? {newChatId: uniqueId(), ...action}
          : action
      ),
    []
  );

  const {pollingState, apiData} = useSeerExplorerPolling({runId});
  useRefreshPageOnSeerWrite({runId, blocks: apiData?.session?.blocks});

  const value = useMemo<SeerExplorerChatState>(
    () => ({
      ...state,
      chatStates: runId === null ? {} : {[runId]: {polling: pollingState}},
    }),
    [state, runId, pollingState]
  );

  useEffect(() => {
    try {
      if (state.runId === null) {
        sessionStorageWrapper.removeItem(RUN_ID_STORAGE_KEY);
      } else {
        sessionStorageWrapper.setItem(RUN_ID_STORAGE_KEY, JSON.stringify(state.runId));
      }
    } catch {
      // Best effort
    }
  }, [state.runId]);

  return (
    <SeerExplorerChatDispatchContext.Provider value={dispatch}>
      <SeerExplorerChatStateContext.Provider value={value}>
        {/* Wraps every Explorer surface (drawer, sidebar, popped-out window), which the
            deep link listeners need to share what they've already handled. */}
        <SeerExplorerDeepLinkParamProvider>{children}</SeerExplorerDeepLinkParamProvider>
      </SeerExplorerChatStateContext.Provider>
    </SeerExplorerChatDispatchContext.Provider>
  );
}

export function useSeerExplorerChatState(): SeerExplorerChatState {
  return useContext(SeerExplorerChatStateContext);
}

export function useSeerExplorerChatDispatch(): Dispatch<ChatStateAction> {
  return useContext(SeerExplorerChatDispatchContext);
}
