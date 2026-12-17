import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {CustomerHistory} from 'admin/components/customers/customerHistory';
import type {ReceiptUsage} from 'getsentry/utils/receiptUsage';

const {slug} = OrganizationFixture();

// A receipt of GET /invoices/?usage=1: one that bills usage, with the table of the period
// it billed.
function receipt(
  id: string,
  dateCreated: string,
  periodStart: string,
  periodEnd: string,
  usage: Partial<ReceiptUsage> = {}
) {
  return {
    ...InvoiceFixture({id, dateCreated}),
    usage: {
      periodStart,
      periodEnd,
      planName: 'Business',
      onDemandSpend: 0,
      onDemandMaxSpend: 0,
      categories: [],
      ...usage,
    },
  };
}

// The errors category of a receipt's usage table.
const errors = (fields: Partial<ReceiptUsage['categories'][number]>) => ({
  category: 'errors',
  label: 'Error',
  usage: 0,
  reserved: 50_000,
  gifted: 0,
  onDemandSpend: 0,
  ...fields,
});

const newer = receipt('newer', '2026-07-19', '2026-06-19', '2026-07-18');
const older = receipt('older', '2026-06-19', '2026-05-19', '2026-06-18');

function mockOpenPeriod() {
  MockApiClient.addMockResponse({
    url: `/customers/${slug}/history/current/`,
    body: {
      ...BillingHistoryFixture({
        plan: 'am3_business',
        periodStart: '2026-07-19',
        periodEnd: '2026-08-18',
        isCurrent: true,
      }),
      // A contract's plan is its package's id, which means nothing to staff.
      plan: '6a8b2931-adb4-47c5-952d-2090e84eff34-1',
    },
  });
}

describe('CustomerHistory', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists the open period, then each receipt that bills usage, in one request', async () => {
    mockOpenPeriod();
    const receipts = MockApiClient.addMockResponse({
      url: `/customers/${slug}/invoices/`,
      match: [MockApiClient.matchQuery({usage: '1', per_page: 10})],
      body: [
        receipt('platform', '2026-07-19', '2026-06-19', '2026-07-18', {
          onDemandSpend: 1_500,
          onDemandMaxSpend: 10_000,
          categories: [
            errors({usage: 1_234, gifted: 2_000, onDemandSpend: 1_500}),
            // Milliseconds in the usage CSV; the open period's plan names them in hours.
            {
              category: 'profileDurationUI',
              label: 'UI Profile Hour',
              usage: 7_200_000,
              reserved: 0,
              gifted: 0,
              onDemandSpend: 0,
            },
          ],
        }),
        // A period on a package deleted from code: its reservation is unknown.
        receipt('deleted-package', '2026-06-19', '2026-05-19', '2026-06-18', {
          planName: null,
          categories: [errors({usage: 5_000, reserved: null})],
        }),
      ],
    });

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    // The header, the open period and the two receipts.
    expect(rows).toHaveLength(4);
    const [, open, platform, deletedPackage] = rows;
    expect(open).toHaveTextContent('Jul 19, 2026 › Aug 18, 2026Business — Current');
    const [period, payg, reserved, gifted, usage] = within(platform!).getAllByRole(
      'cell'
    );
    expect(period).toHaveTextContent('Receipt of Jul 19, 2026 — Business');
    expect(payg).toHaveTextContent('$15 / $100');
    expect(reserved).toHaveTextContent(/^50,000\s*errors0\s*UI profile hours$/);
    expect(gifted).toHaveTextContent(/^2,000\s*errors0\s*UI profile hours$/);
    expect(usage).toHaveTextContent(/^1,234\s*errors2\s*UI profile hours$/);
    // No plan name, and a reservation that is unknown, not zero.
    const [deletedPeriod, , deletedReserved] = within(deletedPackage!).getAllByRole(
      'cell'
    );
    expect(deletedPeriod).toHaveTextContent(/Receipt of Jun 19, 2026$/);
    expect(deletedReserved).toHaveTextContent(/^—\s*errors$/);
    expect(receipts).toHaveBeenCalledTimes(1);
  });

  it('lists the receipts of an org with no open period', async () => {
    MockApiClient.addMockResponse({
      url: `/customers/${slug}/history/current/`,
      statusCode: 404,
      body: {detail: 'The requested resource does not exist'},
    });
    MockApiClient.addMockResponse({url: `/customers/${slug}/invoices/`, body: [older]});

    render(<CustomerHistory orgId={slug} />);

    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText('Current')).not.toBeInTheDocument();
  });

  it('shows the open period above the first page only, also after Next, then Previous', async () => {
    // The receipts list's Link header, for a list of two pages. Its cursors: ten a page,
    // the page, then 1 for a previous link, so Previous back to the first page sends 10:0:1.
    const link = (firstPage: boolean, previous: string, next: string) =>
      `<https://sentry.io/?cursor=${previous}>; rel="previous"; results="${!firstPage}"; cursor="${previous}", ` +
      `<https://sentry.io/?cursor=${next}>; rel="next"; results="${firstPage}"; cursor="${next}"`;
    const page = (cursor: string | undefined, body: unknown[], Link: string) =>
      MockApiClient.addMockResponse({
        url: `/customers/${slug}/invoices/`,
        match: [MockApiClient.matchQuery({usage: '1', cursor})],
        body,
        headers: {Link},
      });
    mockOpenPeriod();
    page(undefined, [newer], link(true, '10:-1:1', '10:1:0'));
    page('10:1:0', [older], link(false, '10:0:1', '10:2:0'));
    page('10:0:1', [newer], link(true, '10:-1:1', '10:1:0'));

    render(<CustomerHistory orgId={slug} />);
    expect(await screen.findByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));
    expect(await screen.findByText('May 19, 2026 › Jun 18, 2026')).toBeInTheDocument();
    expect(screen.queryByText(/Jul 19, 2026 › Aug 18, 2026/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));
    expect(await screen.findByText('Jun 19, 2026 › Jul 18, 2026')).toBeInTheDocument();
    expect(screen.getByText(/Jul 19, 2026 › Aug 18, 2026/)).toBeInTheDocument();
  });
});
