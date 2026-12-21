import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {TrackingContextProvider} from '@sentry/scraps/trackingContext';

import {registerOverride} from 'sentry/overrideRegistry';

import {_resetExposureTracking, useExperiment} from 'getsentry/overrides/useExperiment';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

import PostPaymentSetupPage from './postPaymentSetupPage';

jest.mock('getsentry/utils/trackGetsentryAnalytics');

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
    await waitFor(() =>
      expect(trackGetsentryAnalytics).toHaveBeenCalledWith('post_payment_setup.viewed', {
        organization,
        total_members: 1,
      })
    );
    expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1);
    expect(exposureRequest).not.toHaveBeenCalled();
  });

  it('sends one click event for each header link', async () => {
    const trackClick = jest.fn();
    const clicksOf = (key: string) =>
      trackClick.mock.calls.filter(([props]) => props.analyticsEventKey === key);
    render(
      <TrackingContextProvider value={trackClick}>
        <PostPaymentSetupPage />
      </TrackingContextProvider>,
      {organization, initialRouterConfig: {location: pageLocation}}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Go to issues'}));
    expect(clicksOf('post_payment_setup.go_to_issues_clicked')).toHaveLength(1);
  });

  it('sends one click event for Manage subscription', async () => {
    const trackClick = jest.fn();
    render(
      <TrackingContextProvider value={trackClick}>
        <PostPaymentSetupPage />
      </TrackingContextProvider>,
      {organization, initialRouterConfig: {location: pageLocation}}
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Manage subscription'})
    );
    const subscriptionClicks = trackClick.mock.calls.filter(
      ([props]) =>
        props.analyticsEventKey === 'post_payment_setup.manage_subscription_clicked'
    );
    expect(subscriptionClicks).toHaveLength(1);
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
    expect(trackGetsentryAnalytics).not.toHaveBeenCalled();
  });
});
