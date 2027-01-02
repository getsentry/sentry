import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import ConfirmEmail from './index';

const routerConfig = {
  location: {pathname: '/account/confirm-email/1/confirm-token/'},
  route: '/account/confirm-email/:userId/:token/',
};

describe('ConfirmEmail', () => {
  it('confirms the email after the user clicks confirm', async () => {
    const lookup = MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      body: {valid: true, email: 'new@example.com'},
    });
    const confirm = MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      method: 'POST',
      statusCode: 204,
    });

    render(<ConfirmEmail />, {initialRouterConfig: routerConfig});

    expect(await screen.findByText('new@example.com')).toBeInTheDocument();
    expect(lookup).toHaveBeenCalledWith(
      '/auth/confirm-email/',
      expect.objectContaining({query: {userId: '1', token: 'confirm-token'}})
    );
    expect(confirm).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm email'}));

    await waitFor(() =>
      expect(screen.getByText('is now verified.', {exact: false})).toBeVisible()
    );
    expect(confirm).toHaveBeenCalledWith(
      '/auth/confirm-email/',
      expect.objectContaining({data: {userId: '1', token: 'confirm-token'}})
    );
    expect(screen.getByRole('button', {name: 'Go to email settings'})).toHaveAttribute(
      'href',
      '/settings/account/emails/'
    );
  });

  it('shows an invalid link message for an invalid or expired token', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      body: {valid: false, email: null},
    });

    render(<ConfirmEmail />, {initialRouterConfig: routerConfig});

    expect(
      await screen.findByText(/This confirmation link is invalid or expired/)
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Confirm email'})).not.toBeInTheDocument();
  });

  it('shows the invalid link message when the token is used before confirming', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      body: {valid: true, email: 'new@example.com'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Invalid or expired email confirmation link'},
    });

    render(<ConfirmEmail />, {initialRouterConfig: routerConfig});

    await userEvent.click(await screen.findByRole('button', {name: 'Confirm email'}));

    expect(
      await screen.findByText(/This confirmation link is invalid or expired/)
    ).toBeInTheDocument();
  });

  it('lets the user retry when confirming fails', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      body: {valid: true, email: 'new@example.com'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      method: 'POST',
      statusCode: 500,
    });

    render(<ConfirmEmail />, {initialRouterConfig: routerConfig});

    await userEvent.click(await screen.findByRole('button', {name: 'Confirm email'}));

    expect(
      await screen.findByText(
        'The server encountered an error while processing this request.'
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Confirm email'})).toBeEnabled();
  });

  it('lets the user retry when the lookup fails', async () => {
    MockApiClient.addMockResponse({url: '/auth/confirm-email/', statusCode: 500});

    render(<ConfirmEmail />, {initialRouterConfig: routerConfig});

    expect(
      await screen.findByText(
        'The server encountered an error while processing this request.'
      )
    ).toBeInTheDocument();

    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/auth/confirm-email/',
      body: {valid: true, email: 'new@example.com'},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Try again'}));

    expect(await screen.findByText('new@example.com')).toBeInTheDocument();
  });
});
