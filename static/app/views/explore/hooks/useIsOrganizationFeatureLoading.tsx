import {useQuery} from '@tanstack/react-query';
import {useStore} from 'zustand';

import {getBootstrapOrganizationQueryOptions} from 'sentry/bootstrap/bootstrapRequests';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {defined} from 'sentry/utils/defined';
import {FeatureFlagOverrides} from 'sentry/utils/featureFlagOverrides';
import {useOrganization} from 'sentry/utils/useOrganization';

export function useIsOrganizationFeatureLoading(feature: string): boolean {
  const organization = useOrganization();
  const organizationLoading = useStore(OrganizationStore, state => state.loading);
  const {data: bootstrapOrganization, isPending: isBootstrapOrganizationPending} =
    useQuery(getBootstrapOrganizationQueryOptions(organization.slug));

  // The bootstrap query returns raw API org data, while useOrganization reads
  // the OrganizationStore value after FeatureFlagOverrides.loadOrg mutates it.
  // Apply stored feature flag overrides before comparing these two sources.
  const bootstrapOrganizationHasFeature = bootstrapOrganization
    ? FeatureFlagOverrides.singleton()
        .getEnabledFeatureFlagList(bootstrapOrganization)
        .includes(feature)
    : undefined;

  return (
    organizationLoading ||
    isBootstrapOrganizationPending ||
    (defined(bootstrapOrganizationHasFeature) &&
      bootstrapOrganizationHasFeature !== organization.features.includes(feature))
  );
}
