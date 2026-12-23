import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {getOverride} from 'sentry/overrideRegistry';
import type {PlatformKey} from 'sentry/types/platform';
import {useExperiment} from 'sentry/utils/useExperiment';

import {DEFAULT_SCM_FEATURES, TRACING_BY_DEFAULT_PLATFORMS} from './scmPlatformHelpers';

const DEFAULT_FEATURES_WITH_TRACING = [
  ...DEFAULT_SCM_FEATURES,
  ProductSolution.PERFORMANCE_MONITORING,
];

const ELIGIBILITY_OVERRIDE = 'react-hook:use-tracing-by-default-eligibility';

const useNeverEligible = () => false;

/**
 * The products selected for a platform until the user changes the selection.
 * Hosts keep an untouched selection `undefined` and resolve it with this hook,
 * so the cards, analytics, and setup docs all use the same default.
 */
export function useScmDefaultFeatures(
  platformKey: PlatformKey | undefined
): ProductSolution[] {
  // oxlint-disable-next-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const useEligibility = getOverride(ELIGIBILITY_OVERRIDE) ?? useNeverEligible;
  const isOrgEligible = useEligibility(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const canDefaultToTracing =
    isOrgEligible && !!platformKey && TRACING_BY_DEFAULT_PLATFORMS.has(platformKey);

  // Both arms must be limited to the orgs and platforms the default can change.
  const {inExperiment} = useExperiment({
    feature: 'onboarding-tracing-by-default',
    reportExposure: canDefaultToTracing,
  });

  return canDefaultToTracing && inExperiment
    ? DEFAULT_FEATURES_WITH_TRACING
    : DEFAULT_SCM_FEATURES;
}
