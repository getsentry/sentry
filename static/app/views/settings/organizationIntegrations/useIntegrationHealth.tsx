import {useMemo} from 'react';
import {useInfiniteQuery} from '@tanstack/react-query';

import type {Integration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getIntegrationStatus} from 'sentry/utils/integrationUtil';

/**
 * Whether Sentry could last reach and log in to an integration.
 */
export interface IntegrationHealth {
  firstFailedAt: string | null;
  integrationId: string;
  lastFailedAt: string | null;
  lastSuccessAt: string | null;
  /**
   * Why Sentry can't access the integration, such as `ip_allow_list`. Null when it can.
   */
  reason: string | null;
  requirement: string;
}

/**
 * The health of the organization's integrations, by integration id. Integrations that Sentry
 * hasn't checked yet are missing. A failed request also returns nothing: this only adds
 * information to pages that work without it.
 */
export function useIntegrationHealth(organization: Organization) {
  const enabled = organization.features.includes('integration-health');

  const result = useInfiniteQuery({
    ...apiOptions.asInfinite<IntegrationHealth[]>()(
      '/organizations/$organizationIdOrSlug/integrations/health/',
      {path: {organizationIdOrSlug: organization.slug}, staleTime: 0}
    ),
    enabled,
    retry: false,
  });
  useFetchAllPages({result, enabled});
  const {data} = result;

  const healthById = useMemo(() => getHealthById(data?.pages), [data]);

  return {healthById};
}

function getHealthById(pages: Array<{json: IntegrationHealth[]}> | undefined) {
  return new Map(
    pages
      ?.flatMap(page => page.json)
      .filter(health => health.requirement === 'access')
      .map(health => [health.integrationId, health])
  );
}

/**
 * Whether to tell people the integration isn't working. A disabled or uninstalled integration
 * already says so with its own status.
 */
export function isIntegrationBroken(
  integration: Integration,
  health: IntegrationHealth | undefined
) {
  return getIntegrationStatus(integration) === 'active' && !!health?.reason;
}
