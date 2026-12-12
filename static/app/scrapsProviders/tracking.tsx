import {
  TrackingContextProvider,
  type TrackingProps,
} from '@sentry/scraps/trackingContext';

import {getOverride} from 'sentry/overrideRegistry';

// Without getsentry nothing is sent, so a click has nothing to track.
function ignoreButtonClick(_props: TrackingProps) {}

function useDefaultButtonTracking() {
  return ignoreButtonClick;
}

export function SentryTrackingProvider({children}: {children: React.ReactNode}) {
  // Called here, not in `useClickTracking`, so a Button's hook count doesn't
  // depend on which implementation is registered.
  const useButtonTracking =
    getOverride('react-hook:use-button-tracking') ?? useDefaultButtonTracking; // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.

  return (
    <TrackingContextProvider
      // oxlint-disable-next-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
      value={useButtonTracking()}
    >
      {children}
    </TrackingContextProvider>
  );
}
