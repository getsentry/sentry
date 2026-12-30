import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {closeModal} from '@sentry/scraps/modal';

import {CustomerCredits} from 'admin/components/customers/customerCredits';

const BALANCE_CHANGES_URL = '/_admin/customers/acme/balance-changes/';

function Panel({children}: {children: React.ReactNode}) {
  return <div>{children}</div>;
}

describe('CustomerCredits', () => {
  const onRemoved = jest.fn();
  const props = {orgId: 'acme', inPanel: Panel, onRemoved};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    onRemoved.mockClear();
    closeModal();
    MockApiClient.addMockResponse({
      url: BALANCE_CHANGES_URL,
      body: {
        balances: [
          {amountCents: 50000, expiresAt: '2027-03-01'},
          {amountCents: 2000, expiresAt: null},
        ],
      },
    });
  });

  it('only offers removal for credit that expires', async () => {
    render(<CustomerCredits {...props} canRemove />);

    const expiring = await screen.findByRole('row', {name: /Mar 1, 2027/});
    expect(within(expiring).getByText('$500.00')).toBeInTheDocument();
    expect(within(expiring).getByRole('button', {name: 'Remove'})).toBeEnabled();

    const permanent = screen.getByRole('row', {name: /Never/});
    expect(within(permanent).queryByRole('button')).not.toBeInTheDocument();
  });

  it('disables removal without billing admin permissions', async () => {
    render(<CustomerCredits {...props} canRemove={false} />);
    expect(await screen.findByRole('button', {name: 'Remove'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('removes part of the credit for one expiry date', async () => {
    const post = MockApiClient.addMockResponse({
      url: BALANCE_CHANGES_URL,
      method: 'POST',
    });
    render(<CustomerCredits {...props} canRemove />);
    renderGlobalModal();

    await userEvent.click(await screen.findByRole('button', {name: 'Remove'}));
    const amount = await screen.findByRole('spinbutton', {name: 'Amount to Remove'});
    expect(amount).toHaveValue(500);

    await userEvent.clear(amount);
    await userEvent.type(amount, '500.01');
    await userEvent.click(screen.getByRole('button', {name: 'Remove Credit'}));
    expect(await screen.findByText('Enter an amount up to $500.00')).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    await userEvent.clear(amount);
    await userEvent.type(amount, '120.50');
    await userEvent.click(screen.getByRole('button', {name: 'Remove Credit'}));

    await waitFor(() => expect(onRemoved).toHaveBeenCalled());
    expect(post).toHaveBeenCalledWith(
      BALANCE_CHANGES_URL,
      expect.objectContaining({
        data: {creditAmount: -12050, expiresAt: '2027-03-01', ticketUrl: '', notes: ''},
      })
    );
  });
});
