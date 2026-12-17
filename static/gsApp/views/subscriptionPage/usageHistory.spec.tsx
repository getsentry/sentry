import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DataCategory} from 'sentry/types/core';

import {PreviewDataFixture} from 'getsentry/__fixtures__/previewData';
import {GIGABYTE, UNLIMITED, UNLIMITED_ONDEMAND} from 'getsentry/constants';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {OnDemandBudgetMode} from 'getsentry/types';
import type {ReceiptUsage} from 'getsentry/utils/receiptUsage';
import UsageHistory from 'getsentry/views/subscriptionPage/usageHistory';

describe('Subscription > UsageHistory', () => {
  const organization = OrganizationFixture({access: ['org:billing']});
  // A receipt of GET /invoices/?usage=1: one that bills usage, with its usage table.
  const billed = (
    id: string,
    dateCreated: string,
    usage: Partial<ReceiptUsage> & Pick<ReceiptUsage, 'periodStart' | 'periodEnd'>
  ) => ({
    ...InvoiceFixture({
      id,
      dateCreated,
      usageCsvLinks: {csv: 'csv', csvPerProject: 'csv/per-project/'},
    }),
    usage: {
      categories: [],
      onDemandMaxSpend: 0,
      onDemandSpend: 0,
      planName: 'Team',
      ...usage,
    },
  });
  const errors = (fields: Partial<ReceiptUsage['categories'][number]>) => ({
    category: 'errors',
    label: 'Error',
    usage: 0,
    reserved: 50_000,
    gifted: 0,
    onDemandSpend: 0,
    ...fields,
  });
  // A Link header of the receipts list (ChainPaginator): ten a page, then the page number.
  const link = (previous: string, hasPrevious: boolean, next: string, hasNext: boolean) =>
    `<https://sentry.io/api/0/customers/org/invoices/?cursor=${previous}>; rel="previous"; results="${hasPrevious}"; cursor="${previous}", ` +
    `<https://sentry.io/api/0/customers/org/invoices/?cursor=${next}>; rel="next"; results="${hasNext}"; cursor="${next}"`;

  beforeEach(() => {
    organization.features = [];
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-config/`,
      method: 'GET',
      body: BillingConfigFixture(PlanTier.AM1),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/subscription/preview/`,
      method: 'GET',
      body: PreviewDataFixture({}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/prompts-activity/`,
      body: {},
    });
    // The periods before the open one come from the receipts that bill usage.
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [],
    });
  });

  it('renders', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByTestId('history-expand')).toBeInTheDocument();
  });

  it('shows an error for non-billing roles', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });

    const org = OrganizationFixture();
    const subscription = SubscriptionFixture({plan: 'am1_f', organization: org});
    SubscriptionStore.set(org.slug, subscription);

    render(<UsageHistory />, {organization: org});
    expect(await screen.findByTestId('permission-denied')).toBeInTheDocument();
  });

  it('shows the tab when user is a billing admin', () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(screen.queryByTestId('permission-denied')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('shows expanders for details, and they work', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(mockCall).toHaveBeenCalled();

    // Expand button should be present.
    expect(await screen.findByTestId('history-expand')).toBeInTheDocument();

    // Details are expanded for the current item
    expect(
      screen.getByRole('row', {name: 'Type Accepted Reserved Used (%)'})
    ).toBeInTheDocument();

    // Click the expander and hide the details.
    await userEvent.click(screen.getByLabelText('Expand history'));
    expect(
      screen.queryByRole('row', {name: 'Type Accepted Reserved Used (%)'})
    ).not.toBeInTheDocument();
  });

  it('hides on-demand when it is not relevant', () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(screen.queryByText('On-Demand Spend')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('overage is shown as >100%', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        categories: {
          errors: MetricHistoryFixture({usage: 1001, reserved: 1000, prepaid: 1000}),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            reserved: 1000,
            prepaid: 1000,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            reserved: 1,
            prepaid: 1,
          }),
        },
        reserved: {errors: 1000, transactions: 1000, attachments: 1},
        usage: {errors: 1001, transactions: 0, attachments: 0},
      }),
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByText('>100%')).toBeInTheDocument();
    expect(screen.queryByText('Gifted')).not.toBeInTheDocument();
    expect(screen.getByRole('cell', {name: '1 GB'})).toBeInTheDocument();
  });

  it('shows gifted when relevant', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        categories: {
          errors: MetricHistoryFixture({
            usage: 1001,
            free: 2,
            reserved: 1000,
            prepaid: 1002,
          }),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            reserved: 1000,
            prepaid: 1000,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            reserved: 1,
            prepaid: 1,
          }),
        },
        reserved: {errors: 1000, transactions: 1000, attachments: 1},
        usage: {errors: 1001, transactions: 0, attachments: 0},
      }),
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByText('Gifted')).toBeInTheDocument();
    expect(screen.queryByText('>100%')).not.toBeInTheDocument();
    expect(screen.queryByRole('cell', {name: '∞'})).not.toBeInTheDocument();
  });

  it('displays shared on-demand when relevant', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        id: '123',
        onDemandMaxSpend: 1000,
        onDemandSpend: 500,
        onDemandBudgetMode: OnDemandBudgetMode.SHARED,
        categories: {
          errors: MetricHistoryFixture({onDemandBudget: 1000, onDemandSpendUsed: 300}),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            onDemandBudget: 1000,
            onDemandSpendUsed: 150,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            onDemandBudget: 1000,
            onDemandSpendUsed: 50,
          }),
        },
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Shared On-demand should show up
    expect(await screen.findByText('On-Demand Spend (Shared)')).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Total $5.00 $10.00 50%'})).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Errors $3.00 \u2014 30%'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Transactions $1.50 \u2014 15%'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Attachments $0.50 \u2014 5%'})
    ).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Total $5.00 $10.00 50%'})).toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays per-category on-demand when relevant', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        id: '123',
        onDemandMaxSpend: 1000,
        onDemandSpend: 500,
        onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
        categories: {
          errors: MetricHistoryFixture({onDemandBudget: 500, onDemandSpendUsed: 300}),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            onDemandBudget: 500,
            onDemandSpendUsed: 200,
          }),
          attachments: MetricHistoryFixture({category: DataCategory.ATTACHMENTS}),
        },
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Per-category On-demand should show up
    expect(await screen.findByText('On-Demand Spend (Per-Category)')).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Total $5.00 $10.00 50%'})).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Errors $3.00 $5.00 60%'})).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Transactions $2.00 $5.00 40%'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Attachments $0.00 $0.00 0%'})
    ).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Total $5.00 $10.00 50%'})).toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays historical usage for unlimited on-demand', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        onDemandMaxSpend: UNLIMITED_ONDEMAND,
        onDemandSpend: 2222,
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(await screen.findByText('On-Demand Spend (Shared)')).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: `Total $22.22 ${UNLIMITED} 0%`})
    ).toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays soft cap per-category on-demand when relevant', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        id: '123',
        onDemandMaxSpend: 1000,
        onDemandSpend: 500,
        onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
        categories: {
          errors: MetricHistoryFixture({
            category: DataCategory.ERRORS,
            softCapType: 'ON_DEMAND',
          }),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            softCapType: 'ON_DEMAND',
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            softCapType: 'ON_DEMAND',
          }),
        },
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Per-category Soft Cap On-demand should show up
    expect(await screen.findAllByText('Errors (On-Demand)')).toHaveLength(2);
    expect(screen.getAllByText('Transactions (On-Demand)')).toHaveLength(2);
    expect(screen.getAllByText('Attachments (On-Demand)')).toHaveLength(2);
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays soft cap per-category true forward when relevant', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        id: '123',
        onDemandMaxSpend: 1000,
        onDemandSpend: 500,
        onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
        categories: {
          errors: MetricHistoryFixture({
            category: DataCategory.ERRORS,
            softCapType: 'TRUE_FORWARD',
          }),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            softCapType: 'TRUE_FORWARD',
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            softCapType: null,
          }),
        },
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Per-category Soft Cap True Forward should show up
    expect(await screen.findAllByText('Errors (True Forward)')).toHaveLength(2);
    expect(screen.getAllByText('Transactions (True Forward)')).toHaveLength(2);
    expect(screen.queryByText('Attachments (True Forward)')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  // Ensure orgs with True Forward set prior to the soft cap types will display correctly
  it('displays per-category true forward without soft cap when relevant', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        id: '123',
        onDemandMaxSpend: 1000,
        onDemandSpend: 500,
        onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
        categories: {
          errors: MetricHistoryFixture({
            category: DataCategory.ERRORS,
            softCapType: 'TRUE_FORWARD',
          }),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            softCapType: null,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            softCapType: 'TRUE_FORWARD',
          }),
        },
      }),
    });
    const subscription = SubscriptionFixture({plan: 'am1_team', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Per-category True Forward should show up
    expect(await screen.findAllByText('Errors (True Forward)')).toHaveLength(2);
    expect(screen.getAllByText('Attachments (True Forward)')).toHaveLength(2);
    expect(screen.queryByText('Transactions (True Forward)')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays attachments correctly for am1 plan', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        categories: {
          errors: MetricHistoryFixture({prepaid: 100_000, reserved: 50_000}),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            prepaid: 100_000,
            reserved: 100_000,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            prepaid: 1,
            usage: 0.4 * GIGABYTE,
            reserved: 1,
          }),
        },
      }),
    });

    const subscription = SubscriptionFixture({organization, plan: 'am1_team'});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(await screen.findByRole('row', {name: /attachments/i})).toBeInTheDocument();
    expect(screen.getByRole('cell', {name: '1 GB'})).toBeInTheDocument();
    expect(screen.queryByRole('cell', {name: '∞'})).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays attachments correctly for mm2 plan', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        categories: {
          errors: MetricHistoryFixture({
            reserved: 100_000,
            free: 10_000,
            prepaid: 110_000,
          }),
          transactions: MetricHistoryFixture({
            category: DataCategory.TRANSACTIONS,
            reserved: null,
          }),
          attachments: MetricHistoryFixture({
            category: DataCategory.ATTACHMENTS,
            usage: GIGABYTE * 0.5,
            reserved: null,
          }),
        },
      }),
    });

    const subscription = SubscriptionFixture({organization, plan: 'mm2_b_100k'});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(await screen.findByRole('row', {name: /attachments/i})).toBeInTheDocument();

    expect(screen.getAllByRole('cell', {name: '0 GB'})).toHaveLength(2);
    expect(screen.getByRole('cell', {name: '500 MB'})).toBeInTheDocument();
    expect(screen.queryByRole('cell', {name: '∞'})).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays performance units for am2 plan', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({plan: 'am2_f'}),
    });

    const subscription = SubscriptionFixture({organization, plan: 'am2_f'});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(
      await screen.findByRole('row', {name: /performance units/i})
    ).toBeInTheDocument();
    expect(screen.queryByText(/transactions/i)).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('displays transactions for am1 plan', async () => {
    const mockCall = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({plan: 'am1_f'}),
    });

    const subscription = SubscriptionFixture({organization, plan: 'am1_f'});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(await screen.findByRole('row', {name: /transactions/i})).toBeInTheDocument();
    expect(screen.queryByText(/performance units/i)).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('converts prepaid limit to hours for UI profile duration category', async () => {
    const MILLISECONDS_IN_HOUR = 60 * 60 * 1000;
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        plan: 'am3_business_ent_auf',
        isCurrent: true,
        categories: {
          [DataCategory.PROFILE_DURATION_UI]: MetricHistoryFixture({
            category: DataCategory.PROFILE_DURATION_UI,
            usage: 100 * MILLISECONDS_IN_HOUR,
            reserved: 6000,
            prepaid: 6000,
          }),
        },
      }),
    });

    const subscription = SubscriptionFixture({
      organization,
      plan: 'am3_business_ent_auf',
    });
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Should show 2% (100/6000 * 100)
    expect(await screen.findByText(/UI Profile Hours/i)).toBeInTheDocument();
    expect(await screen.findByText('2%')).toBeInTheDocument();
    expect(screen.queryByText('>100%')).not.toBeInTheDocument();
  });

  it('opens the per-project CSV URL for the selected project', async () => {
    window.open = jest.fn();
    const project = ProjectFixture({slug: 'my-project'});
    ProjectsStore.loadInitialData([project]);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture(),
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    await userEvent.click(
      await screen.findByRole('button', {name: /Download Project Breakdown/i})
    );
    await userEvent.click(screen.getByRole('option', {name: 'my-project'}));

    expect(window.open).toHaveBeenCalledWith(
      'https://sentry.io/organizations/acme/billing/history/625529670/export/per-project/my-project/',
      '_blank'
    );
  });

  it('shows >100% for UI profile duration overage', async () => {
    const MILLISECONDS_IN_HOUR = 60 * 60 * 1000;
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      method: 'GET',
      body: BillingHistoryFixture({
        plan: 'am3_business_ent_auf',
        isCurrent: true,
        categories: {
          [DataCategory.PROFILE_DURATION_UI]: MetricHistoryFixture({
            category: DataCategory.PROFILE_DURATION_UI,
            usage: 7000 * MILLISECONDS_IN_HOUR,
            reserved: 6000,
            prepaid: 6000,
          }),
        },
      }),
    });

    const subscription = SubscriptionFixture({
      organization,
      plan: 'am3_business_ent_auf',
    });
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    // Should show >100% when usage exceeds prepaid limit
    expect(await screen.findByText(/UI Profile Hours/i)).toBeInTheDocument();
    expect(await screen.findByText('>100%')).toBeInTheDocument();
  });
  it('lists the open period, then each receipt that bills usage', async () => {
    const history = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    const receipts = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('platform-receipt', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          categories: [errors({usage: 1_234})],
        }),
        billed('legacy-invoice', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
          categories: [errors({usage: 5_000})],
        }),
      ],
    });
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    render(<UsageHistory />, {organization});

    expect(await screen.findByText(/^Jun 19, 2026 - Jul 18, 2026$/)).toBeInTheDocument();
    expect(
      screen.getAllByText(/^\w{3} \d+, \d{4} - \w{3} \d+, \d{4}$/).map(e => e.textContent)
    ).toEqual([
      'Jul 19, 2026 - Aug 18, 2026',
      'Jun 19, 2026 - Jul 18, 2026',
      'May 19, 2026 - Jun 18, 2026',
    ]);
    expect(receipts).toHaveBeenCalledTimes(1);
    expect(history).not.toHaveBeenCalled();
  });

  it("shows a receipt's own budgets, soft caps and prepaid volume", async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('receipt', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          onDemandSpend: 300,
          onDemandMaxSpend: 1_000,
          onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
          categories: [
            errors({
              usage: 1_500,
              reserved: 1_000,
              gifted: 0,
              prepaid: 3_000,
              onDemandSpend: 300,
              onDemandBudget: 500,
              softCapType: 'ON_DEMAND',
            }),
          ],
        }),
      ],
    });
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({plan: 'am1_team', organization})
    );

    render(<UsageHistory />, {organization});

    const expanders = await screen.findAllByLabelText('Expand history');
    // The open period is expanded; the receipt's period opens on a click.
    await userEvent.click(expanders[1]!);
    expect(screen.getByText('On-Demand Spend (Per-Category)')).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Errors (On-Demand) $3.00 $5.00 60%'})
    ).toBeInTheDocument();
    // Used against the prepaid 3,000, not the 1,000 reserved.
    expect(
      screen.getByRole('row', {name: 'Errors (On-Demand) 1,500 1,000 50%'})
    ).toBeInTheDocument();
  });

  it('leaves out a receipt that comes without its usage table', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('receipt', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
        }),
        // A receipts list that does not know ?usage=1 lists every receipt, bare.
        InvoiceFixture({id: 'bare', dateCreated: '2026-06-28T00:00:00Z'}),
      ],
    });
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    render(<UsageHistory />, {organization});

    expect(await screen.findByText(/^Jun 19, 2026 - Jul 18, 2026$/)).toBeInTheDocument();
    expect(screen.getAllByTestId('history-expand')).toHaveLength(2);
  });

  it('keeps the open period apart from a receipt with the same id', async () => {
    // A legacy period's id and a legacy invoice's id come from separate sequences,
    // so they can be equal.
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({
        id: '42',
        periodStart: '2026-07-19',
        periodEnd: '2026-08-18',
      }),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('42', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          categories: [errors({usage: 1_234})],
        }),
      ],
    });
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    render(<UsageHistory />, {organization});

    expect(await screen.findByText(/^Jun 19, 2026 - Jul 18, 2026$/)).toBeInTheDocument();
    expect(screen.getByText(/^Jul 19, 2026 - Aug 18, 2026$/)).toBeInTheDocument();
    const usageTables = () =>
      screen.queryAllByRole('row', {name: /^Type Accepted Reserved/});
    // The open period starts expanded and the receipt's period collapsed.
    expect(usageTables()).toHaveLength(1);
    const [openExpander, receiptExpander] = screen.getAllByLabelText('Expand history');
    await userEvent.click(receiptExpander!);
    expect(usageTables()).toHaveLength(2);
    await userEvent.click(openExpander!);
    expect(usageTables()).toHaveLength(1);
    expect(screen.getByRole('row', {name: /^Errors 1,234/})).toBeInTheDocument();
  });

  it('shows the open period above the first page of receipts only', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', cursor: '10:1:0'})],
      body: [
        billed('older', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
        }),
      ],
      headers: {Link: link('10:0:1', true, '10:2:0', false)},
    });
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    render(<UsageHistory />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/settings/${organization.slug}/billing/usage/`,
          query: {cursor: '10:1:0'},
        },
      },
    });

    expect(await screen.findByText(/^May 19, 2026 - Jun 18, 2026$/)).toBeInTheDocument();
    expect(screen.queryByText(/^Jul 19, 2026 - Aug 18, 2026$/)).not.toBeInTheDocument();
  });

  it('shows the open period on the first page that Previous leads back to', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', cursor: '10:0:1'})],
      body: [
        billed('newer', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
        }),
      ],
      headers: {Link: link('10:-1:1', false, '10:1:0', true)},
    });
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    render(<UsageHistory />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/settings/${organization.slug}/billing/usage/`,
          query: {cursor: '10:0:1'},
        },
      },
    });

    expect(await screen.findByText(/^Jun 19, 2026 - Jul 18, 2026$/)).toBeInTheDocument();
    expect(screen.getByText(/^Jul 19, 2026 - Aug 18, 2026$/)).toBeInTheDocument();
  });
});
