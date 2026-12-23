import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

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

    expect(result.current).toBe(expected);
  });

  it('is not eligible before the subscription loads', () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: {},
      asyncDelay: new Promise(() => {}),
    });

    const {result} = renderHookWithProviders(useTracingByDefaultEligibility, {
      organization,
    });

    expect(result.current).toBe(false);
  });
});
