import {useCallback, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {useMatches} from 'react-router';
import {useTheme} from '@emotion/react';

import {useHotkeys} from '@sentry/scraps/hotkey';
import {useModal} from '@sentry/scraps/modal';
import {
  PictureInPicturePortal,
  usePictureInPicture,
} from '@sentry/scraps/pictureInPicture';
import {useMedia} from '@sentry/scraps/useMedia';

import {
  AutofixChatProvider,
  type SendMessageOptions,
} from 'sentry/components/seer/autofixChatContext';
import type {SeerExplorerChatReferrer} from 'sentry/types/seerExplorer';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getDateFromTimestampAssumeUtc} from 'sentry/utils/dates';
import {useIsSeerExplorerSidebarEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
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
import {useIsSeerChatBusy} from './hooks/useIsSeerChatBusy';
import {useSeerExplorerPolling} from './hooks/useSeerExplorerPolling';
import {AUTO_OPEN_DISMISSED_KEY, routeAutoOpensSeerExplorer} from './autoOpen';
import {serializeChatPromptContext} from './chatPrompt';
import {useSeerExplorerPromptDeepLink} from './promptDeepLink';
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
  useRemoveSeerExplorerRunIdParam,
  useSeerExplorerDeepLink,
  useSyncSeerExplorerRunIdToUrl,
} from './utils';

export function SeerExplorerContextProvider({children}: {children: ReactNode}) {
  const {runId} = useSeerExplorerChatState();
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
  const [sidebarInitialQueryReferrer, setSidebarInitialQueryReferrer] = useState<
    SeerExplorerChatReferrer | undefined
  >(undefined);
  const [sidebarKey, setSidebarKey] = useState(0);
  const [sidebarPosition, setSidebarPositionState] =
    useLocalStorageState<SeerExplorerSidebarPosition>(
      'seer-explorer-sidebar-position',
      'auto'
    );
  // Attached by `SeerExplorerSidebarLayout` to its measuring container so the
  // popped-out size sync can read the available width/height.
  const sidebarContainerRef = useRef<HTMLDivElement>(null);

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

  // Routes marked with `SEER_AUTO_OPEN_HANDLE` show the sidebar without storing
  // it as open. Deriving it from the route match means leaving the route hides
  // the panel again, and a route still loading its code already counts.
  // Using the panel stores it as open, see `markSidebarUsed`.
  const theme = useTheme();
  const routeAutoOpens = routeAutoOpensSeerExplorer(useMatches());
  // Below `lg` the panel docks to the bottom or crowds the page.
  // oxlint-disable-next-line @sentry/scraps/prefer-container-responsive-props
  const isWideViewport = useMedia(`(min-width: ${theme.breakpoints.lg})`);
  // Remembers whether the user last closed or opened the sidebar, so a closed
  // panel stays closed on every page until the user opens it again.
  const [isAutoOpenDismissed, setAutoOpenDismissed] = useLocalStorageState(
    AUTO_OPEN_DISMISSED_KEY,
    false
  );
  const isSidebarAutoOpen =
    isSidebarMode &&
    !isSidebarOpen &&
    routeAutoOpens &&
    isWideViewport &&
    !isPoppedOut &&
    !isAutoOpenDismissed &&
    !!organization?.features.includes('seer-explorer-auto-open');

  const isOpen = isSidebarMode ? isSidebarOpen || isSidebarAutoOpen : isDrawerOpen;

  const wasSidebarAutoOpenRef = useRef(false);
  useEffect(() => {
    if (isSidebarAutoOpen && !wasSidebarAutoOpenRef.current) {
      trackAnalytics('seer.explorer.global_panel.opened', {
        referrer: getPageReferrer(),
        organization,
        isDrawer: false,
      });
      trackAnalytics('seer.explorer.global_panel.auto_opened', {organization});
    }
    wasSidebarAutoOpenRef.current = isSidebarAutoOpen;
  }, [isSidebarAutoOpen, getPageReferrer, organization]);

  const openSidebar = useCallback(() => {
    setIsSidebarOpen(true);
    setAutoOpenDismissed(false);
    trackAnalytics('seer.explorer.global_panel.opened', {
      referrer: getPageReferrer(),
      organization,
      isDrawer: false,
    });
  }, [getPageReferrer, organization, setIsSidebarOpen, setAutoOpenDismissed]);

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
    // The other window starts with an empty composer, since a new chat's draft isn't saved.
    dispatch({type: 'clear link prompt'});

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
        openSidebar();
      } else {
        openSeerExplorerDrawer();
      }
    }
  }, [
    dispatch,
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
      // An unanswered "Ask Seer" question doesn't outlive the panel it was shown in. Nor
      // does an unsent link prompt, whose composer text is gone after a close.
      dispatch({type: 'set chat prompt', payload: null});
      dispatch({type: 'set pending restart', payload: null});
      dispatch({type: 'clear link prompt'});
    }
  }, [isOpen, isPoppedOut, removeRunIdParam, dispatch]);

  const openSeerExplorer = useCallback(
    (drawerOptions?: OpenSeerExplorerDrawerOptions) => {
      // Join the conversation on screen; with Explorer closed, the last run may be
      // unrelated, so start a new chat. Shared chat state reaches the popped-out window.
      if (drawerOptions?.chatPrompt) {
        if (!isOpen && !isPoppedOut) {
          dispatch({type: 'set run id', payload: null});
        }
        dispatch({type: 'set chat prompt', payload: drawerOptions.chatPrompt});
      }
      if (drawerOptions?.draftQuery) {
        dispatch({type: 'set draft query', payload: drawerOptions.draftQuery});
      }
      if (pipWindow) {
        pipWindow.focus();
        return;
      }
      if (isSidebarMode) {
        // Mirror `useSeerExplorerDrawer`'s option handling so deep links
        // (runId), the command palette (initialQuery), and session switching
        // behave the same in sidebar mode as in the drawer.
        const {
          runId: openRunId,
          initialQuery,
          initialQueryReferrer,
          appendToOpenRun,
        } = drawerOptions ?? {};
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
        setSidebarInitialQueryReferrer(initialQueryReferrer);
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

  // Using an auto-opened panel turns it into one the user opened, so it stays
  // open on routes that don't auto-open it.
  const markSidebarUsed = useCallback(() => {
    setIsSidebarOpen(true);
  }, [setIsSidebarOpen]);

  const openChatPrompt = useCallback(
    ({
      prompt,
      context,
      referrer,
    }: {
      prompt: string;
      referrer: SeerExplorerChatReferrer;
      context?: unknown;
    }) => {
      openSeerExplorer({
        chatPrompt: {
          text: prompt,
          context: serializeChatPromptContext(context),
          referrer,
        },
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
      openSeerExplorer({
        initialQuery: query,
        initialQueryReferrer: 'autofix',
        appendToOpenRun: !options?.newChat,
      });
    },
    [openSeerExplorer]
  );

  const hideSidebar = useCallback(() => {
    setIsSidebarOpen(false);
    // Tie the forwarded query to a single open lifecycle so a remount on
    // reopen (toggle / re-dock) doesn't auto-submit it again.
    setSidebarInitialQuery(undefined);
    setSidebarAppendInitialQuery(false);
    setLastViewedAt(Date.now());
  }, [setIsSidebarOpen]);

  const closeSeerExplorer = useCallback(() => {
    if (pipWindow) {
      suppressRedockRef.current = true;
      closePipWindow();
      return;
    }
    if (isSidebarMode) {
      hideSidebar();
      setAutoOpenDismissed(true);
      return;
    }
    closeSeerExplorerDrawer();
  }, [
    pipWindow,
    isSidebarMode,
    closePipWindow,
    hideSidebar,
    setAutoOpenDismissed,
    closeSeerExplorerDrawer,
  ]);

  const toggleSeerExplorer = useCallback(() => {
    if (pipWindow) {
      // Re-dock back into the active surface.
      closePipWindow();
      return;
    }
    if (isSidebarMode) {
      if (isOpen) {
        setLastViewedAt(Date.now());
        // Drop any forwarded query on close so reopening via toggle (which
        // forwards none) doesn't auto-submit a stale value.
        setSidebarInitialQuery(undefined);
        setSidebarAppendInitialQuery(false);
        setIsSidebarOpen(false);
        setAutoOpenDismissed(true);
      } else {
        openSidebar();
      }
      return;
    }
    toggleSeerExplorerDrawer();
  }, [
    pipWindow,
    isSidebarMode,
    isOpen,
    closePipWindow,
    setIsSidebarOpen,
    setAutoOpenDismissed,
    openSidebar,
    toggleSeerExplorerDrawer,
  ]);

  const {apiData} = useSeerExplorerPolling({runId});
  const blocks = apiData?.session?.blocks;

  const isBusy = useIsSeerChatBusy();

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
  const wasBusyRef = useRef(false);

  useEffect(() => {
    const wasBusy = wasBusyRef.current;
    wasBusyRef.current = isBusy;
    if (
      hasEverOpened &&
      wasBusy &&
      !isBusy &&
      !isOpen &&
      !isPoppedOut &&
      runId !== null
    ) {
      setIsDoneThinking(true);
    }
  }, [isBusy, isOpen, isPoppedOut, runId, hasEverOpened]);

  useEffect(() => {
    if (isOpen || isPoppedOut || runId === null) {
      // oxlint-disable-next-line react/set-state-in-effect
      setIsDoneThinking(false);
    }
  }, [isOpen, isPoppedOut, runId]);

  const sessionState = hasEverOpened
    ? isDoneThinking
      ? 'done-thinking'
      : isBusy
        ? 'thinking'
        : 'inactive'
    : 'inactive';

  const contextValue = useMemo<SeerExplorerContextValue>(
    () => ({
      isOpen,
      markSidebarUsed,
      openChatPrompt,
      openSeerExplorer,
      closeSeerExplorer,
      hideSidebar,
      toggleSeerExplorer,
      sessionState,
      sidebarContainerRef,
      sidebarAppendInitialQuery,
      // An auto-opened panel doesn't take focus from the page.
      sidebarAutoFocus: isSidebarOpen,
      sidebarInitialQuery,
      sidebarInitialQueryReferrer,
      sidebarKey,
      sidebarPosition,
      setSidebarPosition,
      unreadCount,
    }),
    [
      isOpen,
      markSidebarUsed,
      openChatPrompt,
      openSeerExplorer,
      closeSeerExplorer,
      hideSidebar,
      toggleSeerExplorer,
      sessionState,
      sidebarAppendInitialQuery,
      isSidebarOpen,
      sidebarInitialQuery,
      sidebarInitialQueryReferrer,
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

  const promptDeepLinkCallback = useCallback(
    (prompt: string) => {
      openSeerExplorer({draftQuery: prompt});
      trackAnalytics('seer.explorer.prompt_deep_link.opened', {
        organization,
        prompt_length: prompt.length,
      });
    },
    [openSeerExplorer, organization]
  );

  useSeerExplorerPromptDeepLink({onPrompt: promptDeepLinkCallback});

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
                  initialQueryReferrer={sidebarInitialQueryReferrer}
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
