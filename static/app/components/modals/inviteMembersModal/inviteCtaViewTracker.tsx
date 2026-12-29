import {useAnalyticsArea} from 'sentry/components/analyticsArea';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {InviteModalSource} from 'sentry/utils/analytics/growthAnalyticsEvents';
import {useTrackViewOnce} from 'sentry/utils/analytics/useTrackViewOnce';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Returns a function that records that an invite entry point was shown. Pass the
 * source that entry point opens the invite modal with; the area comes from the
 * surrounding `AnalyticsArea`.
 */
export function useTrackInviteCtaViewed() {
  const organization = useOrganization({allowNull: true});
  const area = useAnalyticsArea();

  return (source: InviteModalSource) =>
    trackAnalytics('growth.invite_cta_viewed', {organization, area, source});
}

interface InviteCtaViewTrackerProps {
  source: InviteModalSource;
}

/**
 * Records the view once each time it mounts. Next to an entry point that stays on
 * screen that is once per visit; inside a tooltip it is once per showing. For an
 * entry point inside a menu, call `useTrackInviteCtaViewed` when the menu opens.
 */
export function InviteCtaViewTracker({source}: InviteCtaViewTrackerProps) {
  const trackInviteCtaViewed = useTrackInviteCtaViewed();
  useTrackViewOnce(() => trackInviteCtaViewed(source));

  return null;
}
