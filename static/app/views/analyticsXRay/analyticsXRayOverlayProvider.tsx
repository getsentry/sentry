import {Fragment, lazy, Suspense, useEffect} from 'react';

import {
  setAnalyticsXRayCapturing,
  useAnalyticsXRayActive,
} from 'sentry/utils/analytics/analyticsXRay';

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
 * once a mode is on, so other users pay for this component alone.
 */
export function AnalyticsXRayOverlayProvider({
  children,
}: AnalyticsXRayOverlayProviderProps) {
  const showAreas = useAnalyticsXRayActive('areas');
  const showButtons = useAnalyticsXRayActive('buttons');

  // Captured events feed the click flashes, which belong to the areas mode.
  useEffect(() => {
    setAnalyticsXRayCapturing(showAreas);
  }, [showAreas]);

  return (
    <Fragment>
      {children}
      {(showAreas || showButtons) && (
        <Suspense fallback={null}>
          <AnalyticsXRayOverlay showAreas={showAreas} showButtons={showButtons} />
        </Suspense>
      )}
    </Fragment>
  );
}
