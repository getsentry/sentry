import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {EmailAuth} from './emailAuth';
import {mockElementFromPoint} from './testUtils';

describe('EmailVerification', () => {
  mockElementFromPoint();

  function mockLogin() {
    return MockApiClient.addMockResponse({
      url: '/auth/login/',
      method: 'POST',
      statusCode: 202,
      body: {emailVerificationRequired: true},
    });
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
    return screen.findByRole('textbox', {name: 'One-time password'});
  }

  it('finishes the login with the emailed code', async () => {
    const user = UserFixture();
    const onAuthResult = jest.fn();
    mockLogin();
    const verify = MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      body: {nextUri: '/organizations/', user},
    });
    render(<EmailAuth onAuthResult={onAuthResult} />);

    await submitPassword();
    const codeInput = await findCodeInput();
    expect(onAuthResult).not.toHaveBeenCalled();
    await userEvent.type(codeInput, '12345678');

    await waitFor(() =>
      expect(onAuthResult).toHaveBeenCalledWith({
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

  it('clears a rejected code so another can be entered', async () => {
    mockLogin();
    MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      statusCode: 400,
      body: {detail: 'That code is incorrect.'},
    });
    render(<EmailAuth onAuthResult={jest.fn()} />);

    await submitPassword();
    await userEvent.type(await findCodeInput(), '12345678');

    expect(await screen.findByRole('alert')).toHaveTextContent('That code is incorrect.');
    expect(await findCodeInput()).toHaveValue('');
    expect(await findCodeInput()).toBeEnabled();
  });

  it('sends a new code', async () => {
    const login = mockLogin();
    render(<EmailAuth onAuthResult={jest.fn()} />);

    await submitPassword();
    await userEvent.type(await findCodeInput(), '1234');
    await userEvent.click(screen.getByRole('button', {name: 'Send a new code'}));

    expect(await screen.findByRole('status')).toHaveTextContent('We sent a new code.');
    expect(await findCodeInput()).toHaveValue('');
    expect(login).toHaveBeenCalledTimes(2);
    expect(login).toHaveBeenLastCalledWith(
      '/auth/login/',
      expect.objectContaining({
        data: {username: 'user@example.com', password: 'secret', orgSlug: null},
      })
    );
  });

  it('stays on the code step when a new code cannot be sent', async () => {
    mockLogin();
    render(<EmailAuth onAuthResult={jest.fn()} />);

    await submitPassword();
    await findCodeInput();
    MockApiClient.addMockResponse({
      url: '/auth/login/',
      method: 'POST',
      statusCode: 400,
      body: {errors: {__all__: ['Too many sign-in codes were sent.']}},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Send a new code'}));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many sign-in codes were sent.'
    );

    MockApiClient.addMockResponse({
      url: '/auth/login/verify/',
      method: 'POST',
      statusCode: 400,
      body: {detail: 'That code is incorrect.'},
    });
    await userEvent.type(await findCodeInput(), '12345678');

    expect(await screen.findByText('That code is incorrect.')).toBeInTheDocument();
    expect(await findCodeInput()).toHaveValue('');
  });

  it('returns to the password form', async () => {
    mockLogin();
    render(<EmailAuth onAuthResult={jest.fn()} />);

    await submitPassword();
    await userEvent.click(await screen.findByRole('button', {name: 'Back to Login'}));

    expect(screen.getByRole('textbox', {name: 'Email'})).toHaveValue('user@example.com');
  });
});
