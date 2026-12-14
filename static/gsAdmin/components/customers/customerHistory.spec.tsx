import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {CustomerHistory} from 'admin/components/customers/customerHistory';
import type {BillingPeriod} from 'getsentry/utils/billingPeriod';

function BillingPeriodFixture(params: Partial<BillingPeriod> = {}): BillingPeriod {
  return {
    id: 'receipt-1',
    isCurrent: false,
    receipt: {id: 'receipt-1', dateCreated: '2026-07-19T00:00:00Z'},
    links: {csv: 'csv', csvPerProject: 'csv/per-project/'},
    periodStart: '2026-06-19',
    periodEnd: '2026-07-18',
    planName: 'Business',
    onDemandSpend: 1_500,
    onDemandMaxSpend: 100_000,
    categories: [
      {
        category: 'errors',
        label: 'Errors',
        usage: 61_234,
        reserved: 50_000,
        gifted: 2_000,
        onDemandSpend: 1_500,
      },
    ],
    ...params,
  };
}

describe('CustomerHistory', () => {
  const {slug} = OrganizationFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists the legacy periods of an org on legacy billing', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/`,
      body: [BillingHistoryFixture({periodStart: '2026-04-19', periodEnd: '2026-05-18'})],
    });
    const periods = MockApiClient.addMockResponse({
      url: `/customers/${slug}/billing-periods/`,
      body: [],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText(/Apr 19, 2026 › May 18, 2026/)).toBeInTheDocument();
    expect(periods).not.toHaveBeenCalled();
  });

  it("lists a migrated org's periods with the panel's columns", async () => {
    const history = MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/billing-periods/`,
      body: [
        BillingPeriodFixture({
          id: 'contract-7',
          isCurrent: true,
          receipt: null,
          periodStart: '2026-07-19',
          periodEnd: '2026-08-18',
        }),
        BillingPeriodFixture(),
      ],
    });

    render(<CustomerHistory orgId={slug} hasMigratedToBillingPlatform />);

    expect(await screen.findByText(/Jun 19, 2026 › Jul 18, 2026/)).toBeInTheDocument();
    const [, open, billed] = screen.getAllByRole('row');
    expect(open).toHaveTextContent(/Jul 19, 2026 › Aug 18, 2026\s*Business — Current/);
    // What billed the period, its spend and budget, and each category's volumes.
    expect(billed).toHaveTextContent(/Receipt of Jul 19, 2026 — Business/);
    expect(billed).toHaveTextContent('$15 / $1,000');
    expect(billed).toHaveTextContent(/50,000\s*errors/);
    expect(billed).toHaveTextContent(/2,000\s*errors/);
    expect(billed).toHaveTextContent(/61,234\s*errors/);
    expect(history).not.toHaveBeenCalled();
  });

  it('shows an unknown reservation as unknown, not as zero', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/billing-periods/`,
      body: [
        BillingPeriodFixture({
          // A closed account's last period, on a package that was deleted.
          receipt: null,
          categories: [
            {
              category: 'errors',
              label: 'Errors',
              usage: 9,
              reserved: null,
              gifted: 0,
              onDemandSpend: 0,
            },
          ],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} hasMigratedToBillingPlatform />);

    expect(await screen.findByText(/Jun 19, 2026 › Jul 18, 2026/)).toBeInTheDocument();
    const [, row] = screen.getAllByRole('row');
    expect(row).toHaveTextContent(/Not billed — Business/);
    const [, , reserved, gifted] = within(row!).getAllByRole('cell');
    expect(reserved).toHaveTextContent(/^—\s*errors$/);
    expect(gifted).toHaveTextContent(/^0\s*errors$/);
  });
});
