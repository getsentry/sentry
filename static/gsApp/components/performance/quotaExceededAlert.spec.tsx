import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {QuotaExceededAlert} from './quotaExceededAlert';

describe('Renders QuotaExceededAlert correctly for spans', () => {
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
      onDemandPeriodEnd: '2024-12-30',
      onDemandBudgets: {enabled: true} as any,
      categories: {
        spans: {usageExceeded: spansUsageExceeded},
        logBytes: {usageExceeded: logsUsageExceeded},
      } as any,
    });
  };
  beforeEach(() => {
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

    const onDemandTexts = screen.getAllByText(/on-demand budget/i);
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
      screen.getByRole('link', {name: /increase your on-demand budget/})
    ).toHaveAttribute('href', '/checkout/?referrer=trace-view&skipBundles=true');
  });

  it('renders alert when quota is exceeded for logs', async () => {
    // Mock performance usage stats endpoint
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      method: 'GET',
      body: {
        groups: [
          {by: {reason: 'log_bytes_usage_exceeded'}, totals: {'sum(quantity)': 1000}},
        ],
      },
    });

    SubscriptionStore.set(
      organization.slug,
      getSubscription({logsUsageExceeded: true, spansUsageExceeded: false})
    );

    render(<QuotaExceededAlert traceItemDataset="logs" referrer="trace-view" />, {
      organization,
      initialRouterConfig,
    });

    expect(await screen.findByText(/You['\u2019]ve exceeded your/i)).toBeInTheDocument();

    const onDemandTexts = screen.getAllByText(/on-demand budget/i);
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
      screen.getByRole('link', {name: /increase your on-demand budget/})
    ).toHaveAttribute('href', '/checkout/?referrer=trace-view&skipBundles=true');
  });

  describe('profiles', () => {
    const billingOrganization = OrganizationFixture({access: ['org:billing']});
    const getProfilesSubscription = () => {
      const subscription = SubscriptionFixture({
        organization,
        plan: 'am3_team',
        canTrial: false,
        onDemandMaxSpend: 0,
        onDemandBudgets: undefined,
        productTrials: [],
      });
      subscription.categories.profileDuration = {
        ...subscription.categories.profileDuration!,
        usageExceeded: true,
      };
      return subscription;
    };

    it('renders alert when profiles are dropped with no budget', async () => {
      const usageStatsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/stats_v2/`,
        method: 'GET',
        body: {
          groups: [
            {
              by: {reason: 'profile_duration_usage_exceeded'},
              totals: {'sum(quantity)': 1000},
            },
          ],
        },
      });
      SubscriptionStore.set(organization.slug, getProfilesSubscription());

      render(
        <QuotaExceededAlert traceItemDataset="profiles" referrer="profiling-landing" />,
        {organization: billingOrganization, initialRouterConfig}
      );

      expect(
        await screen.findByText(
          'Profiles are being dropped because your plan has no pay-as-you-go budget for Continuous Profiling.'
        )
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Setup Pay-as-you-go'})
      ).toBeInTheDocument();
      expect(usageStatsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({
            category: ['profile', 'profile_chunk', 'profile_chunk_ui'],
          }),
        })
      );
    });

    it('offers a Business trial when available', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/stats_v2/`,
        method: 'GET',
        body: {
          groups: [
            {
              by: {reason: 'profile_duration_usage_exceeded'},
              totals: {'sum(quantity)': 1000},
            },
          ],
        },
      });
      SubscriptionStore.set(organization.slug, {
        ...getProfilesSubscription(),
        canTrial: true,
      });

      render(
        <QuotaExceededAlert traceItemDataset="profiles" referrer="profiling-landing" />,
        {organization: billingOrganization, initialRouterConfig}
      );

      expect(
        await screen.findByRole('button', {name: 'Start 14-Day Trial'})
      ).toBeInTheDocument();
    });

    it('does not render when no profiles were dropped', async () => {
      const usageStatsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/stats_v2/`,
        method: 'GET',
        body: {groups: []},
      });
      SubscriptionStore.set(organization.slug, getProfilesSubscription());

      render(
        <QuotaExceededAlert traceItemDataset="profiles" referrer="profiling-landing" />,
        {organization: billingOrganization, initialRouterConfig}
      );

      await waitFor(() => expect(usageStatsRequest).toHaveBeenCalled());
      expect(screen.queryByText(/Profiles are being dropped/)).not.toBeInTheDocument();
    });
  });
});
