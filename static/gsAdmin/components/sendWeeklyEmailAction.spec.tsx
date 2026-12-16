import {OrganizationFixture} from 'sentry-fixture/organization';

import {screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {SendWeeklyEmailAction} from 'admin/components/sendWeeklyEmailAction';

describe('SendWeeklyEmailAction', () => {
  const organization = OrganizationFixture();
  const endpoint = `/customers/${organization.slug}/send-weekly-email/`;

  function renderModal() {
    openModal(deps => <SendWeeklyEmailAction {...deps} orgId={organization.slug} />);
    renderGlobalModal();
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.restoreAllMocks();
  });

  afterEach(() => {
    MockApiClient.asyncDelay = undefined;
  });

  it('shows a success message and closes when the request succeeds', async () => {
    const successMessage = jest.spyOn(toast, 'success');
    const sendMock = MockApiClient.addMockResponse({
      url: endpoint,
      method: 'POST',
      body: {},
      asyncDelay: 1,
    });

    renderModal();
    await userEvent.click(screen.getByRole('checkbox', {name: 'Dry Run'}));
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    await waitFor(() => {
      expect(successMessage).toHaveBeenCalledWith('Email queued');
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sendMock).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        method: 'POST',
        data: {targetEmail: '', deliveryEmail: '', dryRun: true},
      })
    );
  });

  it('sends the entered emails when dry run is disabled', async () => {
    const sendMock = MockApiClient.addMockResponse({
      url: endpoint,
      method: 'POST',
      body: {},
    });

    renderModal();
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Target User Email'}),
      'target@example.com'
    );
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Delivery email address'}),
      'delivery@example.com'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    await waitFor(() => {
      expect(sendMock).toHaveBeenCalledWith(
        endpoint,
        expect.objectContaining({
          data: {
            targetEmail: 'target@example.com',
            deliveryEmail: 'delivery@example.com',
            dryRun: false,
          },
        })
      );
    });
  });

  it('shows a membership error and stays open when the request returns 404', async () => {
    MockApiClient.asyncDelay = 1;
    const errorMessage = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: endpoint,
      method: 'POST',
      statusCode: 404,
      body: {},
    });

    renderModal();
    await userEvent.click(screen.getByRole('checkbox', {name: 'Dry Run'}));
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    await waitFor(() => {
      expect(errorMessage).toHaveBeenCalledWith(
        'User is not a member of the organization!'
      );
    });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('shows the response text and stays open when the request fails with another status', async () => {
    MockApiClient.asyncDelay = 1;
    const errorMessage = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: endpoint,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Report generation failed'},
    });

    renderModal();
    await userEvent.click(screen.getByRole('checkbox', {name: 'Dry Run'}));
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    await waitFor(() => {
      expect(errorMessage).toHaveBeenCalledWith('{"detail":"Report generation failed"}');
    });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it.each([
    {name: 'the delivery email is missing', field: null},
    {name: 'the delivery email is invalid', field: 'Delivery email address'},
  ])('shows an error on the field without sending when $name', async ({field}) => {
    const sendMock = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});

    renderModal();
    if (field) {
      await userEvent.type(screen.getByRole('textbox', {name: field}), 'not-an-email');
    }
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(sendMock).not.toHaveBeenCalled();
  });

  it('validates the optional target email when present', async () => {
    const sendMock = MockApiClient.addMockResponse({url: endpoint, method: 'POST'});

    renderModal();
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Target User Email'}),
      'not-an-email'
    );
    await userEvent.click(screen.getByRole('checkbox', {name: 'Dry Run'}));
    await userEvent.click(screen.getByRole('button', {name: 'Send'}));

    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(sendMock).not.toHaveBeenCalled();
  });
});
