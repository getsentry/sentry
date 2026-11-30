import {createContext, useContext, type RefObject} from 'react';

import type {OpenSeerExplorerDrawerOptions} from './components/drawer/useSeerExplorerDrawer';
import type {ContextChip} from './contextChips';
import type {SeerExplorerSidebarPosition} from './types';

type SeerExplorerSessionState = 'inactive' | 'thinking' | 'done-thinking';

export type SeerExplorerContextValue = {
  /**
   * Opens Explorer with `chip` attached to the composer draft, then focuses the
   * composer. Sends nothing: the chip goes out with the user's next message.
   */
  addContextChip: (chip: ContextChip) => void;
  closeSeerExplorer: () => void;
  isOpen: boolean;
  /**
   * Opens Explorer on an "Ask Seer" question from Seer and sends nothing until the user
   * replies. `context` is any JSON-serializable value describing what the question is about.
   */
  openChatPrompt: (options: {prompt: string; context?: unknown}) => void;
  openSeerExplorer: (options?: OpenSeerExplorerDrawerOptions) => void;
  /** Detaches the chip with this key, from `getContextChipKey`. */
  removeContextChip: (key: string) => void;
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
  addContextChip: () => {},
  closeSeerExplorer: () => {},
  isOpen: false,
  openChatPrompt: () => {},
  openSeerExplorer: () => {},
  removeContextChip: () => {},
  sessionState: 'inactive',
  sidebarContainerRef: {current: null},
  setSidebarPosition: () => {},
  sidebarAppendInitialQuery: false,
  sidebarInitialQuery: undefined,
  sidebarKey: 0,
  sidebarPosition: 'auto',
  toggleSeerExplorer: () => {},
  unreadCount: 0,
});

export function useSeerExplorerContext(): SeerExplorerContextValue {
  return useContext(SeerExplorerContext);
}
