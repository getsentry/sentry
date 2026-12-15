import {Fragment} from 'react';
import {OAuthContextFixture} from 'sentry-fixture/oauth';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {registerOverride} from 'sentry/overrideRegistry';
import type {AuthConfig, SignupResult, SignupSecondaryAction} from 'sentry/types/auth';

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
  secondaryAction: SignupSecondaryAction;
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
      {secondaryAction({isSubmitting: false})}
    </Fragment>
  );
}

function renderFlow(onAuthenticated = jest.fn()) {
  render(
    <OAuthAccountFlow
      application={OAuthContextFixture().application}
      authConfig={authConfig}
      onAuthenticated={onAuthenticated}
      returnTo={returnTo}
      signupReferrer="oauth-device"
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
  // The sign-in step mounts at opacity 0 and only becomes visible on the next
  // animation frame, so `findBy*` can return it before then.
  await waitFor(() =>
    expect(screen.getByRole('button', {name: 'Create an account'})).toBeVisible()
  );
});

it('disables Back to sign in while signup is submitting', async () => {
  registerOverride(
    'component:signup-form',
    () =>
      function SubmittingSignup({secondaryAction}) {
        return secondaryAction({isSubmitting: true});
      }
  );
  renderFlow();

  await userEvent.click(screen.getByRole('button', {name: 'Create an account'}));
  expect(await screen.findByRole('button', {name: 'Back to sign in'})).toBeDisabled();
});

it('confirms the email and restores the signup form to change it', async () => {
  const onAuthenticated = jest.fn();
  renderFlow(onAuthenticated);
  await userEvent.click(await screen.findByRole('button', {name: 'Create an account'}));
  await userEvent.type(
    await screen.findByRole('textbox', {name: 'Organization Name'}),
    'Example Co'
  );
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  expect(await screen.findByRole('status')).toHaveTextContent(
    'Confirm your email to finish authorizing Example Application.'
  );
  expect(
    screen.queryByRole('textbox', {name: 'Organization Name'})
  ).not.toBeInTheDocument();
  expect(onAuthenticated).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole('button', {name: 'Use a different email'}));
  expect(await screen.findByRole('textbox', {name: 'Organization Name'})).toHaveValue(
    'Example Co'
  );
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
