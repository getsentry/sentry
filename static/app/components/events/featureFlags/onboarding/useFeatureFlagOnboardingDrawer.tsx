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
  import('./featureFlagOnboardingSidebar').then(m => ({
    default: m.FeatureFlagOnboardingSidebarContent,
  }))
);

export function useFeatureFlagOnboardingDrawer() {
  const organization = useOrganization();
  const isActive = useIsOnboardingDrawerOpen(OnboardingDrawerKey.FEATURE_FLAG_ONBOARDING);
  const hasProjectAccess = organization.access.includes('project:read');
  const initialPathname = useRef<string | null>(null);

  const {openDrawer} = useDrawer();

  useEffect(() => {
    if (isActive && hasProjectAccess) {
      initialPathname.current = window.location.pathname;

      openDrawer(() => <LazyLoad LazyComponent={SidebarContent} />, {
        ariaLabel: t('Debug Issues with Feature Flag Context'),
        // Prevent the drawer from closing when the query params change
        shouldCloseOnLocationChange: location =>
          location.pathname !== initialPathname.current,
      });

      // Reset store
      OnboardingDrawerStore.close();
    }
  }, [isActive, hasProjectAccess, openDrawer]);
}
