import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {AccountAuthentication} from './accountAuthentication';
import {mockElementFromPoint} from './testUtils';

describe('EmailVerification', () => {
  mockElementFromPoint();

  function mockLogin() {
    return MockApiClient.addMockResponse({
      url: '/auth/login/',
      method: 'POST',
      statusCode: 202,
      body: {emailVerificationRequired: true, maskedEmail: 'u***@example.com'},
    });
  }

  function mockRejectedCode() {
    return MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      statusCode: 400,
      body: {detail: 'That code is incorrect.'},
    });
  }

  function renderLogin() {
    const callbacks = {onAuthenticated: jest.fn(), onMfaRequired: jest.fn()};
    render(
      <AccountAuthentication
        {...callbacks}
        authConfig={{
          canRegister: false,
          githubLoginLink: '',
          googleLoginLink: '/google/',
          vstsLoginLink: '',
          hasNewsletter: false,
          pendingMfa: null,
          serverHostname: 'sentry.io',
        }}
        onCancelMfa={jest.fn()}
      />
    );
    return callbacks;
  }

  async function submitPassword() {
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Email'}),
      'user@example.com'
    );
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));
  }

  function findCodeInput() {
    return screen.findByRole('textbox', {name: 'Code from your email'});
  }

  it('finishes the login with the emailed code', async () => {
    const user = UserFixture();
    mockLogin();
    const verify = MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      body: {nextUri: '/organizations/', user},
    });
    const {onAuthenticated} = renderLogin();
    expect(screen.getByRole('button', {name: 'Google'})).toBeInTheDocument();

    await submitPassword();

    expect(await findCodeInput()).toHaveFocus();
    expect(screen.getByText('u***@example.com')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Google'})).not.toBeInTheDocument();
    expect(onAuthenticated).not.toHaveBeenCalled();

    await userEvent.paste('1234 5678');

    await waitFor(() =>
      expect(onAuthenticated).toHaveBeenCalledWith({
        status: 'authenticated',
        nextUri: '/organizations/',
        user,
      })
    );
    expect(verify).toHaveBeenCalledWith(
      '/auth/login/verify/',
      expect.objectContaining({data: {code: '12345678'}})
    );
  });

  it('continues with a second factor', async () => {
    mockLogin();
    MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      statusCode: 202,
      body: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
    });
    const {onMfaRequired} = renderLogin();

    await submitPassword();
    await userEvent.type(await findCodeInput(), '12345678');

    await waitFor(() => expect(onMfaRequired).toHaveBeenCalledWith([{id: 'totp'}]));
  });

  it('empties and focuses the input after each rejected code', async () => {
    mockLogin();
    mockRejectedCode();
    renderLogin();

    await submitPassword();
    for (const code of ['12345678', '87654321']) {
      await userEvent.type(await findCodeInput(), code);

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'That code is incorrect.'
      );
      expect(await findCodeInput()).toHaveValue('');
      expect(await findCodeInput()).toHaveFocus();
    }
  });

  it('returns to the password form', async () => {
    mockLogin();
    renderLogin();

    await submitPassword();
    await userEvent.click(await screen.findByRole('button', {name: 'Back to Login'}));

    expect(screen.getByRole('textbox', {name: 'Email'})).toHaveValue('user@example.com');
    expect(screen.getByLabelText('Password')).toHaveValue('');
  });

  describe('sending a new code', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        cleanup();
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    function setupUser() {
      return userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    }

    async function openCodeStep(user: ReturnType<typeof setupUser>) {
      await user.type(screen.getByRole('textbox', {name: 'Email'}), 'user@example.com');
      await user.type(screen.getByLabelText('Password'), 'secret');
      await user.click(screen.getByRole('button', {name: 'Log in to Sentry'}));
      await findCodeInput();
    }

    function waitForCooldown() {
      for (let second = 0; second < 30; second++) {
        act(() => jest.advanceTimersByTime(1000));
      }
    }

    it('waits before each new code', async () => {
      const user = setupUser();
      const login = mockLogin();
      renderLogin();
      await openCodeStep(user);

      expect(screen.getByRole('button', {name: /^Send a new code \(/})).toBeDisabled();
      waitForCooldown();
      await user.type(await findCodeInput(), '1234');
      await user.click(screen.getByRole('button', {name: 'Send a new code'}));

      expect(await screen.findByRole('status')).toHaveTextContent('We sent a new code.');
      expect(await findCodeInput()).toHaveValue('');
      expect(await findCodeInput()).toHaveFocus();
      expect(screen.getByRole('button', {name: /^Send a new code \(/})).toBeDisabled();
      expect(login).toHaveBeenCalledTimes(2);
      expect(login).toHaveBeenLastCalledWith(
        '/auth/login/',
        expect.objectContaining({
          data: {username: 'user@example.com', password: 'secret', orgSlug: null},
        })
      );
    });

    it('accepts the previous code when a new one cannot be sent', async () => {
      const user = setupUser();
      mockLogin();
      mockRejectedCode();
      renderLogin();
      await openCodeStep(user);
      waitForCooldown();
      MockApiClient.addMockResponse({
        url: '/auth/login/',
        method: 'POST',
        statusCode: 400,
        body: {errors: {__all__: ['Too many sign-in codes were sent.']}},
      });
      await user.click(screen.getByRole('button', {name: 'Send a new code'}));

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Too many sign-in codes were sent. If you already have a code, you can still use it.'
      );

      await user.type(await findCodeInput(), '12345678');

      expect(await screen.findByText('That code is incorrect.')).toBeInTheDocument();
      expect(screen.getAllByRole('alert')).toHaveLength(1);
      expect(await findCodeInput()).toHaveValue('');
    });
  });
});
