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
import type {BillingHistory} from 'getsentry/types';
import {OnDemandBudgetMode} from 'getsentry/types';
import type {ReceiptUsage} from 'getsentry/utils/receiptUsage';
import UsageHistory from 'getsentry/views/subscriptionPage/usageHistory';

describe('Subscription > UsageHistory', () => {
  const organization = OrganizationFixture({access: ['org:billing']});
  // Serves the spec's one period as the open period (/history/current/), with no receipts.
  const mockOpenPeriod = (options: {body: BillingHistory[]; method?: string}) =>
    MockApiClient.addMockResponse({
      ...options,
      url: `/customers/${organization.slug}/history/current/`,
      body: options.body[0],
    });
  // A receipt of the receipts list with ?usage=1: one that bills usage, with its table.
  const receipt = (id: string, usage: Partial<ReceiptUsage>) => ({
    ...InvoiceFixture({
      id,
      usageCsvLinks: {csv: 'csv', csvPerProject: 'csv/per-project/'},
    }),
    usage: {
      categories: [],
      onDemandMaxSpend: 0,
      onDemandSpend: 0,
      periodEnd: '',
      periodStart: '',
      planName: 'Team',
      ...usage,
    },
  });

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
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [],
    });
  });

  it('renders', async () => {
    mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByTestId('history-expand')).toBeInTheDocument();
  });

  it('shows an error for non-billing roles', async () => {
    mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});

    const org = OrganizationFixture();
    const subscription = SubscriptionFixture({plan: 'am1_f', organization: org});
    SubscriptionStore.set(org.slug, subscription);

    render(<UsageHistory />, {organization: org});
    expect(await screen.findByTestId('permission-denied')).toBeInTheDocument();
  });

  it('shows the tab when user is a billing admin', () => {
    const mockCall = mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(screen.queryByTestId('permission-denied')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('shows expanders for details, and they work', async () => {
    const mockCall = mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});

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
    const mockCall = mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});

    expect(screen.queryByText('On-Demand Spend')).not.toBeInTheDocument();
    expect(mockCall).toHaveBeenCalled();
  });

  it('overage is shown as >100%', async () => {
    mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByText('>100%')).toBeInTheDocument();
    expect(screen.queryByText('Gifted')).not.toBeInTheDocument();
    expect(screen.getByRole('cell', {name: '1 GB'})).toBeInTheDocument();
  });

  it('shows gifted when relevant', async () => {
    mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
    });

    const subscription = SubscriptionFixture({plan: 'am1_f', organization});
    SubscriptionStore.set(organization.slug, subscription);

    render(<UsageHistory />, {organization});
    expect(await screen.findByText('Gifted')).toBeInTheDocument();
    expect(screen.queryByText('>100%')).not.toBeInTheDocument();
    expect(screen.queryByRole('cell', {name: '∞'})).not.toBeInTheDocument();
  });

  it('displays shared on-demand when relevant', async () => {
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
          onDemandMaxSpend: UNLIMITED_ONDEMAND,
          onDemandSpend: 2222,
        }),
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [BillingHistoryFixture({plan: 'am2_f'})],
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
    const mockCall = mockOpenPeriod({
      method: 'GET',
      body: [BillingHistoryFixture({plan: 'am1_f'})],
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
    mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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

    mockOpenPeriod({method: 'GET', body: [BillingHistoryFixture()]});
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
    mockOpenPeriod({
      method: 'GET',
      body: [
        BillingHistoryFixture({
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
      ],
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

  it('lists the open period, then each receipt that bills usage, with its own figures', async () => {
    mockOpenPeriod({
      body: [
        BillingHistoryFixture({
          id: '42',
          periodStart: '2026-07-19',
          periodEnd: '2026-08-18',
        }),
      ],
    });
    const receipts = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', per_page: 10})],
      body: [
        // A legacy invoice's id can equal the open period's: they come from separate sequences.
        receipt('42', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          onDemandSpend: 300,
          onDemandMaxSpend: 1_000,
          onDemandBudgetMode: OnDemandBudgetMode.PER_CATEGORY,
          categories: [
            {
              category: 'errors',
              label: 'Errors',
              usage: 1_500,
              reserved: 1_000,
              gifted: 0,
              prepaid: 3_000,
              onDemandSpend: 300,
              onDemandBudget: 500,
              softCapType: 'ON_DEMAND',
            },
          ],
        }),
        // A receipts list that does not know ?usage=1 sends receipts without a table.
        InvoiceFixture({id: 'bare'}),
      ],
    });
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({plan: 'am1_team', organization})
    );

    render(<UsageHistory />, {organization});

    // The open period, then the receipt's period; the receipt without a table is left out.
    expect(await screen.findByText(/^Jun 19, 2026 - Jul 18, 2026$/)).toBeInTheDocument();
    expect(
      screen.getAllByText(/^\w{3} \d+, \d{4} - \w{3} \d+, \d{4}$/).map(e => e.textContent)
    ).toEqual(['Jul 19, 2026 - Aug 18, 2026', 'Jun 19, 2026 - Jul 18, 2026']);
    expect(receipts).toHaveBeenCalledTimes(1);

    // The receipt shares the open period's id, and each row still expands on its own: the
    // open period starts expanded, the receipt's collapsed.
    const usageTables = () =>
      screen.queryAllByRole('row', {name: /^Type Accepted Reserved/});
    const [openExpander, receiptExpander] = screen.getAllByLabelText('Expand history');
    expect(usageTables()).toHaveLength(1);
    await userEvent.click(receiptExpander!);
    expect(usageTables()).toHaveLength(2);
    await userEvent.click(openExpander!);
    expect(usageTables()).toHaveLength(1);

    // The receipt's own budget, soft cap and prepaid volume (1,500 of a prepaid 3,000, not
    // of the 1,000 reserved).
    expect(screen.getByText('On-Demand Spend (Per-Category)')).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Errors (On-Demand) $3.00 $5.00 60%'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('row', {name: 'Errors (On-Demand) 1,500 1,000 50%'})
    ).toBeInTheDocument();
  });

  // Previous leads back to the first page with a cursor: the list's Link header tells the
  // first page, which has no previous results.
  it.each([
    {page: 'a later page', cursor: '10:1:0', hasPrevious: true, openPeriods: 0},
    {
      page: 'the first page, after Previous',
      cursor: '10:0:1',
      hasPrevious: false,
      openPeriods: 1,
    },
  ])(
    'shows the open period above the first page only: $page',
    async ({cursor, hasPrevious, openPeriods}) => {
      mockOpenPeriod({
        body: [
          BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
        ],
      });
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/`,
        match: [MockApiClient.matchQuery({usage: '1', cursor})],
        body: [receipt('older', {periodStart: '2026-05-19', periodEnd: '2026-06-18'})],
        headers: {
          Link:
            `<https://sentry.io/api/0/customers/org/invoices/?cursor=10:0:1>; rel="previous"; results="${hasPrevious}"; cursor="10:0:1", ` +
            '<https://sentry.io/api/0/customers/org/invoices/?cursor=10:2:0>; rel="next"; results="false"; cursor="10:2:0"',
        },
      });
      SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

      render(<UsageHistory />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/settings/${organization.slug}/billing/usage/`,
            query: {cursor},
          },
        },
      });

      expect(
        await screen.findByText(/^May 19, 2026 - Jun 18, 2026$/)
      ).toBeInTheDocument();
      expect(screen.queryAllByText(/^Jul 19, 2026 - Aug 18, 2026$/)).toHaveLength(
        openPeriods
      );
    }
  );
});
