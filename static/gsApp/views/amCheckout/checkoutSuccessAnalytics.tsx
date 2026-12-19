import {useEffect, useEffectEvent, useRef} from 'react';

import {canInvite} from 'sentry/components/modals/inviteMembersModal/useInviteModal';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {Plan, Subscription} from 'getsentry/types';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

export const viewSubscriptionButtonAnalytics = {
  analyticsEventKey: 'checkout_success.view_subscription_clicked',
  analyticsEventName: 'Checkout Success: View Subscription Clicked',
};

export const setUpPlanButtonAnalytics = {
  analyticsEventKey: 'checkout_success.set_up_plan_clicked',
  analyticsEventName: 'Checkout Success: Set Up Plan Clicked',
};

interface CheckoutSuccessViewTrackerProps {
  isEligible: boolean;
  isImmediateCharge: boolean;
  previousSubscription: Subscription;
  /**
   * The org's experiment assignment, if it has one. Sent only for eligible orgs.
   */
  arm?: string;
  plan?: Plan;
}

/**
 * Sends `checkout_success.viewed` once, as soon as the screen shows. Orgs in the
 * experiment also send their arm and what the user could do next.
 */
export function CheckoutSuccessViewTracker({
  arm,
  isEligible,
  isImmediateCharge,
  plan,
  previousSubscription,
}: CheckoutSuccessViewTrackerProps) {
  const organization = useOrganization();

  useTrackOnce(() =>
    trackGetsentryAnalytics('checkout_success.viewed', {
      organization,
      is_eligible: isEligible,
      is_immediate_charge: isImmediateCharge,
      plan: plan?.id,
      previous_plan: previousSubscription.plan,
      ...(isEligible && {
        arm,
        total_members: previousSubscription.totalMembers,
        can_invite: canInvite(organization),
        can_install_integrations: canManageIntegrations(organization),
      }),
    })
  );

  return null;
}

function useTrackOnce(track: () => void) {
  const hasTracked = useRef(false);
  const trackOnMount = useEffectEvent(track);

  useEffect(() => {
    // Strict mode mounts twice; the ref keeps it to one event.
    if (hasTracked.current) {
      return;
    }
    hasTracked.current = true;
    trackOnMount();
  }, []);
}
