import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {registerOverride} from 'sentry/overrideRegistry';

import {_resetExposureTracking, useExperiment} from 'getsentry/overrides/useExperiment';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import PostPaymentSetupPage from './postPaymentSetupPage';

const EXPERIMENT = 'post-payment-setup-experiment';

describe('PostPaymentSetupPage', () => {
  const organization = OrganizationFixture({
    features: [EXPERIMENT],
    experiments: {[EXPERIMENT]: 'active'},
  });
  const pageLocation = {pathname: `/checkout/${organization.slug}/setup/`};

  let exposureRequest: jest.Mock;

  beforeEach(() => {
    // The invite card reads the member count from the subscription, and the chat
    // card waits for it and the billing config before it renders its plan gate.
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-config/`,
      body: BillingConfigFixture(PlanTier.AM3),
    });
    registerOverride('react-hook:use-experiment', useExperiment);
    _resetExposureTracking();
    exposureRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/experiment-exposure/`,
      method: 'POST',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/config/integrations/`,
      body: {providers: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
    });
  });

  it('shows the setup cards and the header links to an org in the experiment', async () => {
    render(<PostPaymentSetupPage />, {
      organization,
      initialRouterConfig: {location: pageLocation},
    });

    expect(
      await screen.findByRole('button', {name: 'Invite Teammates'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Manage subscription'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/billing/overview/`
    );
    expect(screen.getByRole('button', {name: 'Go to issues'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/issues/`
    );
    expect(exposureRequest).not.toHaveBeenCalled();
  });

  it('sends an org outside the experiment to its billing overview', async () => {
    const {router} = render(<PostPaymentSetupPage />, {
      organization: OrganizationFixture(),
      initialRouterConfig: {location: pageLocation},
    });

    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/settings/${organization.slug}/billing/overview/`
      )
    );
  });
});
