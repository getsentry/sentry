import {Fragment, lazy, Suspense, useEffect} from 'react';

import {
  setAnalyticsXRayCapturing,
  useAnalyticsXRayEnabled,
} from 'sentry/utils/analytics/analyticsXRay';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useOrganization} from 'sentry/utils/useOrganization';

const AnalyticsXRayOverlay = lazy(() =>
  import('sentry/views/analyticsXRay/analyticsXRayOverlay').then(module => ({
    default: module.AnalyticsXRayOverlay,
  }))
);

/**
 * Whether the current viewer may use Analytics XRay Mode. The org flag is the
 * hard gate and is rolled out to Sentry staff; the employee check keeps the
 * overlay away from customers even if the flag reaches their org.
 */
export function useCanUseAnalyticsXRay(): boolean {
  // Mounted at the app root, before a route has always loaded an organization.
  const organization = useOrganization({allowNull: true});
  const isSentryEmployee = useIsSentryEmployee();
  return (organization?.features.includes('analytics-xray') ?? false) && isSentryEmployee;
}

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
  const canUse = useCanUseAnalyticsXRay();
  // A stale localStorage value must not turn the overlay on once access is
  // gone: the palette toggle is the only way to turn it off, and it is hidden
  // without access.
  const active = useAnalyticsXRayEnabled() && canUse;

  useEffect(() => {
    setAnalyticsXRayCapturing(active);
  }, [active]);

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
