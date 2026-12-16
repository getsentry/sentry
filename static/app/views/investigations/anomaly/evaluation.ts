import {queryOptions, skipToken} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {RequestError} from 'sentry/utils/requestError/requestError';

import type {Anomaly, Evaluation, Series} from './types';

export function evaluationOptions(
  organizationIdOrSlug: string,
  anomaly: Anomaly,
  series: Series | null
) {
  return queryOptions({
    ...apiOptions.as<Evaluation>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/series/evaluate/',
      {
        path: series && anomaly.detectedAt ? {organizationIdOrSlug} : skipToken,
        query: {
          ...series,
          projectId: anomaly.projectId,
          detectedAt: anomaly.detectedAt ?? undefined,
          startedAt: anomaly.evidence.startedAt ?? undefined,
        },
        staleTime: 150_000,
      }
    ),
    // Each replay scans the project. Stop refreshing once the fixed window is full.
    refetchInterval: ({state}) => {
      const replay = state.data?.json;
      return !state.error &&
        replay &&
        Date.parse(replay.replayedTo) < Date.parse(replay.displayEnd)
        ? 150_000
        : false;
    },
    retry: false,
  });
}

export function replayRetry(result: {error: Error | null; refetch: () => void}) {
  if (
    !result.error ||
    (result.error instanceof RequestError &&
      [400, 403, 404].includes(result.error.status ?? 0))
  ) {
    return;
  }
  return result.refetch;
}
