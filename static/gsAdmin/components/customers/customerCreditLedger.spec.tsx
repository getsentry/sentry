import {render, screen} from 'sentry-test/reactTestingLibrary';

import {CustomerCreditLedger} from 'admin/components/customers/customerCreditLedger';

describe('CustomerCreditLedger', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('lists every ledger entry so a doubled grant is visible', async () => {
    MockApiClient.addMockResponse({
      url: '/_admin/customers/org-slug/ledger-grants/',
      body: {
        lineItems: [
          {
            uid: 'seer-credit',
            name: 'Seer Credit',
            balanceCents: 4_100,
            entries: [
              {
                id: 3,
                type: 'withdrawal',
                amountCents: -900,
                description: 'Seer Credit usage',
                invoiceId: 12,
                dateAdded: '2026-12-09T10:00:00Z',
                countsTowardBalance: true,
              },
              {
                id: 2,
                type: 'deposit',
                amountCents: 2_500,
                description: 'Seer Credit credit',
                invoiceId: 11,
                dateAdded: '2026-12-08T10:00:00Z',
                countsTowardBalance: true,
              },
              {
                id: 1,
                type: 'deposit',
                amountCents: 2_500,
                description: 'Seer Credit credit',
                invoiceId: 10,
                dateAdded: '2026-12-08T09:59:00Z',
                countsTowardBalance: true,
              },
            ],
          },
        ],
      },
    });

    render(<CustomerCreditLedger orgId="org-slug" />);

    expect(await screen.findByText('Withdrawal')).toBeInTheDocument();
    expect(screen.getByText('-$9.00')).toBeInTheDocument();
    expect(screen.getAllByText('Deposit')).toHaveLength(2);
    expect(screen.getAllByText('$25.00')).toHaveLength(2);
    expect(screen.getAllByText('Seer Credit credit')).toHaveLength(2);
    expect(screen.getByText('Seer Credit balance: $41.00')).toBeInTheDocument();
  });

  it('marks a deposit whose invoice is unpaid', async () => {
    MockApiClient.addMockResponse({
      url: '/_admin/customers/org-slug/ledger-grants/',
      body: {
        lineItems: [
          {
            uid: 'seer-credit',
            name: 'Seer Credit',
            balanceCents: 0,
            entries: [
              {
                id: 1,
                type: 'deposit',
                amountCents: 5_000,
                description: 'Seer Credit purchase',
                invoiceId: 10,
                dateAdded: '2026-12-08T10:00:00Z',
                countsTowardBalance: false,
              },
            ],
          },
        ],
      },
    });

    render(<CustomerCreditLedger orgId="org-slug" />);

    expect(await screen.findByText('Deposit (unpaid)')).toBeInTheDocument();
  });
});
