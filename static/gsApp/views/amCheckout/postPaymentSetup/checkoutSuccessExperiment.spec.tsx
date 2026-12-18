import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {PlanDetailsLookupFixture} from 'getsentry-test/fixtures/planDetailsLookup';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {TrackingContextProvider} from '@sentry/scraps/trackingContext';

import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';

import {PreviewDataFixture} from 'getsentry/__fixtures__/previewData';
import {_resetExposureTracking, useExperiment} from 'getsentry/overrides/useExperiment';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

import {CheckoutSuccessExperiment} from './checkoutSuccessExperiment';

jest.mock('getsentry/utils/trackGetsentryAnalytics');

// Exposure is held until launch; these tests cover who is exposed once it is on.
jest.mock('./postPaymentSetupExperiment', () => ({
  ...jest.requireActual('./postPaymentSetupExperiment'),
  POST_PAYMENT_SETUP_EXPOSURE_ENABLED: true,
}));

const EXPERIMENT = 'post-payment-setup-experiment';

describe('CheckoutSuccessExperiment', () => {
  const controlOrganization = OrganizationFixture({
    experiments: {[EXPERIMENT]: 'control'},
  });
  const testOrganization = OrganizationFixture({
    features: [EXPERIMENT],
    experiments: {[EXPERIMENT]: 'active'},
  });
  const freeSubscription = SubscriptionFixture({
    organization: testOrganization,
    isFree: true,
  });
  const paidSubscription = SubscriptionFixture({
    organization: testOrganization,
    plan: 'am3_team',
    isFree: false,
  });
  const teamPlan = PlanDetailsLookupFixture('am3_team');
  const exposureUrl = `/organizations/${testOrganization.slug}/experiment-exposure/`;

  const defaultUser = ConfigStore.get('user');
  let exposureRequest: jest.Mock;

  beforeEach(() => {
    registerOverride('react-hook:use-experiment', useExperiment);
    _resetExposureTracking();
    exposureRequest = MockApiClient.addMockResponse({url: exposureUrl, method: 'POST'});
  });

  afterEach(() => {
    act(() => ConfigStore.set('user', defaultUser));
  });

  it('keeps the current screen for control and reports exposure', async () => {
    render(
      <CheckoutSuccessExperiment
        invoice={InvoiceFixture()}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={freeSubscription}
      />,
      {organization: controlOrganization}
    );

    expect(
      await screen.findByText('Pleasure doing business with you')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Set up my Team plan'})
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'View your subscription'})
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(exposureRequest).toHaveBeenCalledWith(
        exposureUrl,
        expect.objectContaining({
          data: {experimentName: EXPERIMENT, assignment: 'control'},
        })
      )
    );
    await waitFor(() =>
      expect(trackGetsentryAnalytics).toHaveBeenCalledWith(
        'checkout_success.viewed',
        expect.objectContaining({is_eligible: true, arm: 'control'})
      )
    );
    expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1);
  });

  it('welcomes the test arm, links to the setup page and reports exposure', async () => {
    render(
      <CheckoutSuccessExperiment
        invoice={InvoiceFixture()}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={freeSubscription}
      />,
      {organization: testOrganization}
    );

    expect(await screen.findByText('Welcome to Sentry Team')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Set up my Team plan'})).toHaveAttribute(
      'href',
      `/checkout/${testOrganization.slug}/setup/`
    );
    expect(screen.getByRole('button', {name: 'Edit plan'})).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'View your subscription'})
    ).not.toBeInTheDocument();

    await waitFor(() => expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1));
    expect(trackGetsentryAnalytics).toHaveBeenCalledWith(
      'checkout_success.viewed',
      expect.objectContaining({
        is_eligible: true,
        arm: 'active',
        is_immediate_charge: true,
        plan: 'am3_team',
      })
    );
    expect(exposureRequest).toHaveBeenCalledWith(
      exposureUrl,
      expect.objectContaining({data: {experimentName: EXPERIMENT, assignment: 'active'}})
    );
    expect(exposureRequest).toHaveBeenCalledTimes(1);
  });

  it('sends one click event for Set up my plan', async () => {
    const trackClick = jest.fn();
    render(
      <TrackingContextProvider value={trackClick}>
        <CheckoutSuccessExperiment
          invoice={InvoiceFixture()}
          basePlan={teamPlan}
          nextQueryParams={[]}
          previousSubscription={freeSubscription}
        />
      </TrackingContextProvider>,
      {organization: testOrganization}
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Set up my Team plan'})
    );
    expect(
      trackClick.mock.calls.filter(
        ([props]) => props.analyticsEventKey === 'checkout_success.set_up_plan_clicked'
      )
    ).toHaveLength(1);
  });

  it('sends no arm for an org without an experiment assignment', async () => {
    const unassignedOrganization = OrganizationFixture({features: [EXPERIMENT]});
    render(
      <CheckoutSuccessExperiment
        invoice={InvoiceFixture()}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={freeSubscription}
      />,
      {organization: unassignedOrganization}
    );

    await waitFor(() => expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1));
    expect(trackGetsentryAnalytics).toHaveBeenCalledWith(
      'checkout_success.viewed',
      expect.objectContaining({is_eligible: true, arm: undefined})
    );
  });

  it('shows staff their arm without counting their exposure', async () => {
    ConfigStore.set(
      'user',
      UserFixture({emails: [{email: 'staff@sentry.io', is_verified: true, id: '1'}]})
    );
    render(
      <CheckoutSuccessExperiment
        invoice={InvoiceFixture()}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={freeSubscription}
      />,
      {organization: testOrganization}
    );

    expect(await screen.findByText('Welcome to Sentry Team')).toBeInTheDocument();
    expect(exposureRequest).not.toHaveBeenCalled();
  });

  it('leaves out an org that was already paying', async () => {
    render(
      <CheckoutSuccessExperiment
        invoice={InvoiceFixture()}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={paidSubscription}
      />,
      {organization: testOrganization}
    );

    expect(
      await screen.findByText('Pleasure doing business with you')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Set up my Team plan'})
    ).not.toBeInTheDocument();
    expect(exposureRequest).not.toHaveBeenCalled();
    expect(trackGetsentryAnalytics).toHaveBeenCalledWith('checkout_success.viewed', {
      organization: testOrganization,
      is_eligible: false,
      is_immediate_charge: true,
      plan: 'am3_team',
      previous_plan: paidSubscription.plan,
    });
    expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1);
  });

  it('leaves out an upgrade that was scheduled rather than charged now', async () => {
    render(
      <CheckoutSuccessExperiment
        previewData={PreviewDataFixture({})}
        basePlan={teamPlan}
        nextQueryParams={[]}
        previousSubscription={freeSubscription}
      />,
      {organization: testOrganization}
    );

    expect(await screen.findByText(/^Consider it done/)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Set up my Team plan'})
    ).not.toBeInTheDocument();
    expect(exposureRequest).not.toHaveBeenCalled();
  });
});
