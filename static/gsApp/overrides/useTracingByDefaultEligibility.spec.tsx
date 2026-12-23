import {OrganizationFixture} from 'sentry-fixture/organization';

import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {UNLIMITED_ONDEMAND} from 'getsentry/constants';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {useTracingByDefaultEligibility} from './useTracingByDefaultEligibility';

describe('useTracingByDefaultEligibility', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    SubscriptionStore.init();
  });

  it.each([
    {name: 'no budget', budget: 0, expected: true},
    // The billing platform sends null, which the Subscription type doesn't include.
    {
      name: 'no budget on the billing platform',
      budget: null as unknown as number,
      expected: true,
    },
    {name: 'a budget', budget: 5000, expected: false},
    {name: 'an unlimited budget', budget: UNLIMITED_ONDEMAND, expected: false},
  ])('returns $expected for an org with $name', ({budget, expected}) => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, onDemandMaxSpend: budget})
    );

    const {result} = renderHookWithProviders(useTracingByDefaultEligibility, {
      organization,
    });

    expect(result.current).toEqual({isEligible: expected, isPending: false});
  });

  it.each([DataCategory.SPANS, DataCategory.SPANS_INDEXED, DataCategory.TRANSACTIONS])(
    'leaves out an org with a soft cap on %s',
    category => {
      SubscriptionStore.set(
        organization.slug,
        SubscriptionFixture({
          organization,
          onDemandMaxSpend: 0,
          categories: {
            [category]: MetricHistoryFixture({category, softCapType: 'TRUE_FORWARD'}),
          },
        })
      );

      const {result} = renderHookWithProviders(useTracingByDefaultEligibility, {
        organization,
      });

      expect(result.current).toEqual({isEligible: false, isPending: false});
    }
  );

  it('is pending until the subscription loads', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization, onDemandMaxSpend: 0}),
    });

    const {result} = renderHookWithProviders(useTracingByDefaultEligibility, {
      organization,
    });

    expect(result.current).toEqual({isEligible: false, isPending: true});
    await waitFor(() =>
      expect(result.current).toEqual({isEligible: true, isPending: false})
    );
  });

  it('stays not eligible once the subscription fails to load', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      statusCode: 500,
      body: {},
    });

    const {result} = renderHookWithProviders(useTracingByDefaultEligibility, {
      organization,
    });

    await waitFor(() =>
      expect(result.current).toEqual({isEligible: false, isPending: false})
    );
    act(() =>
      SubscriptionStore.set(
        organization.slug,
        SubscriptionFixture({organization, onDemandMaxSpend: 0})
      )
    );
    expect(result.current).toEqual({isEligible: false, isPending: false});
  });
});
