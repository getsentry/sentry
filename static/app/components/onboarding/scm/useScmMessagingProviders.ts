import {useQueries} from '@tanstack/react-query';

import type {
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  SCM_MESSAGING_PROVIDER_KEYS,
  type ScmMessagingProviderKey,
} from './messagingProviders';
import {useScmMessagingIntegrationsQuery} from './useScmMessagingIntegrationsQuery';

export type ScmMessagingResolvedProvider = {
  provider: IntegrationProvider;
  providerKey: ScmMessagingProviderKey;
};

export function isIntegrationActive(integration: OrganizationIntegration): boolean {
  return (
    integration.status === 'active' &&
    integration.organizationIntegrationStatus === 'active'
  );
}

function isCuratedProvider(key: string): key is ScmMessagingProviderKey {
  return SCM_MESSAGING_PROVIDER_KEYS.some(providerKey => providerKey === key);
}

/**
 * The curated messaging providers this install offers.
 */
export function useScmMessagingProviderConfigs() {
  const organization = useOrganization();

  return useQueries({
    queries: SCM_MESSAGING_PROVIDER_KEYS.map(providerKey =>
      apiOptions.as<{providers: IntegrationProvider[]}>()(
        '/organizations/$organizationIdOrSlug/config/integrations/',
        {
          path: {organizationIdOrSlug: organization.slug},
          query: {provider_key: providerKey},
          staleTime: Infinity,
        }
      )
    ),
    // Keeps SCM_MESSAGING_PROVIDER_KEYS' order, and skips providers this install doesn't offer.
    combine: results => ({
      providers: results.flatMap((result, index): ScmMessagingResolvedProvider[] => {
        const provider = result.data?.providers[0];
        return provider
          ? [{providerKey: SCM_MESSAGING_PROVIDER_KEYS[index]!, provider}]
          : [];
      }),
      isPending: results.some(result => result.isPending),
      isError: results.some(result => result.isError),
    }),
  });
}

/**
 * The curated messaging providers the org can install, and the first of their
 * integrations it already has.
 */
export function useScmMessagingProviders() {
  const integrationsQuery = useScmMessagingIntegrationsQuery();
  const providerQueries = useScmMessagingProviderConfigs();

  return {
    providers: providerQueries.providers,
    activeIntegration: integrationsQuery.data?.find(
      integration =>
        isCuratedProvider(integration.provider.key) && isIntegrationActive(integration)
    ),
    isPending: integrationsQuery.isPending || providerQueries.isPending,
    // Only a failed first load: a failed refetch keeps the cached data.
    isError: integrationsQuery.isLoadingError || providerQueries.isError,
  };
}
