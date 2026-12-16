import {useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * The current period's usage CSV: all the endpoint returns.
 */
type CurrentBillingHistory = {links: {csv: string}};

export function useCurrentBillingHistory() {
  const organization = useOrganization();

  const {
    data: history,
    isPending,
    isError,
  } = useQuery(
    apiOptions.as<CurrentBillingHistory>()(
      '/customers/$organizationIdOrSlug/history/current/',
      {path: {organizationIdOrSlug: organization.slug}, staleTime: 0}
    )
  );

  return {currentHistory: history ?? null, isPending, isError};
}
