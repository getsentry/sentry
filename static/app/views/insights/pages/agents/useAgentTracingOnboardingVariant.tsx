import {useEffect, useEffectEvent} from 'react';

import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {AgentTracingOnboardingVariant} from 'sentry/utils/analytics/agentMonitoringAnalyticsEvents';
import {useOrganization} from 'sentry/utils/useOrganization';

interface UseAgentTracingOnboardingVariantOptions {
  page: 'agents' | 'conversations';
  project: Project | undefined;
}

/**
 * Picks the agent tracing empty state to show, and records one view per
 * project shown, so the two variants can be compared per project.
 */
export function useAgentTracingOnboardingVariant({
  page,
  project,
}: UseAgentTracingOnboardingVariantOptions): AgentTracingOnboardingVariant {
  const organization = useOrganization();
  const variant: AgentTracingOnboardingVariant = organization.features.includes(
    'agent-handoff-empty-states-agent-tracing'
  )
    ? 'agent_handoff'
    : 'legacy';

  // The organization and project objects are replaced on store updates, so
  // they are read when the event is sent instead of triggering the effect.
  const trackViewed = useEffectEvent(() => {
    if (!project) {
      return;
    }
    trackAnalytics('agent-monitoring.onboarding.viewed', {
      organization,
      page,
      platform: project.platform ?? 'unknown',
      project_id: project.id,
      variant,
    });
  });

  const projectId = project?.id;
  useEffect(() => {
    if (projectId) {
      trackViewed();
    }
  }, [projectId]);

  return variant;
}
