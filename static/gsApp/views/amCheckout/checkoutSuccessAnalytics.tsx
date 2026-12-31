import {useEffect, useEffectEvent, useRef} from 'react';

import {canInvite} from 'sentry/components/modals/inviteMembersModal/useInviteModal';
import type {ScmMessagingProviderKey} from 'sentry/components/onboarding/scm/messagingProviders';
import type {Organization} from 'sentry/types/organization';
import {canManageIntegrations} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {Plan, Subscription} from 'getsentry/types';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';
import type {SetupTaskKey} from 'getsentry/views/amCheckout/postPaymentSetup/setupTasks';

export const viewSubscriptionButtonAnalytics = {
  analyticsEventKey: 'checkout_success.view_subscription_clicked',
  analyticsEventName: 'Checkout Success: View Subscription Clicked',
};

export const setUpPlanButtonAnalytics = {
  analyticsEventKey: 'checkout_success.set_up_plan_clicked',
  analyticsEventName: 'Checkout Success: Set Up Plan Clicked',
};

export const editPlanButtonAnalytics = {
  analyticsEventKey: 'checkout_success.edit_plan_clicked',
  analyticsEventName: 'Checkout Success: Edit Plan Clicked',
};

export const giveFeedbackButtonAnalytics = {
  analyticsEventKey: 'checkout_success.give_feedback_clicked',
  analyticsEventName: 'Checkout Success: Give Feedback Clicked',
};

export const manageSubscriptionButtonAnalytics = {
  analyticsEventKey: 'post_payment_setup.manage_subscription_clicked',
  analyticsEventName: 'Post Payment Setup: Manage Subscription Clicked',
};

export const goToIssuesButtonAnalytics = {
  analyticsEventKey: 'post_payment_setup.go_to_issues_clicked',
  analyticsEventName: 'Post Payment Setup: Go To Issues Clicked',
};

export function setupTaskButtonAnalytics({
  isDone,
  isPrimary,
  task,
}: {
  isDone: boolean;
  isPrimary: boolean;
  task: SetupTaskKey;
}) {
  return {
    analyticsEventKey: 'post_payment_setup.card_clicked',
    analyticsEventName: 'Post Payment Setup: Card Clicked',
    analyticsParams: {task, is_primary: isPrimary, card_state: isDone ? 'done' : 'todo'},
  };
}

export function setupTaskManageLinkAnalytics(task: SetupTaskKey) {
  return {
    analyticsEventKey: 'post_payment_setup.manage_clicked',
    analyticsEventName: 'Post Payment Setup: Manage Clicked',
    analyticsParams: {task},
  };
}

export function chatProviderButtonAnalytics(provider: ScmMessagingProviderKey) {
  return {
    analyticsEventKey: 'post_payment_setup.chat_provider_clicked',
    analyticsEventName: 'Post Payment Setup: Chat Provider Clicked',
    analyticsParams: {provider},
  };
}

export function trackSetupTaskLearnMore(organization: Organization, task: SetupTaskKey) {
  trackGetsentryAnalytics('post_payment_setup.learn_more_clicked', {organization, task});
}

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

/**
 * Sends `post_payment_setup.viewed` once per page load, with the member count the
 * page loaded with.
 */
export function PostPaymentSetupViewTracker() {
  const subscription = useSubscription();

  if (!subscription) {
    return null;
  }

  return <TrackPostPaymentSetupViewed totalMembers={subscription.totalMembers} />;
}

function TrackPostPaymentSetupViewed({totalMembers}: {totalMembers: number | null}) {
  const organization = useOrganization();
  useTrackOnce(() =>
    trackGetsentryAnalytics('post_payment_setup.viewed', {
      organization,
      total_members: totalMembers,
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
