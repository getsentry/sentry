import {useCallback, useEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {useTheme} from '@emotion/react';
import {IconMenu} from '@sentry/icons/menu';

import {Button} from '@sentry/scraps/button';
import {Flex, type FlexProps, Stack} from '@sentry/scraps/layout';
import {SizeProvider} from '@sentry/scraps/sizeContext';
import {useMedia} from '@sentry/scraps/useMedia';
import {useOnClickOutside} from '@sentry/scraps/useOnClickOutside';
import {useScrollLock} from '@sentry/scraps/useScrollLock';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {PrimaryNavigation} from './primary/components';
import {PrimaryNavigationHelpMenu, useWhatsNewHelpMenuItem} from './primary/helpMenu';
import {OrganizationDropdown} from './primary/organizationDropdown';
import {SecondaryNavigation} from './secondary/components';
import {SecondaryNavigationContent} from './secondary/content';
import {
  NAVIGATION_MOBILE_TOPBAR_HEIGHT,
  PRIMARY_HEADER_HEIGHT,
  PRIMARY_SIDEBAR_WIDTH,
} from './constants';
import {
  PrimaryNavigationFooterItems,
  PrimaryNavigationFooterItemsUserDropdown,
  PrimaryNavigationItems,
  SettingsNavigationBackButton,
  SettingsPrimaryNavigationItems,
} from './navigation';
import {hasSecondaryNavigation, usePrimaryNavigation} from './primaryNavigationContext';
import {SearchButton} from './searchButton';
import {useSecondaryNavigation} from './secondaryNavigationContext';
import {useSettingsNavigation} from './useSettingsNavigation';

function MobileNavigationHeader(props: FlexProps<'header'>) {
  const theme = useTheme();
  const isShortLandscape = useMedia(
    `(orientation: landscape) and (max-height: ${theme.breakpoints.xs})`
  );
  return (
    <Flex
      top={0}
      as="header"
      direction="row"
      align="center"
      height={`${NAVIGATION_MOBILE_TOPBAR_HEIGHT}px`}
      width="100vw"
      borderBottomColor="primary"
      background="primary"
      justify="between"
      position="sticky"
      overscrollBehavior="none"
      edgeGutter="lg"
      style={{
        zIndex: theme.zIndex.sidebar,
        // A folded iPhone Duo in landscape rounds the top right corner by about 60px but
        // reports no safe area for it, so the last button needs a wider gutter there.
        paddingRight: isShortLandscape
          ? `max(${theme.space['3xl']}, var(--safe-area-right, 0px))`
          : undefined,
      }}
      {...props}
    />
  );
}

function MobileWhatsNewHelpMenu() {
  const whatsNewHelpMenuOptions = useWhatsNewHelpMenuItem();
  return <PrimaryNavigationHelpMenu {...whatsNewHelpMenuOptions} />;
}

function MobileHelpMenuFallback() {
  return <PrimaryNavigationHelpMenu />;
}

function MobilePrimaryNavigation() {
  const organization = useOrganization({allowNull: true});
  const isSettingsNavigation = useSettingsNavigation();
  const {view} = useSecondaryNavigation();
  const {activeGroup} = usePrimaryNavigation();

  return (
    <SizeProvider size="sm">
      <PrimaryNavigation.Sidebar
        style={{
          width: `calc(${PRIMARY_SIDEBAR_WIDTH}px + var(--safe-area-left, 0px))`,
          paddingLeft: 'var(--safe-area-left, 0px)',
          paddingBottom: 'var(--safe-area-bottom, 0px)',
        }}
      >
        <PrimaryNavigation.SidebarHeader
          // Run the divider under the notch while the logo stays inset.
          style={{
            width: 'calc(100% + var(--safe-area-left, 0px))',
            marginLeft: 'calc(-1 * var(--safe-area-left, 0px))',
            paddingLeft: 'var(--safe-area-left, 0px)',
          }}
        >
          {organization &&
            (isSettingsNavigation ? (
              <SettingsNavigationBackButton organizationSlug={organization.slug} />
            ) : (
              <OrganizationDropdown />
            ))}
        </PrimaryNavigation.SidebarHeader>
        <PrimaryNavigation.List>
          {isSettingsNavigation && organization ? (
            <SettingsPrimaryNavigationItems organizationSlug={organization.slug} />
          ) : (
            <PrimaryNavigationItems />
          )}
        </PrimaryNavigation.List>
      </PrimaryNavigation.Sidebar>
      {view === 'expanded' && hasSecondaryNavigation(activeGroup) && (
        <SecondaryNavigation.Sidebar>
          <SecondaryNavigationContent group={activeGroup} />
        </SecondaryNavigation.Sidebar>
      )}
    </SizeProvider>
  );
}

export function MobileNavigation() {
  const organization = useOrganization({allowNull: true});
  const theme = useTheme();
  const [isOpen, setIsOpen] = useState(false);
  const navPanelRef = useRef<HTMLDivElement>(null);
  const toggleButtonRef = useRef<HTMLButtonElement>(null);
  const {view, setView} = useSecondaryNavigation();
  // Lock the document, not #main. `overflow: hidden` on #main drops its flex
  // min-height to 0, so inside the Seer Explorer content pane it collapses to
  // the pane height and squeezes the TopBar.
  const scrollLock = useScrollLock(document.body);

  useEffect(() => {
    const main = document.getElementById('main');
    if (isOpen) {
      main?.setAttribute('inert', '');
      scrollLock.acquire();
    } else {
      main?.removeAttribute('inert');
      if (scrollLock.held()) {
        setView('expanded');
      }
      scrollLock.release();
    }
    return () => {
      main?.removeAttribute('inert');
      scrollLock.release();
    };
  }, [isOpen, scrollLock, setView]);

  // Close the panel when the secondary nav's IconPanel button is clicked,
  // which sets view to 'collapsed'.
  useEffect(() => {
    if (isOpen && view === 'collapsed') {
      // oxlint-disable-next-line react/set-state-in-effect
      setIsOpen(false);
    }
  }, [isOpen, view]);

  const handleClickOutside = useCallback((e: MouseEvent | TouchEvent) => {
    if (toggleButtonRef.current?.contains(e.target as Node)) {
      return;
    }
    if ((e.target as Element).closest?.('[data-overlay]')) {
      return;
    }
    setIsOpen(false);
  }, []);

  useOnClickOutside(navPanelRef, handleClickOutside);

  return (
    <SizeProvider size="sm">
      <MobileNavigationHeader padding="sm" height={`${PRIMARY_HEADER_HEIGHT}px`}>
        <Flex align="center" gap="md" justify="between" width="100%">
          <Button
            ref={toggleButtonRef}
            onClick={() => {
              if (!isOpen) {
                setView('expanded');
              }
              setIsOpen(v => !v);
            }}
            icon={<IconMenu aria-hidden="true" />}
            aria-label={isOpen ? t('Close main menu') : t('Open main menu')}
          />
          <Stack gap="md" direction="row">
            {organization && (
              <PrimaryNavigation.ButtonBar orientation="horizontal">
                <PrimaryNavigationFooterItems>
                  <PrimaryNavigation.ButtonContainer>
                    {buttonProps => <SearchButton {...buttonProps} />}
                  </PrimaryNavigation.ButtonContainer>
                  <ErrorBoundary customComponent={MobileHelpMenuFallback}>
                    <MobileWhatsNewHelpMenu />
                  </ErrorBoundary>
                </PrimaryNavigationFooterItems>
              </PrimaryNavigation.ButtonBar>
            )}
            <PrimaryNavigationFooterItemsUserDropdown />
          </Stack>
        </Flex>
      </MobileNavigationHeader>
      {isOpen &&
        createPortal(
          <Flex
            ref={navPanelRef}
            position="fixed"
            top={0}
            left={0}
            bottom={0}
            width="100vw"
            maxWidth="calc(368px + var(--safe-area-left, 0px))"
            background="primary"
            style={{zIndex: theme.zIndex.modal}}
          >
            <MobilePrimaryNavigation />
          </Flex>,
          document.body
        )}
    </SizeProvider>
  );
}
