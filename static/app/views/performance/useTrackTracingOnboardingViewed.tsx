import {useEffect, useEffectEvent} from 'react';

import {withPerformanceOnboarding} from 'sentry/data/platformCategories';
import type {Organization} from 'sentry/types/organization';
import type {PlatformKey} from 'sentry/types/platform';
import type {PlatformIntegration, Project} from 'sentry/types/project';

import {
  traceAnalytics,
  type TracingEmptyStateVariant,
} from './traceDetails/traceAnalytics';

interface UseTrackTracingOnboardingViewedOptions {
  currentPlatform: PlatformIntegration | undefined;
  /**
   * Whether the setup docs and the project's DSN have loaded.
   */
  isReady: boolean;
  organization: Organization;
  project: Project;
  supportsPerformance: boolean;
  variant: TracingEmptyStateVariant;
}

/**
 * Records one view of a tracing empty state per project shown.
 */
export function useTrackTracingOnboardingViewed({
  currentPlatform,
  isReady,
  organization,
  project,
  supportsPerformance,
  variant,
}: UseTrackTracingOnboardingViewedOptions) {
  const platformId = currentPlatform?.id;

  // The organization object is replaced on every store update, so it is read
  // when the event is sent instead of triggering the effect.
  const trackViewed = useEffectEvent((platform: PlatformKey, projectId: string) =>
    traceAnalytics.trackTracingOnboarding(organization, {
      platform,
      project_id: projectId,
      supports_onboarding_checklist: withPerformanceOnboarding.has(platform),
      supports_performance: supportsPerformance,
      variant,
    })
  );

  useEffect(() => {
    if (!isReady || !platformId) {
      return;
    }
    trackViewed(platformId, project.id);
  }, [isReady, platformId, project.id]);
}
