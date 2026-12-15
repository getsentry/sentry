import {
  ClickTrackingInspectProvider,
  TrackingContextProvider,
  type TrackingProps,
} from '@sentry/scraps/trackingContext';

import {getOverride} from 'sentry/overrideRegistry';
import {useAnalyticsXRayActive} from 'sentry/utils/analytics/analyticsXRay';
import {localStorageWrapper} from 'sentry/utils/localStorage';

function logButtonClick(props: TrackingProps) {
  const hasAnalyticsDebug = localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1';
  const hasCustomAnalytics =
    props.analyticsEventName || props.analyticsEventKey || props.analyticsParams;
  if (hasCustomAnalytics && hasAnalyticsDebug) {
    // eslint-disable-next-line no-console
    console.log('buttonAnalyticsEvent', {
      clickType: props.clickType,
      eventKey: props.analyticsEventKey,
      eventName: props.analyticsEventName,
      variant: props.variant,
      href: props.href,
      ...props.analyticsParams,
    });
  }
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
