import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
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
    // The invite card reads the org's member count from the subscription.
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
    registerOverride('react-hook:use-experiment', useExperiment);
    _resetExposureTracking();
    exposureRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/experiment-exposure/`,
      method: 'POST',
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
