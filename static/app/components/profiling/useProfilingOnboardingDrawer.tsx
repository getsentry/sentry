import {lazy, useLayoutEffect, useRef} from 'react';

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
  import('./profilingOnboardingSidebar').then(m => ({
    default: m.ProfilingOnboardingSidebarContent,
  }))
);

export function useProfilingOnboardingDrawer() {
  const organization = useOrganization();
  const isActive = useIsOnboardingDrawerOpen(OnboardingDrawerKey.PROFILING_ONBOARDING);
  const hasProjectAccess = organization.access.includes('project:read');
  const initialPathname = useRef<string | null>(null);

  const {openDrawer} = useDrawer();

  useLayoutEffect(() => {
    if (isActive && hasProjectAccess) {
      initialPathname.current = window.location.pathname;

      openDrawer(() => <DrawerContent />, {
        ariaLabel: t('Profile Code'),
        // Prevent the drawer from closing when the query params change
        shouldCloseOnLocationChange: location => {
          return location.pathname !== initialPathname.current;
        },
      });
    }
  }, [isActive, hasProjectAccess, openDrawer]);
}

function DrawerContent() {
  useLayoutEffect(() => {
    return () => {
      OnboardingDrawerStore.close();
    };
  }, []);

  return <LazyLoad LazyComponent={SidebarContent} />;
}
