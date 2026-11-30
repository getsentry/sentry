import {
  createContext,
  useContext,
  useLayoutEffect,
  useEffect,
  useReducer,
  type Dispatch,
  type ReactNode,
} from 'react';

import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';

import {useRefreshPageOnSeerWrite} from './hooks/useRefreshPageOnSeerWrite';
import {useSeerExplorerPolling} from './hooks/useSeerExplorerPolling';
import type {ChatPrompt} from './chatPrompt';
import {getContextChipKey, type ContextChip} from './contextChips';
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
  /** What "Ask Seer" entry points attached to the next message. Never persisted. */
  contextChips: ContextChip[];
  /** Bumped on each attach, so the composer takes focus even for a chip it already has. */
  contextChipsFocusKey: number;
  pendingRestart: PendingRestart | null;
  runId: SeerExplorerRunId | null;
};

type ChatStateAction =
  | {payload: {polling: PollingState; runId: SeerExplorerRunId}; type: 'set polling'}
  | {payload: SeerExplorerRunId | null; type: 'set run id'}
  /** The unsaved chat on screen was created on the server; it's the same conversation. */
  | {payload: SeerExplorerRunId; type: 'set created run id'}
  | {payload: ChatPrompt | null; type: 'set chat prompt'}
  | {payload: PendingRestart | null; type: 'set pending restart'}
  /** Puts back a prompt whose send failed, unless a newer one has taken its place. */
  | {payload: ChatPrompt; type: 'restore chat prompt'}
  | {payload: ContextChip; type: 'add context chip'}
  | {payload: string; type: 'remove context chip'}
  | {payload: ContextChip[]; type: 'set context chips'}
  /** Puts back the chips of a failed send, ahead of any attached since. */
  | {payload: ContextChip[]; type: 'restore context chips'};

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

function initState(): SeerExplorerChatState {
  return {
    runId: readRunIdFromStorage(),
    chatPrompt: null,
    chatStates: {},
    contextChips: [],
    contextChipsFocusKey: 0,
    pendingRestart: null,
  };
}

/** Adds chips, replacing one with the same key in place so it isn't listed twice. */
function mergeContextChips(
  chips: ContextChip[],
  added: readonly ContextChip[]
): ContextChip[] {
  const merged = [...chips];
  for (const chip of added) {
    const key = getContextChipKey(chip);
    const index = merged.findIndex(existing => getContextChipKey(existing) === key);
    if (index === -1) {
      merged.push(chip);
    } else {
      merged[index] = chip;
    }
  }
  return merged;
}

function chatStateReducer(
  state: SeerExplorerChatState,
  action: ChatStateAction
): SeerExplorerChatState {
  switch (action.type) {
    case 'set polling': {
      if (state.chatStates[action.payload.runId]?.polling === action.payload.polling) {
        return state;
      }
      return {
        ...state,
        chatStates: {
          ...state.chatStates,
          [action.payload.runId]: {polling: action.payload.polling},
        },
      };
    }
    case 'set run id': {
      if (state.runId === action.payload) {
        return state;
      }
      // A pending question belongs to the conversation it was asked in.
      return {...state, runId: action.payload, chatPrompt: null, pendingRestart: null};
    }
    case 'set created run id': {
      if (state.runId === action.payload) {
        return state;
      }
      // Still on the unsaved chat, so its pending question stays; otherwise the user has
      // moved on and this is an ordinary run change.
      return {
        ...state,
        runId: action.payload,
        chatPrompt: state.runId === null ? state.chatPrompt : null,
      };
    }
    case 'set chat prompt': {
      if (state.chatPrompt === action.payload) {
        return state;
      }
      return {...state, chatPrompt: action.payload};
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
    case 'add context chip': {
      return {
        ...state,
        contextChips: mergeContextChips(state.contextChips, [action.payload]),
        contextChipsFocusKey: state.contextChipsFocusKey + 1,
      };
    }
    case 'remove context chip': {
      return {
        ...state,
        contextChips: state.contextChips.filter(
          chip => getContextChipKey(chip) !== action.payload
        ),
      };
    }
    case 'set context chips': {
      if (state.contextChips.length === 0 && action.payload.length === 0) {
        return state;
      }
      return {...state, contextChips: action.payload};
    }
    case 'restore context chips': {
      return {
        ...state,
        contextChips: mergeContextChips(action.payload, state.contextChips),
      };
    }
    default:
      return state;
  }
}

// Exported for stories, which supply a run without the provider's sessionStorage persistence.
export const SeerExplorerChatStateContext = createContext<SeerExplorerChatState>({
  runId: null,
  chatPrompt: null,
  chatStates: {},
  contextChips: [],
  contextChipsFocusKey: 0,
  pendingRestart: null,
});
export const SeerExplorerChatDispatchContext = createContext<Dispatch<ChatStateAction>>(
  () => {}
);

export function SeerExplorerChatStateProvider({children}: {children: ReactNode}) {
  const [state, dispatch] = useReducer(chatStateReducer, undefined, initState);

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
      <SeerExplorerChatStateContext.Provider value={state}>
        <SeerExplorerChatStatePolling runId={state.runId} dispatch={dispatch}>
          {/* Wraps every Explorer surface (drawer, sidebar, popped-out window), which the
              deep link listeners need to share what they've already handled. */}
          <SeerExplorerDeepLinkParamProvider>
            {children}
          </SeerExplorerDeepLinkParamProvider>
        </SeerExplorerChatStatePolling>
      </SeerExplorerChatStateContext.Provider>
    </SeerExplorerChatDispatchContext.Provider>
  );
}

function SeerExplorerChatStatePolling({
  children,
  runId,
  dispatch,
}: {
  children: ReactNode;
  dispatch: Dispatch<ChatStateAction>;
  runId: SeerExplorerRunId | null;
}) {
  const {pollingState, apiData} = useSeerExplorerPolling({runId});
  useRefreshPageOnSeerWrite({runId, blocks: apiData?.session?.blocks});

  useLayoutEffect(() => {
    if (runId === null) {
      return;
    }
    dispatch({type: 'set polling', payload: {runId, polling: pollingState}});
  }, [dispatch, runId, pollingState]);

  return children;
}

export function useSeerExplorerChatState(): SeerExplorerChatState {
  return useContext(SeerExplorerChatStateContext);
}

export function useSeerExplorerChatDispatch(): Dispatch<ChatStateAction> {
  return useContext(SeerExplorerChatDispatchContext);
}
