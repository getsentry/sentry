import {getOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useIsContentPaneScroller} from 'sentry/views/seerExplorer/useIsContentPaneScroller';

import {PRIMARY_HEADER_HEIGHT, SUPERUSER_MARQUEE_HEIGHT} from './constants';
import {usePrimaryNavigation} from './primaryNavigationContext';

export function useTopOffset() {
  const organization = useOrganization({allowNull: true});
  const showSuperuserWarning =
    isActiveSuperuser() &&
    !ConfigStore.get('isSelfHosted') &&
    !getOverride('component:superuser-warning-excluded')?.(organization);

  const superuserOffset = showSuperuserWarning ? SUPERUSER_MARQUEE_HEIGHT : 0;
  // When the content pane is its own scroll container (see the Seer Explorer
  // sidebar layout), it already sits below the marquee. Otherwise the window scrolls,
  // so in-page stickies have to clear the fixed marquee, and the sticky header
  // of the mobile navigation, themselves.
  const isPaneScroller = useIsContentPaneScroller();
  const {layout} = usePrimaryNavigation();
  const headerHeight = PRIMARY_HEADER_HEIGHT;
  const mobileHeaderHeight = layout === 'mobile' ? headerHeight : 0;
  const pageTopOffset = isPaneScroller ? 0 : superuserOffset + mobileHeaderHeight;

  return {
    /** The `top` CSS value for the sticky nav sidebar itself (marquee only) */
    barTop: `${superuserOffset}px`,
    /**
     * Offset from the viewport top, past the marquee and the header. For
     * viewport-fixed overlays (drawers, the widget builder) that anchor to the
     * screen, not to the scrolling content pane.
     */
    contentTop: `${superuserOffset + headerHeight}px`,
    /** The `top` CSS value for the sticky TopBar inside the page content */
    topBarTop: `${pageTopOffset}px`,
    /** Offset for sticky content inside the page content, below the sticky TopBar */
    pageContentTop: `${pageTopOffset + headerHeight}px`,
  } as const;
}
