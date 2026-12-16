import {OrganizationFixture} from 'sentry-fixture/organization';

import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';

import {DataCategory} from 'sentry/types/core';
import {DEFAULT_REPLAY_SAMPLE_RATES} from 'sentry/utils/replays/useReplaySampleRates';

import {OnDemandBudgetMode} from 'getsentry/types';

import {getReplaySampleRatesForSubscription} from './useReplaySampleRates';

const ON_ERROR_ONLY = {sessionSampleRate: 0, onErrorSampleRate: 1};

describe('getReplaySampleRatesForSubscription', () => {
  const organization = OrganizationFixture();

  function subscriptionWithReplays(reserved: number | null) {
    const subscription = SubscriptionFixture({organization, plan: 'am3_team'});
    subscription.categories.replays = MetricHistoryFixture({
      category: DataCategory.REPLAYS,
      reserved,
      prepaid: reserved ?? 0,
    });
    subscription.onDemandBudgets = {
      enabled: false,
      budgetMode: OnDemandBudgetMode.SHARED,
      sharedMaxBudget: 0,
      onDemandSpendUsed: 0,
    };
    return subscription;
  }

  it('returns the defaults while the subscription loads', () => {
    expect(getReplaySampleRatesForSubscription(null)).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });

  it('records only on errors with the included replays and no pay-as-you-go', () => {
    expect(getReplaySampleRatesForSubscription(subscriptionWithReplays(50))).toEqual(
      ON_ERROR_ONLY
    );
  });

  it('keeps the defaults with reserved replays above the included ones', () => {
    expect(getReplaySampleRatesForSubscription(subscriptionWithReplays(10_000))).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });

  it('keeps the defaults for unlimited replays', () => {
    expect(getReplaySampleRatesForSubscription(subscriptionWithReplays(-1))).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });

  it('keeps the defaults without a replays category', () => {
    expect(getReplaySampleRatesForSubscription(subscriptionWithReplays(null))).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });

  it('keeps the defaults with a shared pay-as-you-go budget', () => {
    const subscription = subscriptionWithReplays(50);
    subscription.onDemandBudgets = {
      enabled: true,
      budgetMode: OnDemandBudgetMode.SHARED,
      sharedMaxBudget: 100_00,
      onDemandSpendUsed: 0,
    };
    expect(getReplaySampleRatesForSubscription(subscription)).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });

  it('checks the replays budget with per-category pay-as-you-go', () => {
    const subscription = subscriptionWithReplays(50);
    subscription.onDemandBudgets = {
      enabled: true,
      budgetMode: OnDemandBudgetMode.PER_CATEGORY,
      budgets: {errors: 100_00},
      usedSpends: {},
    };
    expect(getReplaySampleRatesForSubscription(subscription)).toEqual(ON_ERROR_ONLY);

    subscription.onDemandBudgets.budgets = {errors: 100_00, replays: 10_00};
    expect(getReplaySampleRatesForSubscription(subscription)).toEqual(
      DEFAULT_REPLAY_SAMPLE_RATES
    );
  });
});
