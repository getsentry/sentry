import {Fragment, type ReactNode} from 'react';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {registerOverride} from 'sentry/overrideRegistry';
import type {SignupResult} from 'sentry/types/auth';

import {OAuthAccountFlow} from './oauthAccountFlow';

const returnTo = '/oauth/device/?user_code=ABCD-EFGH';

it('resumes authorization on tab refocus after signup verification', async () => {
  const authConfig = {
    canRegister: true,
    hasNewsletter: false,
    pendingMfa: null,
    serverHostname: 'sentry.example.com',
  };
  const onAuthenticated = jest.fn();
  const {unmount} = render(
    <OAuthAccountFlow
      authConfig={authConfig}
      onAuthenticated={onAuthenticated}
      returnTo={returnTo}
    />
  );

  expect(
    screen.queryByRole('button', {name: 'Create an account'})
  ).not.toBeInTheDocument();
  expect(screen.getByRole('button', {name: 'Join an Organization'})).toBeVisible();
  unmount();

  function Signup({
    onComplete,
    secondaryAction,
  }: {
    onComplete: (result: SignupResult) => void;
    secondaryAction: ReactNode;
  }) {
    return (
      <Fragment>
        <label>
          Organization Name
          <input />
        </label>
        <button
          type="button"
          onClick={() =>
            onComplete({
              pendingVerification: true,
              verifyUrl: '/auth/signup/verify-email/',
            })
          }
        >
          Create account
        </button>
        {secondaryAction}
      </Fragment>
    );
  }

  registerOverride('auth:has-signup-form', () => true);
  registerOverride('component:signup-form', () => Signup);
  render(
    <OAuthAccountFlow
      authConfig={{...authConfig, canRegister: false}}
      onAuthenticated={onAuthenticated}
      returnTo={returnTo}
    />
  );

  await userEvent.click(screen.getByRole('button', {name: 'Create an account'}));
  await waitFor(() =>
    expect(screen.getByRole('textbox', {name: 'Organization Name'})).toBeVisible()
  );

  await userEvent.click(screen.getByRole('button', {name: 'Back to sign in'}));
  await userEvent.click(await screen.findByRole('button', {name: 'Create an account'}));
  const signedOut = MockApiClient.addMockResponse({url: '/auth/', statusCode: 400});
  await userEvent.click(await screen.findByRole('button', {name: 'Create account'}));
  await waitFor(() =>
    expect(screen.getByRole('heading', {name: 'Check your email'})).toBeVisible()
  );
  await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
  await waitFor(() =>
    expect(screen.getByText(/Your registration is pending/)).toBeVisible()
  );
  expect(onAuthenticated).not.toHaveBeenCalled();

  const user = UserFixture();
  const {promise, resolve} = Promise.withResolvers<typeof user>();
  MockApiClient.addMockResponse({url: '/auth/', body: promise});
  act(() => window.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Checking email verification…')).toBeVisible();
  resolve(user);
  await waitFor(() =>
    expect(onAuthenticated).toHaveBeenCalledWith(
      {user, nextUri: returnTo},
      {...authConfig, canRegister: false}
    )
  );
  expect(onAuthenticated).toHaveBeenCalledTimes(1);
});
