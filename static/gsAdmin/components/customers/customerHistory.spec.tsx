import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {CustomerHistory} from 'admin/components/customers/customerHistory';
import type {ReceiptUsage} from 'getsentry/utils/receiptUsage';

describe('CustomerHistory', () => {
  const {slug} = OrganizationFixture();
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
      planName: 'Business',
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

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists the periods of an org on legacy billing from its receipts', async () => {
    const history = MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/`,
      body: [BillingHistoryFixture({periodStart: '2026-04-19', periodEnd: '2026-05-18'})],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      body: BillingHistoryFixture({
        periodStart: '2026-05-19',
        periodEnd: '2026-06-18',
        isCurrent: true,
      }),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('legacy-renewal', '2026-05-19T00:00:00Z', {
          periodStart: '2026-04-19',
          periodEnd: '2026-05-18',
          categories: [errors({usage: 3_000})],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('Apr 19, 2026 › May 18, 2026')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    // The header, the open period and the billed period.
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent(/May 19, 2026 › Jun 18, 2026.*Current/);
    expect(rows[2]).toHaveTextContent(/Apr 19, 2026 › May 18, 2026.*3,000\s*errors/);
    expect(history).not.toHaveBeenCalled();
  });

  it('lists the open period, then each receipt that bills usage, with every column', async () => {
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
    const receipts = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('platform-receipt', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          onDemandSpend: 1_500,
          onDemandMaxSpend: 10_000,
          categories: [errors({usage: 1_234, gifted: 2_000, onDemandSpend: 1_500})],
        }),
        billed('legacy-receipt', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
          categories: [errors({usage: 5_000})],
        }),
      ],
    });
    const usage = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/platform-receipt/usage/`,
      body: {},
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    // The header, the open period and the two billed periods.
    expect(rows).toHaveLength(4);
    expect(rows[1]).toHaveTextContent(/Jul 19, 2026 › Aug 18, 2026.*Current/);
    expect(rows[2]).toHaveTextContent(
      /Jun 19, 2026 › Jul 18, 2026.*Receipt of Jul 19, 2026 — Business\$15 \/ \$10050,000\s*errors2,000\s*errors1,234\s*errors/
    );
    expect(rows[3]).toHaveTextContent(/May 19, 2026 › Jun 18, 2026.*5,000\s*errors/);
    // One request for the page of receipts; none per receipt.
    expect(receipts).toHaveBeenCalledTimes(1);
    expect(usage).not.toHaveBeenCalled();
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
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('legacy-receipt', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
          categories: [errors({usage: 7})],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText('Current')).not.toBeInTheDocument();
  });

  it('shows a reservation the API does not know as unknown, not zero', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      statusCode: 404,
      body: {detail: 'The requested resource does not exist'},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('deleted-package', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
          planName: null,
          categories: [errors({usage: 7_000, reserved: null})],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);

    const row = (await screen.findByText('May 19, 2026 › Jun 18, 2026')).closest(
      '[role="row"]'
    );
    // Reserved unknown, nothing gifted, 7,000 used.
    expect(row).toHaveTextContent(
      /Receipt of Jun 19, 2026\$0 \/ \$0—\s*errors0\s*errors7,000\s*errors/
    );
  });

  it("names a receipt's categories as the open period's plan does", async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      body: {
        ...BillingHistoryFixture({
          plan: 'am3_business',
          periodStart: '2026-07-19',
          periodEnd: '2026-08-18',
          isCurrent: true,
        }),
        // A contract's plan is its package, which means nothing to staff.
        plan: '6a8b2931-adb4-47c5-952d-2090e84eff34-1',
      },
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('receipt', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
          categories: [
            {
              category: 'profileDurationUI',
              label: 'UI Profile Hour',
              // In milliseconds, as the usage CSV counts it.
              usage: 7_200_000,
              reserved: 0,
              gifted: 0,
              onDemandSpend: 0,
            },
          ],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    expect(rows[1]).toHaveTextContent(/Jul 19, 2026 › Aug 18, 2026Business — Current/);
    expect(rows[2]).toHaveTextContent(/2\s*UI profile hours$/);
  });

  it('shows the open period above the first page only', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      body: BillingHistoryFixture({periodStart: '2026-07-19', periodEnd: '2026-08-18'}),
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: [
        billed('newer', '2026-07-19T00:00:00Z', {
          periodStart: '2026-06-19',
          periodEnd: '2026-07-18',
        }),
      ],
      headers: {
        Link:
          '<https://sentry.io/api/0/customers/org/invoices/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1", ' +
          '<https://sentry.io/api/0/customers/org/invoices/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
      },
    });
    const second = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', cursor: '0:10:0'})],
      body: [
        billed('older', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);
    expect(await screen.findByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText(/Jul 19, 2026 › Aug 18, 2026/)).not.toBeInTheDocument();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it('shows the open period again after Next, then Previous', async () => {
    // The cursors the receipts list's ChainPaginator sends: ten a page, the page
    // number, then 1 for a previous link. Previous from page 1 is 10:0:1, a
    // cursor, so the panel cannot tell the first page by a missing cursor.
    const link = (
      previous: string,
      hasPrevious: boolean,
      next: string,
      hasNext: boolean
    ) =>
      `<https://sentry.io/api/0/customers/org/invoices/?cursor=${previous}>; rel="previous"; results="${hasPrevious}"; cursor="${previous}", ` +
      `<https://sentry.io/api/0/customers/org/invoices/?cursor=${next}>; rel="next"; results="${hasNext}"; cursor="${next}"`;
    const firstPage = [
      billed('newer', '2026-07-19T00:00:00Z', {
        periodStart: '2026-06-19',
        periodEnd: '2026-07-18',
      }),
    ];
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
      match: [MockApiClient.matchQuery({usage: '1'})],
      body: firstPage,
      headers: {Link: link('10:-1:1', false, '10:1:0', true)},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', cursor: '10:1:0'})],
      body: [
        billed('older', '2026-06-19T00:00:00Z', {
          periodStart: '2026-05-19',
          periodEnd: '2026-06-18',
        }),
      ],
      headers: {Link: link('10:0:1', true, '10:2:0', false)},
    });
    const back = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', cursor: '10:0:1'})],
      body: firstPage,
      headers: {Link: link('10:-1:1', false, '10:1:0', true)},
    });

    render(<CustomerHistory orgId={slug} />);
    expect(await screen.findByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));
    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));

    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    expect(back).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();
  });
});
