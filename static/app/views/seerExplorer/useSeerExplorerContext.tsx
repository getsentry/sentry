import {createContext, useContext, useEffect, type RefObject} from 'react';

import type {OpenSeerExplorerDrawerOptions} from './components/drawer/useSeerExplorerDrawer';
import type {SeerExplorerSidebarPosition} from './types';

type SeerExplorerSessionState = 'inactive' | 'thinking' | 'done-thinking';

export type SeerExplorerContextValue = {
  /**
   * Opens the sidebar without a user action, for pages that show Seer by default.
   * Leaves focus on the page, and attributes the open to `referrer`, the route of
   * the page that asked. Sidebar mode only.
   */
  autoOpenSeerExplorer: (options: {referrer: string}) => void;
  closeSeerExplorer: () => void;
  /**
   * Hides the sidebar while its content moves to the popped-out window. Unlike
   * `closeSeerExplorer`, it doesn't count as the user closing Seer.
   */
  hideSidebar: () => void;
  /** False while a page suppresses the sidebar, though Seer stays open underneath. */
  isOpen: boolean;
  isSidebarSuppressed: boolean;
  /**
   * Opens Explorer on an "Ask Seer" question from Seer and sends nothing until the user
   * replies. `context` is any JSON-serializable value describing what the question is about.
   */
  openChatPrompt: (options: {prompt: string; context?: unknown}) => void;
  openSeerExplorer: (options?: OpenSeerExplorerDrawerOptions) => void;
  sessionState: SeerExplorerSessionState;
  /**
   * Persisted sidebar dock preference. Only meaningful in sidebar mode.
   */
  setSidebarPosition: (position: SeerExplorerSidebarPosition) => void;
  /**
   * Query to auto-submit into the sidebar content, forwarded from the command
   * palette. Only meaningful in sidebar mode.
   */
  /** Whether `sidebarInitialQuery` goes into the open run. Sidebar mode only. */
  sidebarAppendInitialQuery: boolean;
  /** Whether the sidebar content focuses its composer when it opens. Sidebar mode only. */
  sidebarAutoFocus: boolean;
  /**
   * Ref attached by the sidebar layout to its measuring container, so the
   * provider can read the available size when persisting the popped-out
   * window's size. Only meaningful in sidebar mode.
   */
  sidebarContainerRef: RefObject<HTMLDivElement | null>;
  sidebarInitialQuery: string | undefined;
  /**
   * Increments on each forwarded query so the (always-mounted) sidebar content
   * resubmits a re-forwarded query. Only meaningful in sidebar mode.
   */
  sidebarKey: number;
  sidebarPosition: SeerExplorerSidebarPosition;
  /** Hides the sidebar without closing Seer, until the returned function is called. */
  suppressSidebar: () => () => void;
  toggleSeerExplorer: () => void;
  unreadCount: number;
};

export const SeerExplorerContext = createContext<SeerExplorerContextValue>({
  autoOpenSeerExplorer: () => {},
  closeSeerExplorer: () => {},
  hideSidebar: () => {},
  isOpen: false,
  isSidebarSuppressed: false,
  openChatPrompt: () => {},
  openSeerExplorer: () => {},
  sessionState: 'inactive',
  sidebarContainerRef: {current: null},
  setSidebarPosition: () => {},
  sidebarAppendInitialQuery: false,
  sidebarAutoFocus: true,
  sidebarInitialQuery: undefined,
  sidebarKey: 0,
  sidebarPosition: 'auto',
  suppressSidebar: () => () => {},
  toggleSeerExplorer: () => {},
  unreadCount: 0,
});

export function useSeerExplorerContext(): SeerExplorerContextValue {
  return useContext(SeerExplorerContext);
}

export function useSuppressSeerExplorerSidebar(isSuppressed: boolean) {
  const {suppressSidebar} = useSeerExplorerContext();
  useEffect(
    () => (isSuppressed ? suppressSidebar() : undefined),
    [isSuppressed, suppressSidebar]
  );
}
