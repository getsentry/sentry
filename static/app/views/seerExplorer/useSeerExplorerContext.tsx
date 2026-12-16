import {createContext, useContext, type RefObject} from 'react';

import type {OpenSeerExplorerDrawerOptions} from './components/drawer/useSeerExplorerDrawer';
import type {SeerExplorerSidebarPosition} from './types';

type SeerExplorerSessionState = 'inactive' | 'thinking' | 'done-thinking';

export type SeerExplorerContextValue = {
  closeSeerExplorer: () => void;
  /**
   * Hides the sidebar while its content moves to the popped-out window. Unlike
   * `closeSeerExplorer`, it doesn't count as the user closing Seer.
   */
  hideSidebar: () => void;
  isOpen: boolean;
  /**
   * Records that the user sent a message from the sidebar, even before Seer
   * answers, or started a new chat there, so an auto-opened panel stays open
   * when they leave the route that opened it.
   */
  markSidebarUsed: () => void;
  /**
   * Opens Explorer on an "Ask Seer" question from Seer and sends nothing until the user
   * replies. `context` is any JSON-serializable value describing what the question is about.
   */
  openChatPrompt: (options: {prompt: string; context?: unknown}) => void;
  openSeerExplorer: (options?: OpenSeerExplorerDrawerOptions) => void;
  sessionState: SeerExplorerSessionState;
  /**
   * Reports whether the sidebar's composer holds unsent text. An auto-opened
   * panel with a draft stays open when the user leaves the route that opened it.
   */
  setSidebarHasDraft: (hasDraft: boolean) => void;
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
  toggleSeerExplorer: () => void;
  unreadCount: number;
};

export const SeerExplorerContext = createContext<SeerExplorerContextValue>({
  closeSeerExplorer: () => {},
  hideSidebar: () => {},
  isOpen: false,
  markSidebarUsed: () => {},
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
  setSidebarHasDraft: () => {},
  toggleSeerExplorer: () => {},
  unreadCount: 0,
});

export function useSeerExplorerContext(): SeerExplorerContextValue {
  return useContext(SeerExplorerContext);
}
