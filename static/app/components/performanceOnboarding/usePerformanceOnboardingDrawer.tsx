import {lazy, useEffect, useRef} from 'react';

import {useDrawer} from '@sentry/scraps/drawer';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
  useIsOnboardingDrawerOpen,
} from 'sentry/stores/onboardingDrawerStore';
import {useOrganization} from 'sentry/utils/useOrganization';

const SidebarContent = lazy(() =>
  import('./sidebar').then(m => ({default: m.PerformanceOnboardingSidebarContent}))
);

export function usePerformanceOnboardingDrawer() {
  const organization = useOrganization();
  const isActive = useIsOnboardingDrawerOpen(OnboardingDrawerKey.PERFORMANCE_ONBOARDING);
  const hasProjectAccess = organization.access.includes('project:read');
  const initialPathname = useRef<string | null>(null);

  const {openDrawer} = useDrawer();

  useEffect(() => {
    if (isActive && hasProjectAccess) {
      initialPathname.current = window.location.pathname;

      openDrawer(() => <DrawerContent />, {
        ariaLabel: t('Boost Performance'),
        // Prevent the drawer from closing when the query params change
        shouldCloseOnLocationChange: location =>
          location.pathname !== initialPathname.current,
      });
    }
  }, [isActive, hasProjectAccess, openDrawer]);
}

function DrawerContent() {
  useEffect(() => {
    return () => {
      OnboardingDrawerStore.close();
    };
  }, []);

  return <LazyLoad LazyComponent={SidebarContent} />;
}
