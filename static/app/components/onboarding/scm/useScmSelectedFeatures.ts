import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {getOverride} from 'sentry/overrideRegistry';
import type {Repository} from 'sentry/types/integrations';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import {useExperiment} from 'sentry/utils/useExperiment';

import {DEFAULT_SCM_FEATURES, TRACING_BY_DEFAULT_PLATFORMS} from './scmPlatformHelpers';
import {useScmResolvedPlatform} from './useScmResolvedPlatform';

const DEFAULT_FEATURES_WITH_TRACING = [
  ...DEFAULT_SCM_FEATURES,
  ProductSolution.PERFORMANCE_MONITORING,
];

const ELIGIBILITY_OVERRIDE = 'react-hook:use-tracing-by-default-eligibility';

const useNeverEligible = () => false;

interface UseScmSelectedFeaturesParams {
  /**
   * The user's own selection, or undefined while they have not changed it.
   */
  selectedFeatures: ProductSolution[] | undefined;
  selectedPlatform: OnboardingSelectedSDK | undefined;
  selectedRepository: Repository | undefined;
}

/**
 * The features to show and submit: the user's own selection or, until they change
 * it, the default for the active platform and organization. The cards, analytics,
 * and setup docs all read it here so they agree on the default.
 */
export function useScmSelectedFeatures({
  selectedFeatures,
  selectedPlatform,
  selectedRepository,
}: UseScmSelectedFeaturesParams): ProductSolution[] {
  const {currentPlatformKey} = useScmResolvedPlatform({
    selectedPlatform,
    selectedRepository,
  });
  // oxlint-disable-next-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const useEligibility = getOverride(ELIGIBILITY_OVERRIDE) ?? useNeverEligible;
  const isOrgEligible = useEligibility(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const canDefaultToTracing =
    isOrgEligible &&
    !selectedFeatures &&
    !!currentPlatformKey &&
    TRACING_BY_DEFAULT_PLATFORMS.has(currentPlatformKey);

  // Both arms must be limited to selections the default can change.
  const {inExperiment} = useExperiment({
    feature: 'onboarding-tracing-by-default',
    reportExposure: canDefaultToTracing,
  });

  if (selectedFeatures) {
    return selectedFeatures;
  }
  return canDefaultToTracing && inExperiment
    ? DEFAULT_FEATURES_WITH_TRACING
    : DEFAULT_SCM_FEATURES;
}
