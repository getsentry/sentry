import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import type {SocialSignupDetails} from 'getsentry/components/signupForm/socialSignupForm';

import SocialSignup from './index';

const details: SocialSignupDetails = {
  email: 'jane@example.com',
  name: 'Jane Doe',
  organizationName: '',
  providerName: 'Google',
};

const initialConfig = ConfigStore.getState();

beforeEach(() => {
  ConfigStore.set('signupLocalities', ['de']);
  ConfigStore.set('localities', [{name: 'de', url: 'https://de.example.com'}]);
});

afterEach(() => {
  ConfigStore.loadInitialData(initialConfig);
});

it('creates the account for the social login identity', async () => {
  MockApiClient.addMockResponse({url: '/signup/social/', body: details});
  const signup = MockApiClient.addMockResponse({
    url: '/signup/social/',
    method: 'POST',
    body: {nextUrl: '/onboarding/example/'},
  });

  render(<SocialSignup />);

  expect(
    await screen.findByText('Signing up with your Google account…')
  ).toBeInTheDocument();
  expect(screen.getByText('jane@example.com')).toBeInTheDocument();
  expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('Jane Doe');

  await userEvent.type(
    screen.getByRole('textbox', {name: 'Organization Name'}),
    'Example'
  );
  await userEvent.click(screen.getByRole('radio', {name: 'European Union'}));
  await userEvent.click(screen.getByRole('checkbox', {name: /I agree/}));
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await waitFor(() =>
    expect(testableWindowLocation.assign).toHaveBeenCalledWith('/onboarding/example/')
  );
  expect(signup).toHaveBeenCalledWith(
    '/signup/social/',
    expect.objectContaining({
      data: {
        name: 'Jane Doe',
        organizationName: 'Example',
        dataStorageLocation: 'de',
        iAgree: true,
        subscribe: false,
      },
    })
  );
});

it('shows field errors from the server', async () => {
  MockApiClient.addMockResponse({url: '/signup/social/', body: details});
  MockApiClient.addMockResponse({
    url: '/signup/social/',
    method: 'POST',
    statusCode: 400,
    body: {organizationName: ['This organization name is not allowed.']},
  });

  render(<SocialSignup />);

  await userEvent.type(
    await screen.findByRole('textbox', {name: 'Organization Name'}),
    'Example'
  );
  await userEvent.click(screen.getByRole('radio', {name: 'European Union'}));
  await userEvent.click(screen.getByRole('checkbox', {name: /I agree/}));
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  expect(
    await screen.findByText('This organization name is not allowed.')
  ).toBeInTheDocument();
  expect(testableWindowLocation.assign).not.toHaveBeenCalled();
});

it('asks to sign in again when there is no pending signup', async () => {
  MockApiClient.addMockResponse({
    url: '/signup/social/',
    statusCode: 404,
    body: {detail: 'This sign up has expired. Sign in again to continue.'},
  });

  render(<SocialSignup />);

  expect(await screen.findByRole('link', {name: 'Sign in'})).toHaveAttribute(
    'href',
    '/auth/login/'
  );
  expect(screen.queryByRole('button', {name: 'Create account'})).not.toBeInTheDocument();
});
