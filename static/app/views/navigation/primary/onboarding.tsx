import {lazy, Suspense} from 'react';

import {isDemoModeActive} from 'sentry/utils/demoMode';
import {useOrganization} from 'sentry/utils/useOrganization';

const PrimaryNavigationOnboardingItem = lazy(() =>
  import('./onboardingItem').then(m => ({default: m.PrimaryNavigationOnboardingItem}))
);

/**
 * Most organizations have finished or never had the quick start, so its task
 * config only loads for the ones that can still see it.
 */
export function PrimaryNavigationOnboarding() {
  const organization = useOrganization();

  if (!isDemoModeActive() && !organization.features?.includes('onboarding')) {
    return null;
  }

  return (
    <Suspense fallback={null}>
      <PrimaryNavigationOnboardingItem />
    </Suspense>
  );
}
