import {lazy, useEffect} from 'react';

import {useDrawer} from '@sentry/scraps/drawer';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import {
  OnboardingDrawerKey,
  OnboardingDrawerStore,
  useIsOnboardingDrawerOpen,
} from 'sentry/stores/onboardingDrawerStore';
import {useOrganization} from 'sentry/utils/useOrganization';

const FeedbackOnboardingSidebar = lazy(() =>
  import('./sidebar').then(module => ({default: module.FeedbackOnboardingSidebar}))
);

export function useFeedbackOnboardingDrawer() {
  const organization = useOrganization();
  const isActive = useIsOnboardingDrawerOpen(OnboardingDrawerKey.FEEDBACK_ONBOARDING);
  const hasProjectAccess = organization.access.includes('project:read');

  const {openDrawer} = useDrawer();

  useEffect(() => {
    if (isActive && hasProjectAccess) {
      const initialPathname = window.location.pathname;
      openDrawer(() => <DrawerContent />, {
        ariaLabel: t('Getting Started with Feedback'),
        shouldCloseOnLocationChange: location => location.pathname !== initialPathname,
      });
    }
  }, [isActive, hasProjectAccess, openDrawer]);
}

function DrawerContent() {
  // Closing the drawer must reset the store even if the sidebar is still loading.
  useEffect(() => {
    return () => {
      OnboardingDrawerStore.close();
    };
  }, []);

  return <LazyLoad LazyComponent={FeedbackOnboardingSidebar} />;
}
