import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DataCategory} from 'sentry/types/core';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {OnDemandBudgetMode} from 'getsentry/types';

import {QuotaExceededAlert} from './quotaExceededAlert';

describe('QuotaExceededAlert', () => {
  const organization = OrganizationFixture();
  const initialRouterConfig = {
    location: {
      pathname: '/organizations/org-slug/performance/quota-exceeded-alert',
      query: {statsPeriod: '7d'},
    },
    route: '/organizations/:orgId/performance/quota-exceeded-alert',
  };
  const getSubscription = ({
    spansUsageExceeded,
    logsUsageExceeded,
  }: {
    logsUsageExceeded: boolean;
    spansUsageExceeded: boolean;
  }) => {
    return SubscriptionFixture({
      organization,
      plan: 'am3_team',
      onDemandPeriodEnd: '2024-12-30',
      onDemandBudgets: {
        enabled: true,
        budgetMode: OnDemandBudgetMode.SHARED,
        sharedMaxBudget: 100_00,
        onDemandSpendUsed: 0,
      },
      categories: {
        spans: {usageExceeded: spansUsageExceeded},
        logBytes: {usageExceeded: logsUsageExceeded},
      } as any,
    });
  };

  // Only the log category has drops, as for an organization that is over on logs alone.
  const mockLogDrops = () => {
    const url = `/organizations/${organization.slug}/stats_v2/`;
    MockApiClient.addMockResponse({url, body: {groups: []}});
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({category: 'log_byte'})],
      body: {
        groups: [
          {by: {reason: 'log_byte_usage_exceeded'}, totals: {'sum(quantity)': 1000}},
        ],
      },
    });
  };

  beforeEach(() => {
    SubscriptionStore.init();
    setMockDate(new Date('2024-12-14').getTime());
    PageFiltersStore.onInitializeUrlState({
      projects: [2],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: false},
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    resetMockDate();
  });

  it('renders alert when quota is exceeded for spans', async () => {
    // Mock performance usage stats endpoint
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      method: 'GET',
      body: {
        groups: [{by: {reason: 'span_usage_exceeded'}, totals: {'sum(quantity)': 1000}}],
      },
    });

    SubscriptionStore.set(
      organization.slug,
      getSubscription({logsUsageExceeded: false, spansUsageExceeded: true})
    );

    render(<QuotaExceededAlert traceItemDataset="spans" referrer="trace-view" />, {
      organization,
      initialRouterConfig,
    });

    expect(await screen.findByText(/You['\u2019]ve exceeded your/i)).toBeInTheDocument();

    const onDemandTexts = screen.getAllByText(/pay-as-you-go budget/i);
    expect(onDemandTexts).toHaveLength(2);

    expect(
      screen.getByText(
        /during this date range and results will be skewed. We can’t collect more spans until/
      )
    ).toBeInTheDocument();
    expect(screen.getByText(/Dec 31, 2024/)).toBeInTheDocument();
    expect(screen.getByText(/or adjust your date range prior to/)).toBeInTheDocument();
    expect(screen.getByText(/Dec 7, 2024/)).toBeInTheDocument();

    expect(
      screen.getByRole('link', {name: /increase your pay-as-you-go budget/})
    ).toHaveAttribute('href', '/checkout/?referrer=trace-view&skipBundles=true');
  });

  it('renders alert when quota is exceeded for logs', async () => {
    mockLogDrops();

    SubscriptionStore.set(
      organization.slug,
      getSubscription({logsUsageExceeded: true, spansUsageExceeded: false})
    );

    render(<QuotaExceededAlert traceItemDataset="logs" referrer="trace-view" />, {
      organization,
      initialRouterConfig,
    });

    expect(await screen.findByText(/You['\u2019]ve exceeded your/i)).toBeInTheDocument();

    const onDemandTexts = screen.getAllByText(/pay-as-you-go budget/i);
    expect(onDemandTexts).toHaveLength(2);

    expect(
      screen.getByText(
        /during this date range and results will be skewed. We can’t collect more logs until/
      )
    ).toBeInTheDocument();
    expect(screen.getByText(/Dec 31, 2024/)).toBeInTheDocument();
    expect(screen.getByText(/or adjust your date range prior to/)).toBeInTheDocument();
    expect(screen.getByText(/Dec 7, 2024/)).toBeInTheDocument();

    expect(
      screen.getByRole('link', {name: /increase your pay-as-you-go budget/})
    ).toHaveAttribute('href', '/checkout/?referrer=trace-view&skipBundles=true');
  });

  it.each([
    {
      plan: 'am3_team',
      category: 'logBytes',
      link: 'set a pay-as-you-go budget',
      volume: 'included volume',
    },
    {
      plan: 'am3_f',
      category: 'logBytes',
      link: 'upgrade your plan',
      volume: 'included volume',
    },
    {
      plan: 'am3_team',
      category: 'spans',
      link: 'increase your reserved volumes',
      volume: 'reserved volumes',
    },
  ] as const)(
    'suggests to $link for $category on $plan without a budget',
    async ({plan, category, link, volume}) => {
      if (category === 'logBytes') {
        mockLogDrops();
      } else {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/stats_v2/`,
          body: {
            groups: [
              {by: {reason: 'span_usage_exceeded'}, totals: {'sum(quantity)': 1000}},
            ],
          },
        });
      }
      const subscription = SubscriptionFixture({
        organization,
        plan,
        supportsOnDemand: plan !== 'am3_f',
        // A budget for another category does not cover this one.
        onDemandBudgets: {
          enabled: true,
          budgetMode: OnDemandBudgetMode.PER_CATEGORY,
          budgets: {errors: 100_00},
          usedSpends: {},
        },
      });
      subscription.categories[category]!.usageExceeded = true;
      SubscriptionStore.set(organization.slug, subscription);

      render(
        <QuotaExceededAlert
          traceItemDataset={category === 'logBytes' ? 'logs' : 'spans'}
          referrer="logs-explore"
        />,
        {organization, initialRouterConfig}
      );

      expect(await screen.findByRole('link', {name: link})).toBeInTheDocument();
      expect(screen.getByText(new RegExp(`exceeded your ${volume}`))).toBeInTheDocument();
    }
  );

  it('calls the volume of a managed contract reserved', async () => {
    mockLogDrops();
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am3_business_ent_auf',
      canSelfServe: false,
      supportsOnDemand: false,
    });
    // The billing platform reports the contract's own reserve as the only bucket.
    subscription.categories.logBytes!.reserved = 500;
    subscription.categories.logBytes!.usageExceeded = true;
    subscription.planDetails.planCategories.logBytes = [{events: 500, price: 0}];
    SubscriptionStore.set(organization.slug, subscription);

    render(<QuotaExceededAlert traceItemDataset="logs" referrer="logs-explore" />, {
      organization,
      initialRouterConfig,
    });

    expect(
      await screen.findByRole('link', {name: 'increase your reserved volumes'})
    ).toBeInTheDocument();
    expect(screen.getByText(/exceeded your reserved volumes/)).toBeInTheDocument();
  });

  it('suggests an upgrade when the plan sells no pay-as-you-go for the category', async () => {
    mockLogDrops();
    const subscription = SubscriptionFixture({
      organization,
      plan: 'am3_team',
      supportsOnDemand: true,
      onDemandBudgets: {
        enabled: true,
        budgetMode: OnDemandBudgetMode.SHARED,
        sharedMaxBudget: 100_00,
        onDemandSpendUsed: 0,
      },
    });
    subscription.categories.logBytes!.usageExceeded = true;
    subscription.planDetails.onDemandCategories = [DataCategory.ERRORS];
    SubscriptionStore.set(organization.slug, subscription);

    render(<QuotaExceededAlert traceItemDataset="logs" referrer="logs-explore" />, {
      organization,
      initialRouterConfig,
    });

    expect(
      await screen.findByRole('link', {name: 'upgrade your plan'})
    ).toBeInTheDocument();
    expect(screen.getByText(/exceeded your included volume/)).toBeInTheDocument();
  });

  it('does not render for logs when only spans were dropped', async () => {
    const statsUrl = `/organizations/${organization.slug}/stats_v2/`;
    MockApiClient.addMockResponse({
      url: statsUrl,
      body: {
        groups: [{by: {reason: 'span_usage_exceeded'}, totals: {'sum(quantity)': 1000}}],
      },
    });
    const logRequest = MockApiClient.addMockResponse({
      url: statsUrl,
      match: [MockApiClient.matchQuery({category: 'log_byte'})],
      body: {groups: []},
    });
    SubscriptionStore.set(
      organization.slug,
      getSubscription({logsUsageExceeded: true, spansUsageExceeded: true})
    );

    render(<QuotaExceededAlert traceItemDataset="logs" referrer="logs-explore" />, {
      organization,
      initialRouterConfig,
    });

    await waitFor(() => expect(logRequest).toHaveBeenCalled());
    expect(screen.queryByText(/exceeded your/)).not.toBeInTheDocument();
  });
});
