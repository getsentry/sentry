import {
  ClickTrackingInspectProvider,
  TrackingContextProvider,
  type TrackingProps,
} from '@sentry/scraps/trackingContext';

import {getOverride} from 'sentry/overrideRegistry';
import {logEventWithoutDestinations} from 'sentry/utils/analytics/analyticsDebug';
import {useAnalyticsXRayActive} from 'sentry/utils/analytics/analyticsXRay';

// Without getsentry nothing is sent, but Analytics Debug Mode still shows
// clicks on buttons that declare their own analytics event.
function logButtonClick({
  analyticsEventKey,
  analyticsEventName,
  analyticsParams,
  clickType,
}: TrackingProps) {
  if (analyticsEventKey === undefined && analyticsEventName === undefined) {
    return;
  }
  logEventWithoutDestinations({
    eventKey: analyticsEventKey,
    eventName: analyticsEventName ?? null,
    clickType,
    ...analyticsParams,
  });
}

function useDefaultButtonTracking() {
  return logButtonClick;
}

export function SentryTrackingProvider({children}: {children: React.ReactNode}) {
  // Called here, not in `useClickTracking`, so a Button's hook count doesn't
  // depend on which implementation is registered.
  const useButtonTracking =
    getOverride('react-hook:use-button-tracking') ?? useDefaultButtonTracking; // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  // Analytics XRay's buttons overlay reads tracked elements from the DOM.
  const inspectClickTracking = useAnalyticsXRayActive('buttons');

  return (
    <TrackingContextProvider
      // oxlint-disable-next-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
      value={useButtonTracking()}
    >
      <ClickTrackingInspectProvider value={inspectClickTracking}>
        {children}
      </ClickTrackingInspectProvider>
    </TrackingContextProvider>
  );
}
