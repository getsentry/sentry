import {useCallback, useLayoutEffect, useMemo, useRef} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {mergeRefs} from '@react-aria/utils';

import {useDrawer, useDrawerPlacement} from '@sentry/scraps/drawer';
import {Stack} from '@sentry/scraps/layout';
import {SplitPanel, type SplitPanelHandle} from '@sentry/scraps/splitPanel';
import {useMedia} from '@sentry/scraps/useMedia';

import {trackAnalytics} from 'sentry/utils/analytics';
import {useIsSeerExplorerSidebarEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useDimensions} from 'sentry/utils/useDimensions';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useIsContentPaneScroller} from 'sentry/views/seerExplorer/useIsContentPaneScroller';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';
import {
  getSeerExplorerAnalyticsBrowserSize,
  roundSeerExplorerAnalyticsPixels,
  SEER_EXPLORER_SIDEBAR_SEER_SIZE_KEY,
} from 'sentry/views/seerExplorer/utils';

import {SeerExplorerPanel} from './seerExplorerPanel';

// Minimum widths/heights so neither the app content nor Seer collapses to nothing.
const MIN_CONTENT_WIDTH = 480;
const MIN_SEER_WIDTH = 320;
// A narrower Seer beside the app still beats covering it when there's little height.
const MIN_SEER_WIDTH_SHORT_LANDSCAPE = 240;
const DEFAULT_SEER_WIDTH = 420;
const MIN_CONTENT_HEIGHT = 200;
const MIN_SEER_HEIGHT = 240;
const DEFAULT_SEER_HEIGHT = 360;

export function SeerExplorerSidebarLayout({
  children,
  pageBannerHeight = 0,
}: {
  children: React.ReactNode;
  pageBannerHeight?: number;
}) {
  const isSidebarMode = useIsSeerExplorerSidebarEnabled();

  return isSidebarMode ? (
    <SeerExplorerSidebarLayoutInSidebarMode pageBannerHeight={pageBannerHeight}>
      {children}
    </SeerExplorerSidebarLayoutInSidebarMode>
  ) : (
    children
  );
}

/**
 * Wraps the main app content so Seer Explorer can render as a resizable split
 * panel beside it (right when both panes fit side by side, bottom otherwise)
 * when Seer Explorer is enabled. Otherwise the content is returned untouched (drawer mode).
 *
 * The app content is `SplitPanel`'s `sized` pane and Seer is the optional `fill`
 * pane: when Seer is closed there's no `fill`, so `SplitPanel` collapses to the
 * app at full size with no divider. Keeping the app as the always-present pane
 * means it stays mounted across open/close — only the Seer pane toggles, so the
 * routed app never remounts.
 *
 * `SplitPanel` is always rendered (never swapped in/out on measurement) so the
 * app pane keeps its place in the tree and the routed app never remounts. We
 * measure here too, to derive the app pane's size from Seer's persisted size
 * (`available − seerSize`), and push it into the panel imperatively via
 * `ref.setSize` once measured and on viewport resize — so Seer keeps a fixed
 * size while the app flexes.
 *
 * The persisted size is *Seer's* (viewport-independent), keyed per orientation,
 * and is written only on a real drag via `onResizeEnd` — programmatic/measure
 * resizes don't persist, so a saved size is never clobbered.
 */
function SeerExplorerSidebarLayoutInSidebarMode({
  children,
  pageBannerHeight,
}: {
  children: React.ReactNode;
  pageBannerHeight: number;
}) {
  const organization = useOrganization({allowNull: true});
  const {isOpen, sidebarPosition, sidebarContainerRef} = useSeerExplorerContext();
  const isPaneScroller = useIsContentPaneScroller();
  const contentPaneRef = useScrollHandoff(isPaneScroller);
  const {isAnyDrawerOpen} = useDrawer();
  const {ref: measureSidebarContainerRef, width, height} = useDimensions();
  const mergedSidebarContainerRef = useMemo(
    () => mergeRefs<HTMLDivElement>(sidebarContainerRef, measureSidebarContainerRef),
    [sidebarContainerRef, measureSidebarContainerRef]
  );
  const theme = useTheme();
  const isShortLandscape = useMedia(
    `(orientation: landscape) and (max-height: ${theme.breakpoints.xs})`
  );
  // Measured on the container that wraps both panes: the app pane shrinks when
  // Seer docks right, so gating on its width would flip the dock back and forth.
  const fitsSideBySide =
    width >=
    MIN_CONTENT_WIDTH +
      (isShortLandscape ? MIN_SEER_WIDTH_SHORT_LANDSCAPE : MIN_SEER_WIDTH);
  // Some phones have no room for both panes: portrait is narrower than the app's
  // minimum width, and a small phone in landscape is too narrow for a right dock
  // and too short for a bottom one. Open Seer as a bottom sheet over the whole
  // pane; the divider stays, so the app can still be dragged back into view.
  const isCompact =
    width > 0 && (width < MIN_CONTENT_WIDTH || (isShortLandscape && !fitsSideBySide));
  const autoOrientation = fitsSideBySide ? 'right' : 'bottom';
  const orientation = isCompact
    ? 'bottom'
    : sidebarPosition === 'auto'
      ? autoOrientation
      : sidebarPosition;

  const isRight = orientation === 'right';
  const available = isRight ? width : height;
  const minContent = isCompact ? 0 : isRight ? MIN_CONTENT_WIDTH : MIN_CONTENT_HEIGHT;
  const minSeer = isRight ? MIN_SEER_WIDTH : MIN_SEER_HEIGHT;
  const defaultSeerSize = isRight ? DEFAULT_SEER_WIDTH : DEFAULT_SEER_HEIGHT;
  const seerSizeKey = SEER_EXPLORER_SIDEBAR_SEER_SIZE_KEY[orientation];

  const [seerSize, setSeerSize] = useLocalStorageState<number>(seerSizeKey, value =>
    typeof value === 'number' && value > 0 ? value : defaultSeerSize
  );

  // The app (sized) pane size = available − Seer's size, floored at `minContent`
  // (so a persisted Seer size larger than the viewport can't make it negative).
  // The double-click reset target uses the *default* Seer size.
  const contentSize = isCompact ? 0 : Math.max(minContent, available - seerSize);
  const defaultContentSize = isCompact
    ? 0
    : Math.max(minContent, available - defaultSeerSize);

  // Seed the panel's size via a callback ref rather than gating the whole panel
  // on measurement (which would remount the routed app when dimensions arrive).
  // `contentSize` flows from the measurement, so it gives the ref a new identity
  // on first measure / resize / orientation change — React re-attaches and
  // re-applies the size.
  const seedSplitPanelSize = useCallback(
    (handle: SplitPanelHandle | null) => {
      handle?.setSize(contentSize);
    },
    [contentSize]
  );

  // Drawers open against the viewport's right edge, on top of Seer docked
  // right. Have them cover the whole pane (and the divider) rather than part of
  // it. Derived from Seer's persisted size, so it updates when a drag ends.
  useDrawerPlacement({
    minWidth: isOpen && isRight && available > 0 ? available - contentSize : 0,
    topOffset: pageBannerHeight,
  });

  // Persist Seer's size from a drag (the app pane shrinks → Seer grows). Fires
  // only on drag end, never on programmatic/measure resizes, so a saved size is
  // never overwritten by a clamped one.
  const persistSeerSize = (contentEndSize: number) => {
    // A drag on a phone shouldn't overwrite the size saved for wider screens.
    if (available <= 0 || isCompact) {
      return;
    }
    const exactSeerSize = Math.round(Math.max(minSeer, available - contentEndSize));
    setSeerSize(exactSeerSize);
    trackAnalytics('seer.explorer.sidebar.resized', {
      organization,
      orientation,
      // Persist exact size; analytics use coarse buckets for distribution cardinality.
      seer_size: roundSeerExplorerAnalyticsPixels(exactSeerSize),
      seer_size_percent: Math.round((exactSeerSize / available) * 100),
      ...getSeerExplorerAnalyticsBrowserSize(),
    });
  };

  // Let the routed app content scroll within its own pane instead of growing the
  // split (which would push Seer's pane out of the viewport).
  const contentPane = (
    <ContentPane
      ref={contentPaneRef}
      flex="1"
      minWidth="0"
      minHeight={isPaneScroller ? '0' : undefined}
      overflowY={isPaneScroller ? 'auto' : undefined}
      data-seer-dock={isOpen ? orientation : undefined}
    >
      {children}
    </ContentPane>
  );

  // `contain="size"` decouples this element's size from its contents (like
  // `ViewportConstrainedPage`) so the flex algorithm sizes it to the remaining
  // space instead of letting the tall page content grow it — giving Seer's pane
  // a viewport-bounded height. When the document scrolls, the content has to grow it.
  return (
    <Stack
      ref={mergedSidebarContainerRef}
      flex="1"
      minWidth="0"
      minHeight={isPaneScroller ? '0' : undefined}
      position="relative"
      contain={isPaneScroller ? 'size' : undefined}
      overflow={isPaneScroller ? 'hidden' : undefined}
    >
      <SplitPanel
        ref={seedSplitPanelSize}
        // A row, unlike a column, takes its height from the page when the document scrolls.
        orientation={isRight || !isPaneScroller ? 'horizontal' : 'vertical'}
        defaultSize={defaultContentSize}
        initialSize={contentSize}
        minSize={minContent}
        fillMinSize={minSeer}
        onResizeEnd={({endSize}) => persistSeerSize(endSize)}
        // An open drawer covers Seer docked right, but the divider's hit area
        // extends past the drawer's left edge, where it would resize the covered
        // pane instead of the drawer.
        resizable={!(isRight && isAnyDrawerOpen)}
        sized={contentPane}
        fill={
          isOpen ? (
            <SeerPane flex="1" minWidth="0" minHeight="0" data-seer-dock={orientation}>
              <SeerExplorerPanel />
            </SeerPane>
          ) : undefined
        }
      />
    </Stack>
  );
}

/**
 * Opening Seer on a phone moves scrolling from the document to the content pane,
 * and closing it moves it back. Carry the scroll position across.
 */
function useScrollHandoff(isPaneScroller: boolean) {
  const paneRef = useRef<HTMLDivElement>(null);
  const scrollTopRef = useRef(0);

  useLayoutEffect(() => {
    const pane = paneRef.current;
    const scroller = isPaneScroller ? pane : window;
    if (scrollTopRef.current > 0) {
      scroller?.scrollTo({top: scrollTopRef.current});
    }
    const save = () => {
      scrollTopRef.current = isPaneScroller ? (pane?.scrollTop ?? 0) : window.scrollY;
    };
    scroller?.addEventListener('scroll', save, {passive: true});
    return () => scroller?.removeEventListener('scroll', save);
  }, [isPaneScroller]);

  return paneRef;
}

// Match `html`'s scrollbar (the `*` default uses a transparent track) so the
// content pane's scrollbar looks identical to the document scrollbar.
const ContentPane = styled(Stack)`
  /* With Seer docked, this pane no longer reaches that edge of the viewport. */
  &[data-seer-dock='right'] {
    --safe-area-right: 0px;
  }
  &[data-seer-dock='bottom'] {
    --safe-area-bottom: 0px;
  }
  scrollbar-color: ${p =>
    // eslint-disable-next-line @sentry/scraps/use-semantic-token
    `${p.theme.tokens.graphics.neutral.moderate} ${p.theme.tokens.background.secondary}`};
`;

const SeerPane = styled(Stack)`
  &[data-seer-dock='right'] {
    --safe-area-left: 0px;
  }
`;
