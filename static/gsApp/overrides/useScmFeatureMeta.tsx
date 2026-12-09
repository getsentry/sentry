import {useEffect, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {
  FALLBACK_FEATURE_META,
  type UseScmFeatureMetaResult,
} from 'sentry/components/onboarding/scm/useScmFeatureMeta';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {BillingConfigTier} from 'getsentry/constants';
import type {BillingConfig} from 'getsentry/types';

type BuildScmFeatureMeta =
  typeof import('getsentry/overrides/scmFeatureMeta').buildScmFeatureMeta;

function loadBuildScmFeatureMeta(): Promise<BuildScmFeatureMeta> {
  return import('getsentry/overrides/scmFeatureMeta').then(
    module => module.buildScmFeatureMeta
  );
}

// The enum's module is not needed on every page, this hook's module is
const DEFAULT_TIER = 'default' satisfies `${BillingConfigTier.DEFAULT}`;

/**
 * gsApp implementation of `useScmFeatureMeta`. Sources free-plan volume strings
 * from the default-tier billing-config response so the SCM onboarding cards stay
 * aligned with the actual free-plan limits. Reports isLoading while the request
 * is in flight, and falls back to the OSS static copy on error.
 *
 * The volume formatting is fetched when the hook is first used: the hook is
 * registered on every page, the onboarding cards are on one.
 */
export function useScmFeatureMeta(): UseScmFeatureMetaResult {
  const organization = useOrganization();
  // undefined while the formatting loads, null when it could not be loaded
  const [build, setBuild] = useState<BuildScmFeatureMeta | null>();
  const {data: billingConfig, isLoading} = useQuery({
    ...apiOptions.as<BillingConfig>()(
      '/customers/$organizationIdOrSlug/billing-config/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {tier: DEFAULT_TIER},
        staleTime: Infinity,
      }
    ),
    retry: false,
  });

  useEffect(() => {
    let isActive = true;
    loadBuildScmFeatureMeta().then(
      loaded => {
        if (isActive) {
          setBuild(() => loaded);
        }
      },
      () => {
        if (isActive) {
          setBuild(null);
        }
      }
    );
    return () => {
      isActive = false;
    };
  }, []);

  if (!billingConfig) {
    return {meta: FALLBACK_FEATURE_META, isLoading};
  }
  if (build === undefined) {
    return {meta: FALLBACK_FEATURE_META, isLoading: true};
  }

  return {meta: build?.(billingConfig) ?? FALLBACK_FEATURE_META, isLoading: false};
}
