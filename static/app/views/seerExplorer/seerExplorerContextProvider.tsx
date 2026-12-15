import {useCallback, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';

import {useHotkeys} from '@sentry/scraps/hotkey';
import {useModal} from '@sentry/scraps/modal';
import {
  PictureInPicturePortal,
  usePictureInPicture,
} from '@sentry/scraps/pictureInPicture';

import {
  AutofixChatProvider,
  type SendMessageOptions,
} from 'sentry/components/seer/autofixChatContext';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getDateFromTimestampAssumeUtc} from 'sentry/utils/dates';
import {useIsSeerExplorerSidebarEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSessionStorage} from 'sentry/utils/useSessionStorage';

import {ExplorerDrawerContent} from './components/drawer/explorerDrawerContent';
import {
  type OpenSeerExplorerDrawerOptions,
  useSeerExplorerDrawer,
} from './components/drawer/useSeerExplorerDrawer';
import {SeerExplorerContent} from './components/seerExplorerContent';
import {SeerExplorerErrorBoundary} from './components/seerExplorerErrorBoundary';
import {setSeerExplorerAutoOpenDismissed} from './hooks/useAutoOpenSeerExplorer';
import {useSeerExplorerPolling} from './hooks/useSeerExplorerPolling';
import {serializeChatPromptContext} from './chatPrompt';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from './seerExplorerChatStateContext';
import type {SeerExplorerRunId, SeerExplorerSidebarPosition} from './types';
import {
  SeerExplorerContext,
  type SeerExplorerContextValue,
} from './useSeerExplorerContext';
import {
  getSeerExplorerAnalyticsBrowserSize,
  usePageReferrer,
  usePageRouteString,
  useRemoveSeerExplorerRunIdParam,
  useSeerExplorerDeepLink,
  useSyncSeerExplorerRunIdToUrl,
} from './utils';

// Set while the sidebar is open only because a page auto-opened it and the user
// hasn't touched it since. Such a panel closes again once the user moves to a
// page that doesn't auto-open it. Kept in sessionStorage next to the open state,
// so a reload doesn't turn an untouched auto-opened panel into a kept one.
const UNTOUCHED_AUTO_OPEN_KEY = 'seer-explorer-sidebar-untouched-auto-open';

function isUntouchedAutoOpen() {
  return sessionStorageWrapper.getItem(UNTOUCHED_AUTO_OPEN_KEY) === 'true';
}

function setUntouchedAutoOpen(untouched: boolean) {
  try {
    if (untouched) {
      sessionStorageWrapper.setItem(UNTOUCHED_AUTO_OPEN_KEY, 'true');
    } else {
      sessionStorageWrapper.removeItem(UNTOUCHED_AUTO_OPEN_KEY);
    }
  } catch {
    // Best effort: without storage the panel just stays open on other pages.
  }
}

export function SeerExplorerContextProvider({children}: {children: ReactNode}) {
  const {runId, chatStates} = useSeerExplorerChatState();
  const dispatch = useSeerExplorerChatDispatch();
  const [lastViewedAt, setLastViewedAt] = useState<number>(() => Date.now());

  const isSidebarMode = useIsSeerExplorerSidebarEnabled();

  const {
    openSeerExplorerDrawer,
    closeSeerExplorerDrawer,
    toggleSeerExplorerDrawer,
    isOpen: isDrawerOpen,
  } = useSeerExplorerDrawer({onClose: () => setLastViewedAt(Date.now())});

  // Sidebar (split-panel) state. Open state lives in sessionStorage, like the
  // run id, so a reload keeps the same chat open while new tabs start closed.
  const [isSidebarOpen, setIsSidebarOpen] = useSessionStorage(
    'seer-explorer-sidebar-open',
    false
  );
  const isSidebarOpenRef = useRef(isSidebarOpen);
  useEffect(() => {
    isSidebarOpenRef.current = isSidebarOpen;
  }, [isSidebarOpen]);
  // Query forwarded from the command palette to auto-submit into the persistent
  // sidebar content (mirrors the drawer's `initialQuery` prop). The nonce bumps
  // on each forward so the content resubmits a re-forwarded query even though it
  // stays mounted (the drawer gets this for free by remounting per open).
  const [sidebarAppendInitialQuery, setSidebarAppendInitialQuery] = useState(false);
  const [sidebarInitialQuery, setSidebarInitialQuery] = useState<string | undefined>(
    undefined
  );
  const [sidebarKey, setSidebarKey] = useState(0);
  const [sidebarAutoFocus, setSidebarAutoFocus] = useState(true);
  const [sidebarPosition, setSidebarPositionState] =
    useLocalStorageState<SeerExplorerSidebarPosition>(
      'seer-explorer-sidebar-position',
      'auto'
    );
  // Attached by `SeerExplorerSidebarLayout` to its measuring container so the
  // popped-out size sync can read the available width/height.
  const sidebarContainerRef = useRef<HTMLDivElement>(null);

  const isOpen = isSidebarMode ? isSidebarOpen : isDrawerOpen;

  const organization = useOrganization({allowNull: true});
  const {getPageReferrer} = usePageReferrer();

  const setSidebarPosition = useCallback(
    (position: SeerExplorerSidebarPosition) => {
      setSidebarPositionState(position);
      trackAnalytics('seer.explorer.sidebar.position_changed', {
        organization,
        position,
        ...getSeerExplorerAnalyticsBrowserSize(),
      });
    },
    [organization, setSidebarPositionState]
  );

  const {pipWindow, closePipWindow} = usePictureInPicture();
  const isPoppedOut = pipWindow !== null;

  const autoOpenPageCountRef = useRef(0);

  const openSidebar = useCallback(
    ({autoFocus = true, referrer}: {autoFocus?: boolean; referrer?: string} = {}) => {
      setUntouchedAutoOpen(false);
      setIsSidebarOpen(true);
      setSidebarAutoFocus(autoFocus);
      setSeerExplorerAutoOpenDismissed(false);
      trackAnalytics('seer.explorer.global_panel.opened', {
        referrer: referrer ?? getPageReferrer(),
        organization,
        isDrawer: false,
      });
    },
    [getPageReferrer, organization, setIsSidebarOpen]
  );

  // Re-open the active surface (sidebar or drawer) whenever the PiP window closes
  // (native controls, dock button, or programmatically) — unless a full close
  // was requested via `closeSeerExplorer`. Entering/leaving PiP is tracked as a
  // position change (`pip` on enter, restored dock preference on leave).
  const suppressRedockRef = useRef(false);
  const isRedockingRef = useRef(false);
  const wasPoppedOutRef = useRef(false);
  useEffect(() => {
    const wasPoppedOut = wasPoppedOutRef.current;
    wasPoppedOutRef.current = isPoppedOut;

    if (wasPoppedOut === isPoppedOut) {
      return;
    }

    trackAnalytics('seer.explorer.sidebar.position_changed', {
      organization,
      position: isPoppedOut ? 'pip' : sidebarPosition,
      ...getSeerExplorerAnalyticsBrowserSize(),
    });

    if (wasPoppedOut && !isPoppedOut) {
      if (suppressRedockRef.current) {
        suppressRedockRef.current = false;
        return;
      }
      isRedockingRef.current = true;
      if (isSidebarMode) {
        // Redocking reacts to the PiP window closing, an external event.
        // oxlint-disable-next-line react/set-state-in-effect
        openSidebar();
      } else {
        openSeerExplorerDrawer();
      }
    }
  }, [
    isPoppedOut,
    isSidebarMode,
    openSidebar,
    openSeerExplorerDrawer,
    organization,
    sidebarPosition,
  ]);

  // Closing the Explorer drops `explorerRunId`, so the URL stops linking to a chat that
  // isn't showing. Redocking from the popped-out window leaves nothing open for one render
  // before the surface reopens; that isn't a close. Must run after the redock effect above,
  // which flags it.
  const wasVisibleRef = useRef(false);
  const removeRunIdParam = useRemoveSeerExplorerRunIdParam();
  useEffect(() => {
    const isVisible = isOpen || isPoppedOut;
    const wasVisible = wasVisibleRef.current;
    wasVisibleRef.current = isVisible;

    const isRedocking = isRedockingRef.current;
    isRedockingRef.current = false;

    if (wasVisible && !isVisible && !isRedocking) {
      removeRunIdParam();
      // An unanswered "Ask Seer" question doesn't outlive the panel it was shown in.
      dispatch({type: 'set chat prompt', payload: null});
      dispatch({type: 'set pending restart', payload: null});
    }
  }, [isOpen, isPoppedOut, removeRunIdParam, dispatch]);

  const openSeerExplorer = useCallback(
    (drawerOptions?: OpenSeerExplorerDrawerOptions) => {
      setUntouchedAutoOpen(false);
      // Join the conversation on screen; with Explorer closed, the last run may be
      // unrelated, so start a new chat. Shared chat state reaches the popped-out window.
      if (drawerOptions?.chatPrompt) {
        if (!isOpen && !isPoppedOut) {
          dispatch({type: 'set run id', payload: null});
        }
        dispatch({type: 'set chat prompt', payload: drawerOptions.chatPrompt});
      }
      if (pipWindow) {
        pipWindow.focus();
        return;
      }
      if (isSidebarMode) {
        // Mirror `useSeerExplorerDrawer`'s option handling so deep links
        // (runId), the command palette (initialQuery), and session switching
        // behave the same in sidebar mode as in the drawer.
        const {runId: openRunId, initialQuery, appendToOpenRun} = drawerOptions ?? {};
        if (initialQuery) {
          // A forwarded query starts a fresh session unless the caller asked to
          // add to the open run. Bump the nonce either way so re-forwarding the
          // same query submits again.
          if (!appendToOpenRun) {
            dispatch({type: 'set run id', payload: null});
          }
          setSidebarKey(n => n + 1);
        } else if (isSidebarOpenRef.current) {
          return;
        } else if (openRunId !== undefined) {
          dispatch({type: 'set run id', payload: openRunId});
        }
        setSidebarInitialQuery(initialQuery);
        setSidebarAppendInitialQuery(!!appendToOpenRun);
        openSidebar();
        return;
      }
      openSeerExplorerDrawer(drawerOptions);
    },
    [
      pipWindow,
      isSidebarMode,
      isOpen,
      isPoppedOut,
      dispatch,
      openSidebar,
      openSeerExplorerDrawer,
    ]
  );

  const autoOpenSeerExplorer = useCallback(
    ({referrer}: {referrer: string}) => {
      if (!isSidebarMode || isSidebarOpenRef.current || pipWindow) {
        return;
      }
      // The page's own effects run before the provider's referrer ref catches up
      // with a client-side navigation, so the page passes its route explicitly.
      openSidebar({autoFocus: false, referrer});
      setUntouchedAutoOpen(true);
    },
    [isSidebarMode, pipWindow, openSidebar]
  );

  const registerAutoOpenPage = useCallback(() => {
    autoOpenPageCountRef.current += 1;
    return () => {
      autoOpenPageCountRef.current -= 1;
    };
  }, []);

  const markSidebarInteracted = useCallback(() => {
    setUntouchedAutoOpen(false);
  }, []);

  const openChatPrompt = useCallback(
    ({prompt, context}: {prompt: string; context?: unknown}) => {
      openSeerExplorer({
        chatPrompt: {text: prompt, context: serializeChatPromptContext(context)},
      });
    },
    [openSeerExplorer]
  );

  // Outside the chat, "post a message" means opening the Explorer on it;
  // `SeerExplorerContent` shadows this provider for callers inside the chat.
  // While popped out, `openSeerExplorer` can only focus the window and the
  // message would be lost, so the provider withholds it and callers disable.
  const openChatWithMessage = useCallback(
    (query: string, options?: SendMessageOptions) => {
      // Append by default so the caller keeps the context the run has built up.
      openSeerExplorer({initialQuery: query, appendToOpenRun: !options?.newChat});
    },
    [openSeerExplorer]
  );

  const hideSidebar = useCallback(() => {
    setUntouchedAutoOpen(false);
    setIsSidebarOpen(false);
    // Tie the forwarded query to a single open lifecycle so a remount on
    // reopen (toggle / re-dock) doesn't auto-submit it again.
    setSidebarInitialQuery(undefined);
    setSidebarAppendInitialQuery(false);
    setLastViewedAt(Date.now());
  }, [setIsSidebarOpen]);

  // Runs after the pages' own effects, so the next page has registered by now
  // if it auto-opens too. Hiding isn't a dismissal: the next auto-open page
  // still opens the panel.
  const routeString = usePageRouteString();
  const lastRouteStringRef = useRef(routeString);
  useEffect(() => {
    if (lastRouteStringRef.current === routeString) {
      return;
    }
    lastRouteStringRef.current = routeString;
    if (isUntouchedAutoOpen() && autoOpenPageCountRef.current === 0) {
      hideSidebar();
    }
  }, [routeString, hideSidebar]);

  const closeSeerExplorer = useCallback(() => {
    if (pipWindow) {
      suppressRedockRef.current = true;
      closePipWindow();
      return;
    }
    if (isSidebarMode) {
      hideSidebar();
      setSeerExplorerAutoOpenDismissed(true);
      return;
    }
    closeSeerExplorerDrawer();
  }, [pipWindow, isSidebarMode, closePipWindow, hideSidebar, closeSeerExplorerDrawer]);

  const toggleSeerExplorer = useCallback(() => {
    if (pipWindow) {
      // Re-dock back into the active surface.
      closePipWindow();
      return;
    }
    if (isSidebarMode) {
      if (isSidebarOpen) {
        setLastViewedAt(Date.now());
        // Drop any forwarded query on close so reopening via toggle (which
        // forwards none) doesn't auto-submit a stale value.
        setSidebarInitialQuery(undefined);
        setSidebarAppendInitialQuery(false);
        setIsSidebarOpen(false);
        setSeerExplorerAutoOpenDismissed(true);
      } else {
        openSidebar();
      }
      return;
    }
    toggleSeerExplorerDrawer();
  }, [
    pipWindow,
    isSidebarMode,
    isSidebarOpen,
    closePipWindow,
    setIsSidebarOpen,
    openSidebar,
    toggleSeerExplorerDrawer,
  ]);

  const {apiData} = useSeerExplorerPolling({runId});
  const blocks = apiData?.session?.blocks;

  const pollingState = runId === null ? undefined : chatStates[runId]?.polling;
  const isPolling = pollingState === 'polling' || pollingState === 'polling-with-backoff';

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setLastViewedAt(Date.now());
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [runId]);

  const [isWindowVisible, setIsWindowVisible] = useState(
    () => document.visibilityState === 'visible'
  );
  useEffect(() => {
    const handler = () => {
      const visible = document.visibilityState === 'visible';
      setIsWindowVisible(visible);
      if (!visible) {
        setLastViewedAt(Date.now());
      }
    };
    document.addEventListener('visibilitychange', handler);
    return () => document.removeEventListener('visibilitychange', handler);
  }, []);

  const unreadCount = useMemo(() => {
    if (
      !blocks?.length ||
      runId === null ||
      ((isOpen || isPoppedOut) && isWindowVisible)
    ) {
      return 0;
    }
    return blocks.filter(block => {
      if (block.message.role === 'user' || block.loading) {
        return false;
      }
      const ts = getDateFromTimestampAssumeUtc(block.timestamp)?.getTime();
      return ts !== null && ts !== undefined && ts > lastViewedAt;
    }).length;
  }, [blocks, isOpen, isPoppedOut, isWindowVisible, lastViewedAt, runId]);

  // Gates `thinking` / `done-thinking`: otherwise an initial fetch of a stale
  // runId from sessionStorage flashes polling state before the user engages.
  const [hasEverOpened, setHasEverOpened] = useState(false);
  useEffect(() => {
    if (isOpen || isPoppedOut) {
      // oxlint-disable-next-line react/set-state-in-effect
      setHasEverOpened(true);
    }
  }, [isOpen, isPoppedOut]);

  // Sticky flag: session transitioned from polling → not-polling while the user
  // wasn't viewing it (drawer closed and not popped out). Cleared when the user
  // views the result (drawer open or popped out) or when there's no active
  // session.
  const [isDoneThinking, setIsDoneThinking] = useState(false);
  const wasPollingRef = useRef(false);

  useEffect(() => {
    const wasPolling = wasPollingRef.current;
    wasPollingRef.current = isPolling;
    if (
      hasEverOpened &&
      wasPolling &&
      !isPolling &&
      !isOpen &&
      !isPoppedOut &&
      runId !== null
    ) {
      setIsDoneThinking(true);
    }
  }, [isPolling, isOpen, isPoppedOut, runId, hasEverOpened]);

  useEffect(() => {
    if (isOpen || isPoppedOut || runId === null) {
      // oxlint-disable-next-line react/set-state-in-effect
      setIsDoneThinking(false);
    }
  }, [isOpen, isPoppedOut, runId]);

  const sessionState = hasEverOpened
    ? isDoneThinking
      ? 'done-thinking'
      : isPolling
        ? 'thinking'
        : 'inactive'
    : 'inactive';

  const contextValue = useMemo<SeerExplorerContextValue>(
    () => ({
      autoOpenSeerExplorer,
      isOpen,
      markSidebarInteracted,
      openChatPrompt,
      openSeerExplorer,
      closeSeerExplorer,
      hideSidebar,
      registerAutoOpenPage,
      toggleSeerExplorer,
      sessionState,
      sidebarContainerRef,
      sidebarAppendInitialQuery,
      sidebarAutoFocus,
      sidebarInitialQuery,
      sidebarKey,
      sidebarPosition,
      setSidebarPosition,
      unreadCount,
    }),
    [
      autoOpenSeerExplorer,
      isOpen,
      markSidebarInteracted,
      openChatPrompt,
      openSeerExplorer,
      closeSeerExplorer,
      hideSidebar,
      registerAutoOpenPage,
      toggleSeerExplorer,
      sessionState,
      sidebarAppendInitialQuery,
      sidebarAutoFocus,
      sidebarInitialQuery,
      sidebarKey,
      sidebarPosition,
      setSidebarPosition,
      unreadCount,
    ]
  );

  const {visible: isModalOpen} = useModal();

  // Deep link effect while Seer isn't already showing (the drawer content
  // handles deep links itself when open or popped out).
  const deepLinkCallback = useCallback(
    (_runId: SeerExplorerRunId) => openSeerExplorer({runId: _runId}),
    [openSeerExplorer]
  );

  useSeerExplorerDeepLink({callback: deepLinkCallback, enabled: !isOpen && !isPoppedOut});

  // Links opened with `explorerRunId` keep it in the URL and follow session switches.
  useSyncSeerExplorerRunIdToUrl(runId);

  // Keep the layout alternatives: with Cmd held, browsers may report the base key.
  useHotkeys(
    isModalOpen
      ? []
      : (
          [
            'Mod+/', // QWERTY (US, UK, most CJK, RTL scripts)
            'Mod+.', // macOS-friendly alternative
            'Mod+Shift+7', // QWERTZ (German, Austrian, Swiss): / === Shift+7
            'Mod+Shift+.', // AZERTY (French, Belgian): / === Shift+.
            'Mod+Shift+-', // QWERTY Latin variants (Spanish, Italian, Portuguese): / === Shift+-
          ] as const
        ).map(hotkey => ({
          hotkey,
          callback: toggleSeerExplorer,
          options: {ignoreInputs: false},
        }))
  );

  return (
    <SeerExplorerContext.Provider value={contextValue}>
      <AutofixChatProvider sendMessage={isPoppedOut ? undefined : openChatWithMessage}>
        {children}
        {pipWindow && (
          <PictureInPicturePortal pipWindow={pipWindow}>
            <SeerExplorerErrorBoundary>
              {/* Pop out the content of whichever surface is active: the decoupled
                sidebar content when Seer Explorer is enabled (there is no drawer
                then), or the drawer content otherwise. */}
              {isSidebarMode ? (
                <SeerExplorerContent
                  key={sidebarKey}
                  getPageReferrer={getPageReferrer}
                  initialQuery={sidebarInitialQuery}
                  appendInitialQuery={sidebarAppendInitialQuery}
                  onClose={closeSeerExplorer}
                  sidebarPosition={sidebarPosition}
                  onSidebarPositionChange={setSidebarPosition}
                />
              ) : (
                <ExplorerDrawerContent getPageReferrer={getPageReferrer} />
              )}
            </SeerExplorerErrorBoundary>
          </PictureInPicturePortal>
        )}
      </AutofixChatProvider>
    </SeerExplorerContext.Provider>
  );
}
