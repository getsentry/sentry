import {useSubscription} from 'getsentry/hooks/useSubscription';
import {getTrialDaysLeft, isBusinessTrial} from 'getsentry/utils/billing';

/**
 * Days left on the organization's business trial: 0 on its last day, and null
 * when there is no business trial or it has ended.
 */
export function useBusinessTrialDaysLeft(): number | null {
  const subscription = useSubscription();
  if (!subscription?.trialEnd || !isBusinessTrial(subscription)) {
    return null;
  }
  const daysLeft = getTrialDaysLeft(subscription);
  // Math.max turns the -0 of the last day into 0.
  return daysLeft >= 0 ? Math.max(daysLeft, 0) : null;
}
