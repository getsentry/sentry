import {useSubscription} from 'getsentry/hooks/useSubscription';
import {isTrial} from 'getsentry/utils/billing';

/**
 * Whether new projects can have Tracing selected by default: trial and free orgs
 * with no pay-as-you-go budget. With a budget, the extra spans could cost money
 * and use up what errors need. False until the subscription loads.
 */
export function useTracingByDefaultEligibility(): boolean {
  const subscription = useSubscription();
  if (!subscription) {
    return false;
  }
  return (
    (isTrial(subscription) || subscription.isFree) && subscription.onDemandMaxSpend === 0
  );
}
