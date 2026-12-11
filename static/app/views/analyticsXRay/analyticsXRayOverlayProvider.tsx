import {Fragment, lazy, Suspense} from 'react';

import {useAnalyticsXRayActive} from 'sentry/utils/analytics/analyticsXRay';

const AnalyticsXRayOverlay = lazy(() =>
  import('sentry/views/analyticsXRay/analyticsXRayOverlay').then(module => ({
    default: module.AnalyticsXRayOverlay,
  }))
);

interface AnalyticsXRayOverlayProviderProps {
  children: NonNullable<React.ReactNode>;
}

/**
 * Slots the overlay beside the app tree. The overlay code is only fetched
 * once the mode is on, so other users pay for this component alone.
 */
export function AnalyticsXRayOverlayProvider({
  children,
}: AnalyticsXRayOverlayProviderProps) {
  const active = useAnalyticsXRayActive();

  return (
    <Fragment>
      {children}
      {active && (
        <Suspense fallback={null}>
          <AnalyticsXRayOverlay />
        </Suspense>
      )}
    </Fragment>
  );
}
