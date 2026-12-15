import {useEffect, useRef} from 'react';
import {useTheme} from '@emotion/react';

import {trackAnalytics} from 'sentry/utils/analytics';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {useIsSeerExplorerSidebarEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';
import {usePageRouteString} from 'sentry/views/seerExplorer/utils';

const AUTO_OPEN_DISMISSED_KEY = 'seer-explorer-sidebar-auto-open-dismissed';

/**
 * Remembers whether the user last closed or opened the sidebar, so a closed
 * panel stays closed on every page and tab until the user opens it again.
 */
export function setSeerExplorerAutoOpenDismissed(dismissed: boolean) {
  try {
    if (dismissed) {
      localStorageWrapper.setItem(AUTO_OPEN_DISMISSED_KEY, 'true');
    } else {
      localStorageWrapper.removeItem(AUTO_OPEN_DISMISSED_KEY);
    }
  } catch {
    // Best effort: without storage the panel can still auto-open again.
  }
}

function isSeerExplorerAutoOpenDismissed() {
  return localStorageWrapper.getItem(AUTO_OPEN_DISMISSED_KEY) === 'true';
}

/**
 * Opens the Seer Explorer sidebar when the page mounts, for pages where Seer
 * helps people get started. It only ever opens the panel, and the open state is
 * shared across pages, so browsing between pages never flips it on and off.
 *
 * Skipped below the `lg` breakpoint, where the panel docks to the bottom or
 * crowds the page, and once the user has closed the panel. If the user leaves
 * for a page that doesn't call this hook without touching the panel, the panel
 * closes again.
 */
export function useAutoOpenSeerExplorer() {
  const organization = useOrganization();
  const isSidebarMode = useIsSeerExplorerSidebarEnabled();
  const {isOpen, autoOpenSeerExplorer, registerAutoOpenPage} = useSeerExplorerContext();
  const routeString = usePageRouteString();
  const theme = useTheme();
  const hasAutoOpen = organization.features.includes('seer-explorer-auto-open');

  useEffect(() => registerAutoOpenPage(), [registerAutoOpenPage]);

  // Decide once per page visit. Re-deciding when `isOpen` changes would reopen
  // the panel right after the user closes it.
  const hasDecidedRef = useRef(false);
  useEffect(() => {
    if (hasDecidedRef.current) {
      return;
    }
    hasDecidedRef.current = true;
    if (!hasAutoOpen || !isSidebarMode || isOpen || isSeerExplorerAutoOpenDismissed()) {
      return;
    }
    if (!window.matchMedia?.(`(min-width: ${theme.breakpoints.lg})`).matches) {
      return;
    }
    autoOpenSeerExplorer({referrer: routeString});
    trackAnalytics('seer.explorer.global_panel.auto_opened', {organization});
  }, [
    hasAutoOpen,
    isSidebarMode,
    isOpen,
    autoOpenSeerExplorer,
    organization,
    routeString,
    theme,
  ]);
}
