import {getOverride} from 'sentry/overrideRegistry';

function useNoTrial(): number | null {
  return null;
}

/**
 * Days left on the organization's business trial, or null without one. Billing
 * lives in getsentry, so self-hosted Sentry never has a trial.
 */
export function useBusinessTrialDaysLeft(): number | null {
  const hook = getOverride('react-hook:use-business-trial-days-left') ?? useNoTrial;
  return hook();
}
