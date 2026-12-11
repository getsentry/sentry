import {Fragment, type ReactNode} from 'react';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {registerOverride} from 'sentry/overrideRegistry';
import type {AuthConfig, SignupResult} from 'sentry/types/auth';

import {OAuthAccountFlow} from './oauthAccountFlow';

const returnTo = '/oauth/device/?user_code=ABCD-EFGH';

const authConfig: AuthConfig = {
  canRegister: false,
  hasNewsletter: false,
  pendingMfa: null,
  serverHostname: 'sentry.example.com',
};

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
          onComplete({pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'})
        }
      >
        Create account
      </button>
      {secondaryAction}
    </Fragment>
  );
}

async function submitSignup() {
  await userEvent.click(await screen.findByRole('button', {name: 'Create an account'}));
  await userEvent.click(await screen.findByRole('button', {name: 'Create account'}));
  await waitFor(() =>
    expect(screen.getByRole('heading', {name: 'Check your email'})).toBeVisible()
  );
}

beforeEach(() => {
  registerOverride('auth:has-signup-form', () => true);
  registerOverride('component:signup-form', () => Signup);
});

afterEach(() => {
  registerOverride('auth:has-signup-form', () => false);
});

it('offers to join an organization without the inline signup form', () => {
  registerOverride('auth:has-signup-form', () => false);
  render(
    <OAuthAccountFlow
      authConfig={{...authConfig, canRegister: true}}
      onAuthenticated={jest.fn()}
      returnTo={returnTo}
    />
  );

  expect(
    screen.queryByRole('button', {name: 'Create an account'})
  ).not.toBeInTheDocument();
  expect(screen.getByRole('link', {name: 'Create an account'})).toHaveAttribute(
    'href',
    '/auth/register/'
  );
  expect(screen.getByRole('button', {name: 'Join an Organization'})).toBeVisible();
});

it('returns to sign in from the signup form', async () => {
  render(
    <OAuthAccountFlow
      authConfig={authConfig}
      onAuthenticated={jest.fn()}
      returnTo={returnTo}
    />
  );

  await userEvent.click(screen.getByRole('button', {name: 'Create an account'}));
  expect(
    await screen.findByRole('textbox', {name: 'Organization Name'})
  ).toBeInTheDocument();

  await userEvent.click(screen.getByRole('button', {name: 'Back to sign in'}));
  expect(await screen.findByRole('button', {name: 'Create an account'})).toBeVisible();
});

it('restarts signup with a different email', async () => {
  MockApiClient.addMockResponse({url: '/auth/', statusCode: 400});
  render(
    <OAuthAccountFlow
      authConfig={authConfig}
      onAuthenticated={jest.fn()}
      returnTo={returnTo}
    />
  );
  await submitSignup();

  await userEvent.click(screen.getByRole('button', {name: 'Use a different email'}));
  expect(
    await screen.findByRole('textbox', {name: 'Organization Name'})
  ).toBeInTheDocument();
});

it('resumes authorization on tab refocus after signup verification', async () => {
  const onAuthenticated = jest.fn();
  const signedOut = MockApiClient.addMockResponse({url: '/auth/', statusCode: 400});
  render(
    <OAuthAccountFlow
      authConfig={authConfig}
      onAuthenticated={onAuthenticated}
      returnTo={returnTo}
    />
  );
  await submitSignup();

  await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
  await waitFor(() =>
    expect(screen.getByText(/Verify your email to complete/)).toBeVisible()
  );
  expect(onAuthenticated).not.toHaveBeenCalled();

  const user = UserFixture();
  const {promise, resolve} = Promise.withResolvers<typeof user>();
  MockApiClient.addMockResponse({url: '/auth/', body: promise});
  act(() => window.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Checking email verification…')).toBeVisible();
  resolve(user);
  await waitFor(() =>
    expect(onAuthenticated).toHaveBeenCalledWith({user, nextUri: returnTo}, authConfig)
  );
  expect(onAuthenticated).toHaveBeenCalledTimes(1);
});
