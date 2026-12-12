import {apiOptions} from 'sentry/utils/api/apiOptions';

import type {CurrentAnomaliesResponse, CurrentAnomaly, EvaluationResponse} from './types';

export const ANOMALY_REFETCH_INTERVAL_MS = 60_000;

export function currentAnomaliesQueryOptions(organizationSlug: string) {
  return apiOptions.as<CurrentAnomaliesResponse>()(
    '/organizations/$organizationIdOrSlug/anomaly-detection/anomaly/current/',
    {
      path: {organizationIdOrSlug: organizationSlug},
      query: {per_page: 100},
      staleTime: 30_000,
    }
  );
}

export function anomalyEvaluationQueryOptions(
  organizationSlug: string,
  anomaly: Pick<CurrentAnomaly, 'projectId' | 'environment' | 'detectedAt' | 'evidence'>
) {
  return apiOptions.as<EvaluationResponse>()(
    '/organizations/$organizationIdOrSlug/anomaly-detection/series/evaluate/',
    {
      path: {organizationIdOrSlug: organizationSlug},
      query: {
        projectId: anomaly.projectId,
        environment: anomaly.environment,
        signal: anomaly.evidence.signal,
        metric: anomaly.evidence.metric,
        dimensionValue: anomaly.evidence.dimensionValue ?? '',
        detectedAt: anomaly.detectedAt,
      },
      staleTime: 60_000,
    }
  );
}
