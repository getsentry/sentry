import {useSubscription} from 'getsentry/hooks/useSubscription';

/**
 * Whether new projects can have Tracing selected by default: only orgs with no
 * pay-as-you-go budget, where extra spans can't cost money or use up what errors
 * need. False until the subscription loads.
 */
export function useTracingByDefaultEligibility(): boolean {
  const subscription = useSubscription();
  // No budget is 0 on legacy subscriptions and null on the billing platform.
  return !!subscription && !subscription.onDemandMaxSpend;
}
