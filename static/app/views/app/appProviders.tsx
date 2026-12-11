import {Fragment} from 'react';

import {SentryTrackingProvider} from 'sentry/scrapsProviders/tracking';
import {DemoToursProvider} from 'sentry/utils/demoMode/demoTours';
import {GlobalFeedbackForm} from 'sentry/utils/useFeedbackForm';
import {AnalyticsXRayOverlayProvider} from 'sentry/views/analyticsXRay/analyticsXRayOverlayProvider';
import {LastKnownRouteContextProvider} from 'sentry/views/lastKnownRouteContextProvider';
import {OrganizationContextProvider} from 'sentry/views/organizationContext';
import {RouteAnalyticsContextProvider} from 'sentry/views/routeAnalyticsContextProvider';
import {LLMContextProvider} from 'sentry/views/seerExplorer/contexts/llmContext';
import {SeerXRayOverlayProvider} from 'sentry/views/seerExplorer/xray/seerXRayOverlayProvider';

import {AsyncSDKIntegrationContextProvider} from './asyncSDKIntegrationProvider';
import {GlobalAlertProvider} from './globalAlerts';

interface AppProvidersProps {
  children: NonNullable<React.ReactNode>;
  /**
   * When false, the OrganizationContextProvider is skipped. This avoids
   * triggering 401 errors before the user is logged in.
   */
  preloadData: boolean;
}

/**
 * Wraps `children` in the stack of context providers required by the
 * authenticated app. Listed outermost-first; each entry is composed with its
 * predecessor so the tree mirrors the order of the array.
 */
export function AppProviders({preloadData, children}: AppProvidersProps) {
  const OrganizationProvider = preloadData ? OrganizationContextProvider : Fragment;

  const providers: Array<React.ComponentType<{children: NonNullable<React.ReactNode>}>> =
    [
      LastKnownRouteContextProvider,
      RouteAnalyticsContextProvider,
      OrganizationProvider,
      // Reads the organization to build the button/link click tracker, so must
      // render inside OrganizationProvider.
      SentryTrackingProvider,
      AsyncSDKIntegrationContextProvider,
      GlobalFeedbackForm,
      DemoToursProvider,
      LLMContextProvider,
      // Reads the tree LLMContextProvider maintains, so must render inside it.
      SeerXRayOverlayProvider,
      // Reads the organization for its feature flag, so must render inside
      // OrganizationProvider.
      AnalyticsXRayOverlayProvider,
      GlobalAlertProvider,
    ];

  return providers.reduceRight((acc, Provider) => <Provider>{acc}</Provider>, children);
}
