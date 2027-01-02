import {useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

export interface ReplaySampleRates {
  onErrorSampleRate: number;
  sessionSampleRate: number;
}

interface SdkDefaults {
  replaysOnErrorSampleRate: number;
  replaysSessionSampleRate: number;
}

export const DEFAULT_REPLAY_SAMPLE_RATES: ReplaySampleRates = {
  sessionSampleRate: 0.1,
  onErrorSampleRate: 1,
};

/**
 * Replay sample rates that onboarding snippets write into the user's SDK config.
 *
 * The server picks them from the organization's plan: plans with only the included
 * replays record replays only on errors. The defaults apply while the request loads
 * or when it fails.
 */
export function useReplaySampleRates(): ReplaySampleRates {
  const organization = useOrganization();
  const {data} = useQuery({
    ...apiOptions.as<SdkDefaults>()(
      '/organizations/$organizationIdOrSlug/sdk-defaults/',
      {path: {organizationIdOrSlug: organization.slug}, staleTime: 5 * 60_000}
    ),
    retry: false,
  });
  return useMemo(
    () =>
      data
        ? {
            sessionSampleRate: data.replaysSessionSampleRate,
            onErrorSampleRate: data.replaysOnErrorSampleRate,
          }
        : DEFAULT_REPLAY_SAMPLE_RATES,
    [data]
  );
}
