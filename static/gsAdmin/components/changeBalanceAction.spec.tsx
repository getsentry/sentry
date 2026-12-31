import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {closeModal} from '@sentry/scraps/modal';

import {triggerChangeBalanceModal} from 'admin/components/changeBalanceAction';

describe('BalanceChangeAction', () => {
  const onSuccess = jest.fn();
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({organization, accountBalance: 0});

  const modalProps = {orgId: organization.slug, onSuccess};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    closeModal();
    MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      body: {balances: []},
    });
  });

  it('renders no balance', async () => {
    triggerChangeBalanceModal({subscription, ...modalProps});

    renderGlobalModal();
    expect(await screen.findByText('$0.00 owed')).toBeInTheDocument();
  });

  it('renders credit', async () => {
    triggerChangeBalanceModal({
      subscription: {...subscription, accountBalance: -3000},
      ...modalProps,
    });

    renderGlobalModal();
    expect(await screen.findByText('$30.00 credit')).toBeInTheDocument();
  });

  it('renders amount owed', async () => {
    triggerChangeBalanceModal({
      subscription: {...subscription, accountBalance: 3000},
      ...modalProps,
    });

    renderGlobalModal();
    expect(await screen.findByText('$30.00 owed')).toBeInTheDocument();
  });

  it('can submit balance change', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: OrganizationFixture(),
    });

    triggerChangeBalanceModal({subscription, ...modalProps});

    const {waitForModalToHide} = renderGlobalModal();
    await userEvent.type(
      screen.getByRole('spinbutton', {name: 'Credit Amount'}),
      '19.99'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {creditAmount: 1999, ticketUrl: '', notes: ''},
        })
      );
    });
  });

  it('can submit balance change with zendesk ticket and note', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: OrganizationFixture(),
    });

    triggerChangeBalanceModal({subscription, ...modalProps});
    const url = 'https://sentry.zendesk.com/agent/tickets/12345';
    const note = 'for notes';

    const {waitForModalToHide} = renderGlobalModal();
    await userEvent.type(screen.getByRole('spinbutton', {name: 'Credit Amount'}), '-10');
    await userEvent.type(screen.getByRole('textbox', {name: 'Ticket URL'}), url);
    await userEvent.type(screen.getByRole('textbox', {name: 'Notes'}), note);

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {creditAmount: -1000, ticketUrl: url, notes: note},
        })
      );
    });
  });

  it('prevents double submission', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: OrganizationFixture(),
    });

    triggerChangeBalanceModal({subscription, ...modalProps});

    const {waitForModalToHide} = renderGlobalModal();
    await userEvent.type(screen.getByRole('spinbutton', {name: 'Credit Amount'}), '10');

    const submitButton = screen.getByRole('button', {name: 'Submit'});

    // Rapidly click submit button multiple times
    await userEvent.click(submitButton);
    await userEvent.click(submitButton);
    await userEvent.click(submitButton);

    // Should only call API once (double-clicks prevented)
    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledTimes(1);
    });
    await waitForModalToHide();
  });

  it('disables form fields during submission', async () => {
    // Mock with delay to keep isSubmitting true during test
    MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: OrganizationFixture(),
      asyncDelay: 100,
    });

    triggerChangeBalanceModal({subscription, ...modalProps});

    const {waitForModalToHide} = renderGlobalModal();
    const creditInput = await screen.findByRole('spinbutton', {name: 'Credit Amount'});
    await userEvent.type(creditInput, '10');

    const submitButton = screen.getByRole('button', {name: 'Submit'});
    await userEvent.click(submitButton);

    expect(submitButton).toHaveAttribute('aria-busy', 'true');
    expect(submitButton).toBeDisabled();
    expect(creditInput).toBeDisabled();
    expect(screen.getByRole('textbox', {name: 'Ticket URL'})).toBeDisabled();
    expect(screen.getByRole('textbox', {name: 'Notes'})).toBeDisabled();
    await waitForModalToHide();
  });

  it('re-enables form after error', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Invalid amount'},
    });

    triggerChangeBalanceModal({subscription, ...modalProps});
    renderGlobalModal();

    expect(
      await screen.findByRole('spinbutton', {name: 'Credit Amount'})
    ).toBeInTheDocument();
    expect(await screen.findByRole('textbox', {name: 'Ticket URL'})).toBeInTheDocument();
    expect(await screen.findByRole('textbox', {name: 'Notes'})).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText('Credit Amount'), '10');

    expect(await screen.findByRole('button', {name: /submit/i})).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', {name: /submit/i})).toBeEnabled()
    );

    // Disable pointer-events check to avoid false positive in CI
    // where modal overlay may still be settling during initialization
    await userEvent.click(screen.getByRole('button', {name: /submit/i}), {
      pointerEventsCheck: 0,
    });
    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {creditAmount: 1000, notes: '', ticketUrl: ''},
        })
      );
    });

    await waitFor(
      () => {
        expect(screen.getByLabelText('Credit Amount')).toBeEnabled();
      },
      {timeout: 5_000}
    );
    expect(screen.getByRole('textbox', {name: 'Ticket URL'})).toBeEnabled();
    expect(screen.getByRole('textbox', {name: 'Notes'})).toBeEnabled();
    expect(screen.getByRole('button', {name: /submit/i})).toBeEnabled();
  }, 25_000);

  it('rejects a ticket URL that is not http or https', async () => {
    const submitMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
    });

    triggerChangeBalanceModal({subscription, ...modalProps});
    renderGlobalModal();

    await userEvent.type(
      await screen.findByRole('spinbutton', {name: 'Credit Amount'}),
      '10'
    );
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Ticket URL'}),
      'ttp://example.com'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();
    expect(submitMock).not.toHaveBeenCalled();
  });

  describe('expiring credit', () => {
    const periodEndingIn2099 = {...subscription, onDemandPeriodEnd: '2099-01-31'};

    async function fillExpiry(amount: string, expiresAt: string) {
      await userEvent.type(
        await screen.findByRole('spinbutton', {name: 'Credit Amount'}),
        amount
      );
      await userEvent.type(screen.getByLabelText('Expires On'), expiresAt);
    }

    it('sends the expiry date', async () => {
      const updateMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${organization.slug}/balance-changes/`,
        method: 'POST',
      });
      triggerChangeBalanceModal({subscription: periodEndingIn2099, ...modalProps});
      const {waitForModalToHide} = renderGlobalModal();

      await fillExpiry('10', '2099-02-01');
      expect(screen.queryByText(/won't apply to that invoice/)).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Submit'}));
      await waitForModalToHide();

      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          data: {creditAmount: 1000, expiresAt: '2099-02-01', ticketUrl: '', notes: ''},
        })
      );
    });

    it('warns when the credit expires before the period is invoiced', async () => {
      triggerChangeBalanceModal({subscription: periodEndingIn2099, ...modalProps});
      renderGlobalModal();

      await fillExpiry('10', '2099-01-31');

      expect(await screen.findByText(/won't apply to that invoice/)).toBeInTheDocument();
    });

    it('rejects an expiry date that is not in the future', async () => {
      const updateMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${organization.slug}/balance-changes/`,
        method: 'POST',
      });
      triggerChangeBalanceModal({subscription: periodEndingIn2099, ...modalProps});
      renderGlobalModal();

      await fillExpiry('10', '2017-10-17');
      await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

      expect(
        await screen.findByText('Choose a date after today (UTC)')
      ).toBeInTheDocument();
      expect(updateMock).not.toHaveBeenCalled();
    });

    it('fills in the form to remove a listed credit', async () => {
      MockApiClient.addMockResponse({
        url: `/_admin/customers/${organization.slug}/balance-changes/`,
        body: {
          balances: [
            {amountCents: 50050, expiresAt: '2099-01-15'},
            {amountCents: 2000, expiresAt: null},
          ],
        },
      });
      const updateMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${organization.slug}/balance-changes/`,
        method: 'POST',
      });
      triggerChangeBalanceModal({subscription: periodEndingIn2099, ...modalProps});
      const {waitForModalToHide} = renderGlobalModal();

      const permanent = await screen.findByRole('row', {name: /Never/});
      expect(within(permanent).queryByRole('button')).not.toBeInTheDocument();
      const expiring = screen.getByRole('row', {name: /Jan 15, 2099/});
      await userEvent.click(within(expiring).getByRole('button', {name: 'Remove'}));

      expect(screen.getByRole('spinbutton', {name: 'Credit Amount'})).toHaveValue(-500.5);
      expect(screen.getByLabelText('Expires On')).toHaveValue('2099-01-15');
      expect(screen.queryByText(/won't apply to that invoice/)).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Submit'}));
      await waitForModalToHide();

      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          data: {creditAmount: -50050, expiresAt: '2099-01-15', ticketUrl: '', notes: ''},
        })
      );
    });
  });
});
