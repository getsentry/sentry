import {getOverride} from 'sentry/overrideRegistry';

export interface ReplaySampleRates {
  onErrorSampleRate: number;
  sessionSampleRate: number;
}

export const DEFAULT_REPLAY_SAMPLE_RATES: ReplaySampleRates = {
  sessionSampleRate: 0.1,
  onErrorSampleRate: 1,
};

const useDefaultReplaySampleRates = () => DEFAULT_REPLAY_SAMPLE_RATES;

/**
 * Replay sample rates that onboarding snippets write into the user's SDK config.
 *
 * gsApp returns on-error-only rates for plans that have only the included replays,
 * so those replays go to sessions with an error. Self-hosted uses the defaults.
 */
export function useReplaySampleRates(): ReplaySampleRates {
  const useImpl =
    getOverride('react-hook:use-replay-sample-rates') ?? useDefaultReplaySampleRates; // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  return useImpl(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
}
