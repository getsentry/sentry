import {OrganizationFixture} from 'sentry-fixture/organization';

import {CustomerUsageFixture} from 'getsentry-test/fixtures/customerUsage';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {Container} from '@sentry/scraps/layout';

import {DataCategory} from 'sentry/types/core';
import {SecondaryNavigationContextProvider} from 'sentry/views/navigation/secondaryNavigationContext';

import {UNLIMITED_RESERVED} from 'getsentry/constants';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {Subscription} from 'getsentry/types';
import {UsageOverview} from 'getsentry/views/subscriptionPage/usageOverview';

describe('UsageOverview', () => {
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({
    organization,
    plan: 'am3_business',
    onDemandPeriodStart: '2021-05-02',
    onDemandPeriodEnd: '2021-06-01',
  });
  const usageData = CustomerUsageFixture();
  const csv = `https://sentry.io/organizations/${organization.slug}/billing/contracts/4/export/`;

  function renderUsageOverview(
    options: Parameters<typeof render>[1] = {},
    activeSubscription: Subscription = subscription
  ) {
    jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1400);

    return render(
      <Container containerType="inline-size">
        <UsageOverview
          subscription={activeSubscription}
          organization={organization}
          usageData={usageData}
        />
      </Container>,
      {additionalWrapper: SecondaryNavigationContextProvider, ...options}
    );
  }

  beforeEach(() => {
    jest.restoreAllMocks();
    organization.features = ['seer-billing'];
    organization.access = ['org:billing'];
    SubscriptionStore.set(organization.slug, subscription);
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: {links: {csv}},
    });
  });

  it("downloads the current period's CSV", async () => {
    jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1400);
    const open = jest.spyOn(window, 'open').mockImplementation(() => null);

    render(
      <Container containerType="inline-size">
        <UsageOverview
          subscription={subscription}
          organization={organization}
          usageData={usageData}
        />
      </Container>,
      {additionalWrapper: SecondaryNavigationContextProvider}
    );

    const download = await screen.findByRole('button', {name: 'Download as CSV'});
    await waitFor(() => expect(download).toBeEnabled());
    await userEvent.click(download);

    expect(open).toHaveBeenCalledWith(csv, '_blank');
  });

  it('renders actions for billing users', async () => {
    renderUsageOverview();

    await screen.findByRole('heading', {name: 'Usage: May 2 - Jun 1, 2021'});
    expect(screen.getByRole('button', {name: 'View all usage'})).toHaveAttribute(
      'href',
      '/settings/org-slug/billing/usage/'
    );
    expect(screen.getByRole('button', {name: 'Download as CSV'})).toBeInTheDocument();
  });

  it('points "View all usage" at Stats & Usage for platform orgs', async () => {
    const migratedSubscription = SubscriptionFixture({
      organization,
      plan: 'am3_business',
      onDemandPeriodStart: '2021-05-02',
      onDemandPeriodEnd: '2021-06-01',
      hasMigratedToBillingPlatform: true,
    });
    SubscriptionStore.set(organization.slug, migratedSubscription);

    renderUsageOverview({}, migratedSubscription);

    await screen.findByRole('heading', {name: 'Usage: May 2 - Jun 1, 2021'});
    expect(screen.getByRole('button', {name: 'View all usage'})).toHaveAttribute(
      'href',
      '/settings/org-slug/stats/'
    );
  });

  it('does not render actions for non-billing users', async () => {
    organization.access = [];
    renderUsageOverview();

    await screen.findByRole('heading', {name: 'Usage: May 2 - Jun 1, 2021'});
    expect(
      screen.queryByRole('button', {name: 'View all usage'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Download as CSV'})
    ).not.toBeInTheDocument();
  });

  it('opens panel based with no query params', async () => {
    renderUsageOverview();

    await screen.findByRole('heading', {name: 'Errors'});
  });

  it('opens panel based on query params', async () => {
    renderUsageOverview({
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: DataCategory.REPLAYS},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Replays'});
    expect(screen.queryByRole('heading', {name: 'Errors'})).not.toBeInTheDocument();
  });

  it('defaults to last selected when query param is invalid', async () => {
    const onNuqsUrlUpdate = jest.fn();
    const {router} = renderUsageOverview({
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: 'transactions'},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Errors'});
    expect(screen.queryByRole('heading', {name: 'Transactions'})).not.toBeInTheDocument();
    await waitFor(() => expect(router.location.query.product).toBe(DataCategory.ERRORS));
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'replace'})})
    );
  });

  it('selects gifted-only product from URL query parameter', async () => {
    const originalMonitorSeats = subscription.categories.monitorSeats;
    subscription.categories.monitorSeats = {
      ...subscription.categories.monitorSeats!,
      reserved: 0,
      free: 1,
      prepaid: 1,
    };
    renderUsageOverview({
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: DataCategory.MONITOR_SEATS},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Cron Monitors'});
    expect(screen.queryByRole('heading', {name: 'Errors'})).not.toBeInTheDocument();
    subscription.categories.monitorSeats = originalMonitorSeats;
  });

  it('does not select product from URL when no quota at all', async () => {
    const originalMonitorSeats = subscription.categories.monitorSeats;
    subscription.categories.monitorSeats = {
      ...subscription.categories.monitorSeats!,
      reserved: 0,
      free: 0,
      prepaid: 0,
    };
    renderUsageOverview({
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: DataCategory.MONITOR_SEATS},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Errors'});
    expect(
      screen.queryByRole('heading', {name: 'Cron Monitors'})
    ).not.toBeInTheDocument();
    subscription.categories.monitorSeats = originalMonitorSeats;
  });

  it('selects product with softCapType from URL query parameter', async () => {
    const originalMonitorSeats = subscription.categories.monitorSeats;
    subscription.categories.monitorSeats = {
      ...subscription.categories.monitorSeats!,
      reserved: 0,
      free: 0,
      prepaid: 0,
      softCapType: 'TRUE_FORWARD',
    };
    renderUsageOverview({
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: DataCategory.MONITOR_SEATS},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Cron Monitors'});
    expect(screen.queryByRole('heading', {name: 'Errors'})).not.toBeInTheDocument();
    subscription.categories.monitorSeats = originalMonitorSeats;
  });

  it('selects product from URL when category has unlimited prepaid (UNLIMITED_RESERVED sentinel)', async () => {
    const originalMonitorSeats = subscription.categories.monitorSeats;
    subscription.categories.monitorSeats = {
      ...subscription.categories.monitorSeats!,
      reserved: UNLIMITED_RESERVED,
      free: 0,
      prepaid: UNLIMITED_RESERVED,
      softCapType: null,
    };
    renderUsageOverview({
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/subscription/usage-overview',
          query: {product: DataCategory.MONITOR_SEATS},
        },
      },
    });

    await screen.findByRole('heading', {name: 'Cron Monitors'});
    expect(screen.queryByRole('heading', {name: 'Errors'})).not.toBeInTheDocument();
    subscription.categories.monitorSeats = originalMonitorSeats;
  });

  it('can switch panel by clicking table rows', async () => {
    const onNuqsUrlUpdate = jest.fn();
    const {router} = renderUsageOverview({onNuqsUrlUpdate});

    await screen.findByRole('heading', {name: 'Errors'});
    expect(screen.queryByRole('heading', {name: 'Replays'})).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'View Replays usage'}));
    await screen.findByRole('heading', {name: 'Replays'});
    expect(screen.queryByRole('heading', {name: 'Errors'})).not.toBeInTheDocument();
    await waitFor(() => expect(router.location.query.product).toBe(DataCategory.REPLAYS));
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'replace'})})
    );
  });
});
