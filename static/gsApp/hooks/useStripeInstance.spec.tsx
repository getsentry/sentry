import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {useStripePublishKey} from 'getsentry/hooks/useStripeInstance';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

jest.mock('@stripe/stripe-js', () => ({
  loadStripe: jest.fn(() => Promise.resolve(null)),
}));

describe('useStripePublishKey', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    ConfigStore.set('getsentry.stripePublishKey', 'pk_live_config');
  });

  it('uses the client config key by default', () => {
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    const {result} = renderHookWithProviders(() => useStripePublishKey(), {organization});

    expect(result.current).toBe('pk_live_config');
  });

  it('uses the key of the Stripe account the organization is billed through', () => {
    SubscriptionStore.set(organization.slug, {
      ...SubscriptionFixture({organization}),
      stripePublishKey: 'pk_test_account',
    });

    const {result} = renderHookWithProviders(() => useStripePublishKey(), {organization});

    expect(result.current).toBe('pk_test_account');
  });
});
