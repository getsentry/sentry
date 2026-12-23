import {useIsSeerExplorerSidebarEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {usePrimaryNavigation} from 'sentry/views/navigation/primaryNavigationContext';

import {useSeerExplorerContext} from './useSeerExplorerContext';

/**
 * Whether the app content scrolls in its own pane, so Seer can dock beside it,
 * rather than with the document.
 *
 * iOS Safari only draws the page behind its floating address bar when the
 * document scrolls, so phone layouts keep the pane for when Seer is open.
 */
export function useIsContentPaneScroller(): boolean {
  const isSidebarMode = useIsSeerExplorerSidebarEnabled();
  const {layout} = usePrimaryNavigation();
  const {isOpen} = useSeerExplorerContext();

  return isSidebarMode && (layout !== 'mobile' || isOpen);
}
