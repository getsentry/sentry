import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {closeModal} from '@sentry/scraps/modal';

import {triggerAddToStartupProgramModal} from 'admin/components/addToStartupProgramAction';

describe('AddToStartupProgramAction', () => {
  const onSuccess = jest.fn();
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({organization, accountBalance: 0});

  const modalProps = {orgId: organization.slug, onSuccess, subscription};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    closeModal();
    onSuccess.mockClear();
  });

  it('renders modal with current balance', async () => {
    triggerAddToStartupProgramModal(modalProps);

    renderGlobalModal();
    expect(await screen.findByText('$0.00 owed')).toBeInTheDocument();
    expect(screen.getByText('Add to Startup Program')).toBeInTheDocument();
  });

  it('renders credit balance', async () => {
    triggerAddToStartupProgramModal({
      ...modalProps,
      subscription: {...subscription, accountBalance: -3000},
    });

    renderGlobalModal();
    expect(await screen.findByText('$30.00 credit')).toBeInTheDocument();
  });

  it('renders amount owed', async () => {
    triggerAddToStartupProgramModal({
      ...modalProps,
      subscription: {...subscription, accountBalance: 3000},
    });

    renderGlobalModal();
    expect(await screen.findByText('$30.00 owed')).toBeInTheDocument();
  });

  it('has default values for credit amount and notes', async () => {
    triggerAddToStartupProgramModal(modalProps);

    renderGlobalModal();
    expect(await screen.findByRole('spinbutton', {name: 'Credit Amount'})).toHaveValue(
      5000
    );
    expect(screen.getByText('sentryforstartups')).toBeInTheDocument();
  });

  it('can submit with default values', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: {},
    });

    triggerAddToStartupProgramModal(modalProps);

    const {waitForModalToHide} = renderGlobalModal();
    await userEvent.click(await screen.findByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            creditAmount: 500000,
            expiresAt: '2018-10-17',
            ticketUrl: '',
            notes: 'sentryforstartups',
          },
        })
      );
    });
    expect(onSuccess).toHaveBeenCalled();
  });

  it('can submit with a different option selected', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: {},
    });

    triggerAddToStartupProgramModal(modalProps);

    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.click(await screen.findByText('sentryforstartups'));
    await userEvent.click(screen.getByText('ycombinator'));

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            creditAmount: 500000,
            expiresAt: '2019-10-17',
            ticketUrl: '',
            notes: 'ycombinator',
          },
        })
      );
    });
  });

  it('updates the expiry date when the program changes', async () => {
    triggerAddToStartupProgramModal(modalProps);
    renderGlobalModal();

    const expiry = await screen.findByLabelText('Expires On');
    expect(expiry).toHaveValue('2018-10-17');

    await userEvent.click(screen.getByText('sentryforstartups'));
    await userEvent.click(screen.getByText('ycombinator'));
    expect(expiry).toHaveValue('2019-10-17');

    await userEvent.click(screen.getByText('ycombinator'));
    await userEvent.click(screen.getByText('accelatoms'));
    expect(expiry).toHaveValue('2019-10-17');

    await userEvent.click(screen.getByText('accelatoms'));
    await userEvent.click(screen.getByText('accelfam'));
    expect(expiry).toHaveValue('2018-10-17');

    await userEvent.click(screen.getByText('accelfam'));
    await userEvent.click(screen.getByText('a16z'));
    expect(expiry).toHaveValue('2019-10-17');

    await userEvent.click(screen.getByText('a16z'));
    await userEvent.click(screen.getByText('betaworks'));
    expect(expiry).toHaveValue('2018-10-17');

    await userEvent.click(screen.getByText('betaworks'));
    await userEvent.click(screen.getByText('afore capital'));
    expect(expiry).toHaveValue('2019-10-17');
  });

  it('explains how the expiry date applies when removing credit', async () => {
    triggerAddToStartupProgramModal(modalProps);
    renderGlobalModal();

    const expiry = await screen.findByLabelText('Expires On');
    expect(expiry).toHaveAccessibleDescription(/Leave blank for no expiry/);

    const amount = screen.getByRole('spinbutton', {name: 'Credit Amount'});
    await userEvent.clear(amount);
    await userEvent.type(amount, '-500');
    expect(expiry).toHaveAccessibleDescription(/Only credit with this date is removed/);
  });

  it('submits an edited expiry date', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
    });
    triggerAddToStartupProgramModal(modalProps);
    const {waitForModalToHide} = renderGlobalModal();

    const expiry = await screen.findByLabelText('Expires On');
    await userEvent.clear(expiry);
    await userEvent.type(expiry, '2018-04-01');
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));
    await waitForModalToHide();

    expect(updateMock).toHaveBeenCalledWith(
      `/_admin/customers/${organization.slug}/balance-changes/`,
      expect.objectContaining({data: expect.objectContaining({expiresAt: '2018-04-01'})})
    );
  });

  it('omits the expiry date when it is cleared', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
    });
    triggerAddToStartupProgramModal(modalProps);
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.clear(await screen.findByLabelText('Expires On'));
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));
    await waitForModalToHide();

    expect(updateMock).toHaveBeenCalledWith(
      `/_admin/customers/${organization.slug}/balance-changes/`,
      expect.objectContaining({
        data: {creditAmount: 500000, ticketUrl: '', notes: 'sentryforstartups'},
      })
    );
  });

  it('shows custom notes field when "Enter custom notes" is selected', async () => {
    triggerAddToStartupProgramModal(modalProps);

    renderGlobalModal();

    expect(screen.queryByRole('textbox', {name: 'Custom Notes'})).not.toBeInTheDocument();

    await userEvent.click(await screen.findByText('sentryforstartups'));
    await userEvent.click(screen.getByText('Enter custom notes'));

    expect(screen.getByRole('textbox', {name: 'Custom Notes'})).toBeInTheDocument();
  });

  it('hides custom notes field when switching back to a preset option', async () => {
    triggerAddToStartupProgramModal(modalProps);

    renderGlobalModal();

    // Select "Enter custom notes"
    await userEvent.click(await screen.findByText('sentryforstartups'));
    await userEvent.click(screen.getByText('Enter custom notes'));
    expect(screen.getByRole('textbox', {name: 'Custom Notes'})).toBeInTheDocument();

    // Switch back to a preset option
    await userEvent.click(screen.getByText('Enter custom notes'));
    await userEvent.click(screen.getByText('a16z'));
    expect(screen.queryByRole('textbox', {name: 'Custom Notes'})).not.toBeInTheDocument();
  });

  it('can submit with custom notes', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: {},
    });

    triggerAddToStartupProgramModal(modalProps);
    const url = 'https://sentry.zendesk.com/agent/tickets/12345';

    const {waitForModalToHide} = renderGlobalModal();

    const creditInput = await screen.findByRole('spinbutton', {name: 'Credit Amount'});
    await userEvent.clear(creditInput);
    await userEvent.type(creditInput, '19.99');

    await userEvent.type(screen.getByRole('textbox', {name: 'Ticket URL'}), url);

    await userEvent.click(screen.getByText('sentryforstartups'));
    await userEvent.click(screen.getByText('Enter custom notes'));

    await userEvent.type(
      screen.getByRole('textbox', {name: 'Custom Notes'}),
      'custom note'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith(
        `/_admin/customers/${organization.slug}/balance-changes/`,
        expect.objectContaining({
          method: 'POST',
          data: {
            creditAmount: 1999,
            expiresAt: '2018-10-17',
            ticketUrl: url,
            notes: 'custom note',
          },
        })
      );
    });
  });

  it('disables form fields during submission', async () => {
    MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: {},
      asyncDelay: 500,
    });

    triggerAddToStartupProgramModal(modalProps);

    const {waitForModalToHide} = renderGlobalModal();
    const submitButton = await screen.findByRole('button', {name: 'Submit'});
    await userEvent.click(submitButton);

    expect(submitButton).toHaveAttribute('aria-busy', 'true');
    expect(submitButton).toBeDisabled();
    expect(screen.getByRole('spinbutton', {name: 'Credit Amount'})).toBeDisabled();
    expect(screen.getByRole('textbox', {name: 'Ticket URL'})).toBeDisabled();
    await waitForModalToHide();
  });

  it('prevents double submission', async () => {
    const updateMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      body: {},
    });

    triggerAddToStartupProgramModal(modalProps);

    const {waitForModalToHide} = renderGlobalModal();
    const submitButton = await screen.findByRole('button', {name: 'Submit'});

    await userEvent.click(submitButton);
    await userEvent.click(submitButton);
    await userEvent.click(submitButton);

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledTimes(1);
    });
    await waitForModalToHide();
  });

  it('re-enables form after error', async () => {
    MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Invalid amount'},
    });

    triggerAddToStartupProgramModal(modalProps);
    renderGlobalModal();

    const submitButton = await screen.findByRole('button', {name: /submit/i});
    await waitFor(() => expect(submitButton).toBeEnabled());

    await userEvent.click(submitButton, {pointerEventsCheck: 0});

    await waitFor(
      () => {
        expect(screen.getByRole('spinbutton', {name: 'Credit Amount'})).toBeEnabled();
      },
      {timeout: 5_000}
    );
    expect(screen.getByRole('textbox', {name: 'Ticket URL'})).toBeEnabled();
    expect(screen.getByRole('button', {name: /submit/i})).toBeEnabled();
  }, 25_000);

  it('closes modal on cancel', async () => {
    triggerAddToStartupProgramModal(modalProps);

    const {waitForModalToHide} = renderGlobalModal();
    await userEvent.click(await screen.findByRole('button', {name: 'Cancel'}));
    await waitForModalToHide();
  });

  it('rejects a ticket URL that is not http or https', async () => {
    const submitMock = MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/balance-changes/`,
      method: 'POST',
    });

    triggerAddToStartupProgramModal(modalProps);
    renderGlobalModal();

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Ticket URL'}),
      'ttp://example.com'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();
    expect(submitMock).not.toHaveBeenCalled();
  });
});
