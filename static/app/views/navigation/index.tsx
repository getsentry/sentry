import {useCallback, useEffect, useSyncExternalStore} from 'react';
import {matchPath} from 'react-router';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {useHotkeys} from '@sentry/scraps/hotkey';
import {Container, Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal';
import {HoverOverlayGroupProvider} from '@sentry/scraps/useHoverOverlay';

import {GlobalCommandPaletteActions} from 'sentry/components/commandPalette/ui/commandPaletteGlobalActions';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {CommandPaletteHotkeys} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import {t} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCaptureReturnPath} from 'sentry/utils/useReturnPath';
import {removeStorageValue} from 'sentry/utils/useSessionStorage';

import {
  SETTINGS_PATH_PREFIX,
  getSettingsLastProjectKey,
  getSettingsReturnPathKey,
} from './constants';
import {MobileNavigation} from './mobileNavigation';
import {Navigation as DesktopNavigation} from './navigation';
import {NavigationTourProvider, useNavigationTour} from './navigationTour';
import {usePrimaryNavigation} from './primaryNavigationContext';
import {
  MobileSecondaryNavigationContextProvider,
  useSecondaryNavigation,
} from './secondaryNavigationContext';
import {SettingsNavigationTourProvider} from './settingsNavigationTour';
import {useResetActiveNavigationGroup} from './useResetActiveNavigationGroup';
import {useTopOffset} from './useTopOffset';

/**
 * Renders the CMDK slot outlet elements in task → page → global DOM order so
 * that presortBySlotRef's compareDocumentPosition sorting works correctly.
 * Keeping these in the navigation (rather than in CommandPaletteProvider)
 * means they only exist when the full nav is mounted — tests that assert an
 * empty container are unaffected.
 */
function CommandPaletteSlotOutlets() {
  return (
    <div style={{display: 'none'}}>
      <CommandPaletteSlot.Outlet name="task">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
      <CommandPaletteSlot.Outlet name="page">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
      <CommandPaletteSlot.Outlet name="global">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
    </div>
  );
}

function UserAndOrganizationNavigation({pageBannerHeight}: NavigationProps) {
  const organization = useOrganization({allowNull: true});
  const {layout} = usePrimaryNavigation();
  const {visible} = useModal();
  const {view, setView} = useSecondaryNavigation();

  useCaptureReturnPath({
    key: organization ? getSettingsReturnPathKey(organization.slug) : null,
    excludePrefix: SETTINGS_PATH_PREFIX,
  });

  // Each trip into settings starts without a remembered project, so the
  // project rail item does not return to one from an earlier visit.
  const {pathname} = useLocation();
  const organizationSlug = organization?.slug;
  useEffect(() => {
    if (
      organizationSlug &&
      !matchPath({path: SETTINGS_PATH_PREFIX, end: false}, pathname)
    ) {
      removeStorageValue(getSettingsLastProjectKey(organizationSlug));
    }
  }, [organizationSlug, pathname]);

  useHotkeys(
    visible
      ? []
      : [
          {
            hotkey: 'Mod+B',
            callback: () => setView(view === 'expanded' ? 'collapsed' : 'expanded'),
          },
        ]
  );

  return (
    <NavigationLayout pageBannerHeight={pageBannerHeight}>
      <CommandPaletteHotkeys />
      <CommandPaletteSlotOutlets />
      {organization && <GlobalCommandPaletteActions />}
      {layout === 'mobile' ? (
        <MobileSecondaryNavigationContextProvider>
          <MobileNavigation />
        </MobileSecondaryNavigationContextProvider>
      ) : (
        <DesktopNavigation />
      )}
    </NavigationLayout>
  );
}

interface NavigationProps {
  pageBannerHeight?: number;
}

function subscribeToWindowScroll(onChange: () => void) {
  window.addEventListener('scroll', onChange, {passive: true});
  return () => window.removeEventListener('scroll', onChange);
}

/**
 * The part of the page banner still in view. The banner scrolls away with the
 * window while the nav stays pinned, so the nav has to grow back into that
 * space. Clamped at 0, so it stops re-rendering once the banner is gone.
 */
function useVisiblePageBannerHeight(pageBannerHeight: number) {
  const getSnapshot = useCallback(
    () => Math.max(0, pageBannerHeight - window.scrollY),
    [pageBannerHeight]
  );
  return useSyncExternalStore(subscribeToWindowScroll, getSnapshot, getSnapshot);
}

function NavigationLayout({
  children,
  pageBannerHeight = 0,
}: NavigationProps & {children: React.ReactNode}) {
  const theme = useTheme();
  const {layout} = usePrimaryNavigation();
  const {currentStepId} = useNavigationTour();
  const hoverProps = useResetActiveNavigationGroup();
  const {barTop} = useTopOffset();
  const visiblePageBannerHeight = useVisiblePageBannerHeight(pageBannerHeight);

  return (
    <Flex
      data-navigation-component="navigation-layout"
      top={barTop}
      left={0}
      position={currentStepId ? undefined : 'sticky'}
      bottom={layout === 'mobile' ? undefined : 0}
      height={
        layout === 'mobile'
          ? undefined
          : // barTop (fixed marquee) and the banner (marquee + alerts) overlap, so
            // max not sum; barTop also floors the height once the alerts scroll
            // away, and while the banner's ResizeObserver still reports 0 on
            // first paint.
            `calc(100dvh - max(${barTop}, ${visiblePageBannerHeight}px))`
      }
      style={{
        zIndex: currentStepId ? undefined : theme.zIndex.sidebarPanel,
        userSelect: 'none',
      }}
      {...hoverProps}
    >
      {children}
    </Flex>
  );
}

export function Navigation({pageBannerHeight = 0}: NavigationProps) {
  return (
    <HoverOverlayGroupProvider>
      <NavigationTourProvider>
        <SettingsNavigationTourProvider>
          <SkipLink />
          <UserAndOrganizationNavigation pageBannerHeight={pageBannerHeight} />
        </SettingsNavigationTourProvider>
      </NavigationTourProvider>
    </HoverOverlayGroupProvider>
  );
}

function SkipLink() {
  const theme = useTheme();
  const primaryNavigationContext = usePrimaryNavigation();

  if (primaryNavigationContext.layout === 'mobile') {
    return null;
  }

  return (
    <SkipLinkContainer
      padding="sm md"
      borderColor="primary"
      background="primary"
      radius="md"
      position="absolute"
      left={theme.space.sm}
      whiteSpace="nowrap"
    >
      {p => (
        <ExternalLink {...p} href="#main" openInNewTab={false}>
          {t('Skip to main content')}
        </ExternalLink>
      )}
    </SkipLinkContainer>
  );
}

const SkipLinkContainer = styled(Container)`
  top: -100%;
  z-index: ${p => p.theme.zIndex.toast};

  &:focus-within {
    top: ${p => p.theme.space.sm};
  }
`;
