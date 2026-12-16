import {useMemo} from 'react';

import {DataCategory} from 'sentry/types/core';
import {defined} from 'sentry/utils/defined';
import {
  DEFAULT_REPLAY_SAMPLE_RATES,
  type ReplaySampleRates,
} from 'sentry/utils/replays/useReplaySampleRates';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {Subscription} from 'getsentry/types';
import {hasPaygBudgetForCategory} from 'getsentry/utils/billing';

/**
 * Replays that every paid and Developer plan includes.
 */
const INCLUDED_REPLAYS = 50;

const ON_ERROR_ONLY_REPLAY_SAMPLE_RATES: ReplaySampleRates = {
  sessionSampleRate: 0,
  onErrorSampleRate: 1,
};

/**
 * With only the included replays and no pay-as-you-go budget for replays, a session
 * sample rate above 0 uses up the quota on sessions without an error, and replays of
 * real errors get rate limited. Those plans record replays only on errors.
 */
export function getReplaySampleRatesForSubscription(
  subscription: Subscription | null
): ReplaySampleRates {
  if (!subscription) {
    return DEFAULT_REPLAY_SAMPLE_RATES;
  }
  const reserved = subscription.categories[DataCategory.REPLAYS]?.reserved;
  // Negative values mean unlimited or a reserved budget.
  if (!defined(reserved) || reserved < 0 || reserved > INCLUDED_REPLAYS) {
    return DEFAULT_REPLAY_SAMPLE_RATES;
  }
  if (hasPaygBudgetForCategory(subscription, DataCategory.REPLAYS)) {
    return DEFAULT_REPLAY_SAMPLE_RATES;
  }
  return ON_ERROR_ONLY_REPLAY_SAMPLE_RATES;
}

export function useReplaySampleRates(): ReplaySampleRates {
  const subscription = useSubscription();
  return useMemo(() => getReplaySampleRatesForSubscription(subscription), [subscription]);
}
