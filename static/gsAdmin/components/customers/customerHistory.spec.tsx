import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {CustomerHistory} from 'admin/components/customers/customerHistory';

describe('CustomerHistory', () => {
  const {slug} = OrganizationFixture();
  const billed = (id: string, dateCreated: string) =>
    InvoiceFixture({
      id,
      dateCreated,
      usageCsvLinks: {csv: 'csv', csvPerProject: 'csv/per-project/'},
    });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists the legacy periods of an org on legacy billing', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/`,
      body: [BillingHistoryFixture({periodStart: '2026-04-19', periodEnd: '2026-05-18'})],
    });
    const receipts = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      body: [],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText(/Apr 19, 2026 › May 18, 2026/)).toBeInTheDocument();
    expect(receipts).not.toHaveBeenCalled();
  });

  it('lists the open period, then the period each receipt billed', async () => {
    const history = MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      body: BillingHistoryFixture({
        periodStart: '2026-07-19',
        periodEnd: '2026-08-18',
        isCurrent: true,
      }),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      body: [
        billed('platform-receipt', '2026-07-19T00:00:00Z'),
        // A mid-period charge bills no period's usage.
        InvoiceFixture({
          id: 'charge',
          dateCreated: '2026-07-01T00:00:00Z',
          usageCsvLinks: null,
        }),
        billed('legacy-receipt', '2026-06-19T00:00:00Z'),
      ],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/platform-receipt/usage/`,
      body: {
        periodStart: '2026-06-19',
        periodEnd: '2026-07-18',
        categories: [{category: 'errors', label: 'Errors', usage: 1_234}],
      },
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/legacy-receipt/usage/`,
      body: {
        periodStart: '2026-05-19',
        periodEnd: '2026-06-18',
        categories: [{category: 'spans', label: 'Spans', usage: 5_000}],
      },
    });
    const chargeUsage = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/charge/usage/`,
      body: {},
    });

    render(<CustomerHistory orgId={slug} hasMigratedToBillingPlatform />);

    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    // The header, the open period and the two billed periods.
    expect(rows).toHaveLength(4);
    expect(rows[1]).toHaveTextContent(/Jul 19, 2026 › Aug 18, 2026.*Current/);
    expect(rows[2]).toHaveTextContent(/Jun 19, 2026 › Jul 18, 2026.*1,234\s*errors/);
    expect(rows[3]).toHaveTextContent(/May 19, 2026 › Jun 18, 2026.*5,000\s*spans/);
    expect(screen.queryByText(/Receipt of Jul 1, 2026/)).not.toBeInTheDocument();
    expect(chargeUsage).not.toHaveBeenCalled();
    expect(history).not.toHaveBeenCalled();
  });

  it('lists the billed periods of an org with no open contract', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      statusCode: 404,
      body: {detail: 'The requested resource does not exist'},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      body: [billed('legacy-receipt', '2026-06-19T00:00:00Z')],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/legacy-receipt/usage/`,
      body: {
        periodStart: '2026-05-19',
        periodEnd: '2026-06-18',
        categories: [{category: 'errors', label: 'Errors', usage: 7}],
      },
    });

    render(<CustomerHistory orgId={slug} hasMigratedToBillingPlatform />);

    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText('Current')).not.toBeInTheDocument();
  });

  it('shows the open period above the first page only', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      body: [billed('newer', '2026-07-19T00:00:00Z')],
      headers: {
        Link:
          '<https://sentry.io/api/0/customers/org/invoices/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1", ' +
          '<https://sentry.io/api/0/customers/org/invoices/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
      },
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({cursor: '0:10:0'})],
      body: [billed('older', '2026-06-19T00:00:00Z')],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/newer/usage/`,
      body: {periodStart: '2026-06-19', periodEnd: '2026-07-18', categories: []},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/older/usage/`,
      body: {periodStart: '2026-05-19', periodEnd: '2026-06-18', categories: []},
    });

    render(<CustomerHistory orgId={slug} hasMigratedToBillingPlatform />);
    expect(await screen.findByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText(/Jul 19, 2026 › Aug 18, 2026/)).not.toBeInTheDocument();
  });
});
