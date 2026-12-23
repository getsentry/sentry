import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {useTracingByDefaultEligibility} from './useTracingByDefaultEligibility';

describe('useTracingByDefaultEligibility', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    SubscriptionStore.init();
  });

  it.each([
    {name: 'free org', isFree: true, trialPlan: null, payg: 0, expected: true},
    {name: 'trial org', isFree: false, trialPlan: 'am3_t', payg: 0, expected: true},
    {name: 'paid org', isFree: false, trialPlan: null, payg: 0, expected: false},
    {
      name: 'free org with PAYG',
      isFree: true,
      trialPlan: null,
      payg: 5000,
      expected: false,
    },
    {
      name: 'trial org with PAYG',
      isFree: false,
      trialPlan: 'am3_t',
      payg: 5000,
      expected: false,
    },
    {
      name: 'trial org with unlimited PAYG',
      isFree: false,
      trialPlan: 'am3_t',
      payg: -1,
      expected: false,
    },
  ])('returns $expected for a $name', ({isFree, trialPlan, payg, expected}) => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, isFree, trialPlan, onDemandMaxSpend: payg})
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
