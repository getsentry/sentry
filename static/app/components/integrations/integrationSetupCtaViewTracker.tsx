import {trackAnalytics} from 'sentry/utils/analytics';
import type {IntegrationSetupCtaViewedParams} from 'sentry/utils/analytics/integrations';
import {useTrackViewOnce} from 'sentry/utils/analytics/useTrackViewOnce';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Sends `integrations.setup_cta_viewed` once when an integration setup prompt
 * is shown. Pass the same `view` the prompt's install flow sends.
 */
export function IntegrationSetupCtaViewTracker(params: IntegrationSetupCtaViewedParams) {
  const organization = useOrganization();
  useTrackViewOnce(() =>
    trackAnalytics('integrations.setup_cta_viewed', {organization, ...params})
  );

  return null;
}
