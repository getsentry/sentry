import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {useBusinessTrialDaysLeft} from 'getsentry/overrides/useBusinessTrialDaysLeft';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

describe('useBusinessTrialDaysLeft', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    setMockDate(new Date('2021-03-03'));
  });

  afterEach(() => {
    resetMockDate();
  });

  it('counts the days left on a business trial', () => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({
        organization,
        trialPlan: 'am3_t',
        trialEnd: '2021-03-15',
        isEnterpriseTrial: false,
      })
    );

    const {result} = renderHookWithProviders(useBusinessTrialDaysLeft, {organization});

    expect(result.current).toBe(12);
  });

  it('is 0 on the last day of the trial', () => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, trialPlan: 'am3_t', trialEnd: '2021-03-03'})
    );

    const {result} = renderHookWithProviders(useBusinessTrialDaysLeft, {organization});

    expect(result.current).toBe(0);
  });

  it.each([
    ['without a trial', {trialPlan: null, trialEnd: null}],
    ['after the trial ends', {trialPlan: 'am3_t', trialEnd: '2021-03-01'}],
    [
      'for an enterprise trial',
      {trialPlan: 'am3_t', trialEnd: '2021-03-15', isEnterpriseTrial: true},
    ],
  ])('is null %s', (_, fields) => {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, ...fields})
    );

    const {result} = renderHookWithProviders(useBusinessTrialDaysLeft, {organization});

    expect(result.current).toBeNull();
  });
});
