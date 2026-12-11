import {Fragment} from 'react';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {closeModal, GlobalModal} from '@sentry/scraps/modal';

import {CustomerCreditLedger} from 'admin/components/customers/customerCreditLedger';
import {triggerGrantLedgerCreditModal} from 'admin/components/grantLedgerCreditAction';

const LEDGER_URL = '/_admin/customers/org-slug/ledger-grants/';

function ledgerWithGrants(amounts: number[]) {
  return {
    lineItems: [
      {
        uid: 'seer-credit',
        name: 'Seer Credit',
        balanceCents: amounts.reduce((sum, amount) => sum + amount, 0),
        entries: amounts.map((amountCents, index) => ({
          id: index + 1,
          type: 'deposit',
          amountCents,
          description: 'Seer Credit credit',
          invoiceId: index + 10,
          dateAdded: '2026-12-08T10:00:00Z',
          countsTowardBalance: true,
        })),
      },
    ],
  };
}

describe('CustomerCreditLedger', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    closeModal();
  });

  it('shows a new grant as soon as Grant Ledger Credit succeeds', async () => {
    MockApiClient.addMockResponse({url: LEDGER_URL, body: ledgerWithGrants([1_000])});
    MockApiClient.addMockResponse({
      url: LEDGER_URL,
      method: 'POST',
      body: {invoiceId: 11, invoiceGuid: 'abc'},
    });

    render(
      <Fragment>
        <CustomerCreditLedger orgId="org-slug" />
        <GlobalModal />
      </Fragment>
    );
    expect(await screen.findByText('Seer Credit balance: $10.00')).toBeInTheDocument();

    act(() => triggerGrantLedgerCreditModal({orgId: 'org-slug', onSuccess: jest.fn()}));
    await userEvent.click(await screen.findByRole('combobox', {name: 'Line Item'}));
    await userEvent.click(screen.getByText('Seer Credit (balance $10.00)'));
    await userEvent.type(screen.getByRole('spinbutton', {name: 'Amount'}), '25');
    MockApiClient.addMockResponse({
      url: LEDGER_URL,
      body: ledgerWithGrants([2_500, 1_000]),
    });
    await userEvent.click(screen.getByRole('button', {name: 'Grant Credit'}));

    expect(await screen.findByText('Seer Credit balance: $35.00')).toBeInTheDocument();
    expect(screen.getByText('$25.00')).toBeInTheDocument();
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
