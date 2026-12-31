import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingStatFixture} from 'getsentry-test/fixtures/billingStat';
import {CustomerUsageFixture} from 'getsentry-test/fixtures/customerUsage';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {UsageTotalFixture} from 'getsentry-test/fixtures/usageTotal';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';
import {OrganizationContext} from 'sentry/utils/organizationContext';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {UsageCharts} from 'getsentry/views/subscriptionPage/usageOverview/components/charts';

describe('UsageCharts', () => {
  const organization = OrganizationFixture();
  const totals = UsageTotalFixture({
    accepted: 50,
    dropped: 10,
    droppedOverQuota: 5,
    droppedSpikeProtection: 2,
    droppedOther: 3,
  });
  const stats = [BillingStatFixture()];

  beforeEach(() => {
    organization.features = [];
  });

  it('renders', async () => {
    const subscription = SubscriptionFixture({organization});
    subscription.categories.errors = {...subscription.categories.errors!, usage: 50};
    SubscriptionStore.set(organization.slug, subscription);
    const usageData = CustomerUsageFixture({
      totals: {[DataCategory.ERRORS]: totals},
      stats: {[DataCategory.ERRORS]: stats},
    });
    await act(async () => {
      render(
        <OrganizationContext value={organization}>
          <UsageCharts
            subscription={subscription}
            usageData={usageData}
            selectedProduct={DataCategory.ERRORS}
            organization={organization}
          />
        </OrganizationContext>
      );

      // filter values are asynchronously persisted
      await tick();
    });

    expect(screen.getByText('Current Usage Period')).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Total ingested'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Accepted 50 83%'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Total Dropped 10 17%'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Over Quota 5 8%'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Spike Protection 2 3%'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Other 3 5%'})).toBeInTheDocument();
  });

  it('pushes the selected chart type to the URL', async () => {
    const subscription = SubscriptionFixture({organization});
    subscription.categories.errors = {...subscription.categories.errors!, usage: 50};
    SubscriptionStore.set(organization.slug, subscription);
    const usageData = CustomerUsageFixture({
      totals: {[DataCategory.ERRORS]: totals},
      stats: {[DataCategory.ERRORS]: stats},
    });
    const onNuqsUrlUpdate = jest.fn();

    const {router} = render(
      <UsageCharts
        organization={organization}
        subscription={subscription}
        usageData={usageData}
        selectedProduct={DataCategory.ERRORS}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/settings/billing/overview/', query: {product: 'errors'}},
        },
        onNuqsUrlUpdate,
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: /Cumulative/}));
    await userEvent.click(screen.getByRole('option', {name: 'Periodic'}));
    expect(screen.getByRole('button', {name: /Periodic/})).toBeInTheDocument();

    await waitFor(() => expect(router.location.query.transform).toBe('periodic'));
    expect(router.location.query.product).toBe('errors');
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'push'})})
    );
  });
});
