import {Fragment, type ReactNode} from 'react';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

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

let signupResult: SignupResult;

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
      <button type="button" onClick={() => onComplete(signupResult)}>
        Create account
      </button>
      {secondaryAction}
    </Fragment>
  );
}

function renderFlow(onAuthenticated = jest.fn()) {
  render(
    <OAuthAccountFlow
      applicationName="Example Application"
      authConfig={authConfig}
      onAuthenticated={onAuthenticated}
      returnTo={returnTo}
    />
  );
}

async function submitSignup() {
  await userEvent.click(await screen.findByRole('button', {name: 'Create an account'}));
  await userEvent.click(await screen.findByRole('button', {name: 'Create account'}));
}

beforeEach(() => {
  signupResult = {pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'};
  registerOverride('auth:has-signup-form', () => true);
  registerOverride('component:signup-form', () => Signup);
});

afterEach(() => {
  registerOverride('auth:has-signup-form', () => false);
});

it('returns to sign in from the signup form', async () => {
  renderFlow();

  await userEvent.click(screen.getByRole('button', {name: 'Create an account'}));
  expect(
    await screen.findByRole('textbox', {name: 'Organization Name'})
  ).toBeInTheDocument();

  await userEvent.click(screen.getByRole('button', {name: 'Back to sign in'}));
  expect(await screen.findByRole('button', {name: 'Create an account'})).toBeVisible();
});

it('asks the person to confirm their email to finish authorizing', async () => {
  const onAuthenticated = jest.fn();
  renderFlow(onAuthenticated);
  await submitSignup();

  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent(
      'Confirm your email to finish authorizing Example Application.'
    )
  );
  expect(onAuthenticated).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole('button', {name: 'Use a different email'}));
  expect(
    await screen.findByRole('textbox', {name: 'Organization Name'})
  ).toBeInTheDocument();
});

it('resumes authorization after a signup that needs no verification', async () => {
  signupResult = {nextUrl: '/organizations/new-org/'};
  const user = UserFixture();
  MockApiClient.addMockResponse({url: '/auth/', body: user});
  const onAuthenticated = jest.fn();
  renderFlow(onAuthenticated);
  await submitSignup();

  await waitFor(() =>
    expect(onAuthenticated).toHaveBeenCalledWith({user, nextUri: returnTo}, authConfig)
  );
  expect(onAuthenticated).toHaveBeenCalledTimes(1);
});
