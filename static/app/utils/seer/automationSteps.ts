import {useOrganization} from 'sentry/utils/useOrganization';

import {isTokenBilledSeerEnabled} from './isTokenBilledSeerEnabled';

/**
 * Token-billed orgs only get automatic Autofix runs through an agentic triage
 * cohort, so the stopping point does nothing for them without one.
 */
export function useShowAutomationSteps() {
  const organization = useOrganization();
  return (
    !isTokenBilledSeerEnabled(organization) || Boolean(organization.agenticTriageCohort)
  );
}
