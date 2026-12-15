import {Outlet} from 'react-router';
import {ThemeProvider} from '@emotion/react';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {darkTheme, lightTheme} from '@sentry/scraps/theme';

import {BrandPageLayout} from 'sentry/components/brandPageLayout';
import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import type {SignupResult} from 'sentry/types/auth';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import AuthLogin from 'sentry/views/authV2/authLogin';
import AuthRegister from 'sentry/views/authV2/authRegister';

import * as recaptcha from './recaptcha/loadRecaptcha';
import {AuthSignupForm, type SaasAuthConfig, hasSignupForm} from './authSignupForm';
import {SignupForm} from './signupForm';

const signupCaptcha = {v2SiteKey: 'v2-site-key', v3SiteKey: 'v3-site-key'};
const initialConfig = ConfigStore.getState();

async function fillSignup() {
  await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), 'Jane Doe');
  await userEvent.type(
    screen.getByRole('textbox', {name: 'Organization Name'}),
    'Example'
  );
  await userEvent.type(screen.getByRole('textbox', {name: 'Email'}), 'jane@example.com');
  await userEvent.type(screen.getByLabelText('Password'), 'a-secure-password');
  await userEvent.click(screen.getByRole('checkbox', {name: /I agree/}));
}

async function selectDataResidency(location: string) {
  await userEvent.click(screen.getByRole('radio', {name: location}));
}

afterEach(() => {
  ConfigStore.loadInitialData(initialConfig);
  jest.restoreAllMocks();
});

it('submits signup from the login page and lets users correct their email', async () => {
  registerOverride('component:signup-form', () => AuthSignupForm);
  registerOverride('auth:has-signup-form', hasSignupForm);
  ConfigStore.set('termsUrl', 'https://example.com/terms');
  ConfigStore.set('signupLocalities', ['de']);
  ConfigStore.set('localities', [
    {name: 'us', url: 'https://us.example.com'},
    {name: 'de', url: 'https://de.example.com'},
  ]);
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: () => 42,
    });
  MockApiClient.addMockResponse({
    url: '/auth/config/',
    body: {
      canRegister: false,
      hasNewsletter: false,
      pendingMfa: null,
      serverHostname: 'sentry.example.com',
      signupCaptcha,
    } satisfies SaasAuthConfig,
  });
  const verifyUrl = '/auth/signup/verify-email/';
  const signupResponse = Promise.withResolvers<SignupResult>();
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: () => signupResponse.promise,
  });

  render(
    <BrandPageLayout artwork={null} background={null}>
      <BrandPageLayout.Content>
        <Outlet />
      </BrandPageLayout.Content>
    </BrandPageLayout>,
    {
      initialRouterConfig: {
        route: '/auth/',
        location: {pathname: '/auth/login/'},
        children: [
          {path: 'login/', element: <AuthLogin />},
          {path: 'register/', element: <AuthRegister />},
        ],
      },
    }
  );

  await userEvent.click(await screen.findByRole('link', {name: 'Create an account'}));
  await screen.findByRole('heading', {name: 'Create your Account'});
  await fillSignup();
  await selectDataResidency('European Union');
  await userEvent.click(
    screen.getByRole('checkbox', {name: 'I would like to receive updates via email.'})
  );
  await userEvent.click(screen.getByRole('checkbox', {name: 'I have a promo code'}));
  await userEvent.type(screen.getByRole('textbox', {name: 'Promo code'}), '  LAUNCH  ');
  expect(screen.getByRole('link', {name: 'Sign in'})).toHaveAttribute(
    'href',
    '/auth/login/'
  );
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await waitFor(() => expect(signup).toHaveBeenCalledTimes(1));
  expect(screen.getByText('Sign in')).not.toHaveAttribute('href');
  act(() => signupResponse.resolve({pendingVerification: true, verifyUrl}));

  const heading = await screen.findByRole('heading', {name: 'Check Your Email'});
  await waitFor(() => expect(heading).toBeVisible());
  expect(screen.getByRole('status')).toHaveTextContent(
    'Verify your email to complete your Sentry account and organization creation.'
  );
  expect(screen.getByText('You can close this page now.')).toBeInTheDocument();
  expect(screen.queryByRole('link', {name: 'Terms of Service'})).not.toBeInTheDocument();
  expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({
      data: {
        captchaAction: 'signup',
        captchaToken: 'v3-token',
        dataStorageLocation: 'de',
        email: 'jane@example.com',
        iAgree: true,
        name: 'Jane Doe',
        organizationName: 'Example',
        password: 'a-secure-password',
        promoCode: 'LAUNCH',
        referrer: 'in-app-signup',
        subscribe: true,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      },
    })
  );

  expect(
    screen.queryByRole('heading', {name: 'Create your Account'})
  ).not.toBeInTheDocument();
  expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();

  await userEvent.click(screen.getByRole('button', {name: 'Use a different email'}));
  const email = await screen.findByRole('textbox', {name: 'Email'});
  expect(screen.getByRole('link', {name: 'Sign in'})).toHaveAttribute(
    'href',
    '/auth/login/'
  );
  expect(email).toHaveValue('jane@example.com');
  expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('Jane Doe');
  expect(screen.getByRole('textbox', {name: 'Promo code'})).toHaveValue('  LAUNCH  ');

  await userEvent.clear(email);
  await userEvent.type(email, 'janet@example.com');
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await screen.findByRole('heading', {name: 'Check Your Email'});
  expect(signup).toHaveBeenCalledTimes(2);
  expect(signup).toHaveBeenLastCalledWith(
    '/signup/',
    expect.objectContaining({
      data: expect.objectContaining({
        captchaToken: 'v3-token',
        email: 'janet@example.com',
        name: 'Jane Doe',
        password: 'a-secure-password',
      }),
    })
  );
});

it('asks for a new v2 answer when the user signs up again with another email', async () => {
  let solveChallenge: ((token: string) => void) | undefined;
  jest.spyOn(recaptcha, 'loadRecaptcha').mockResolvedValue({
    execute: () => Promise.reject(new Error('reCAPTCHA unavailable')),
    ready: callback => callback(),
    render: (_element, options) => {
      solveChallenge = options?.callback;
      return 42;
    },
  });
  const onComplete = jest.fn();
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: {pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'},
  });

  render(<SignupForm onComplete={onComplete} signupCaptcha={signupCaptcha} />);
  await fillSignup();
  await selectDataResidency('United States');
  const submit = screen.getByRole('button', {name: 'Create account'});
  await userEvent.click(submit);
  await waitFor(() => expect(solveChallenge).toBeDefined());
  const solveFirstChallenge = solveChallenge;
  act(() => solveFirstChallenge?.('first-v2-token'));
  await userEvent.click(submit);
  await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));

  await waitFor(() => expect(solveChallenge).not.toBe(solveFirstChallenge));
  await userEvent.click(submit);
  expect(signup).toHaveBeenCalledTimes(1);
  expect(submit).toBeDisabled();

  act(() => solveChallenge?.('second-v2-token'));
  await userEvent.click(submit);

  await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(2));
  expect(signup).toHaveBeenLastCalledWith(
    '/signup/',
    expect.objectContaining({
      data: expect.objectContaining({captchaV2Token: 'second-v2-token'}),
    })
  );
});

it('shows the startup v2 challenge in the active theme and resets it on a theme change', async () => {
  const renderWidget = jest.fn(() => 42);
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: renderWidget,
    });

  const signup = (
    <SignupForm
      initialCaptchaChallenge
      onComplete={jest.fn()}
      signupCaptcha={signupCaptcha}
    />
  );
  const {rerender} = render(<ThemeProvider theme={lightTheme}>{signup}</ThemeProvider>);

  expect(screen.getByRole('group', {name: 'reCAPTCHA challenge'})).toBeVisible();
  await waitFor(() =>
    expect(renderWidget).toHaveBeenCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({sitekey: signupCaptcha.v2SiteKey, theme: 'light'})
    )
  );

  rerender(<ThemeProvider theme={darkTheme}>{signup}</ThemeProvider>);

  await waitFor(() =>
    expect(renderWidget).toHaveBeenCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({sitekey: signupCaptcha.v2SiteKey, theme: 'dark'})
    )
  );
});

it('shows the reCAPTCHA load error and lets the user retry the challenge', async () => {
  const renderChallenge = jest.fn().mockImplementationOnce(() => {
    throw new Error('reCAPTCHA unavailable');
  });
  jest.spyOn(recaptcha, 'loadRecaptcha').mockResolvedValue({
    execute: () => Promise.resolve('v3-token'),
    ready: callback => callback(),
    render: (_element, options) => {
      if (options?.sitekey === signupCaptcha.v2SiteKey) {
        renderChallenge();
      }
      return 42;
    },
  });

  render(
    <SignupForm
      initialCaptchaChallenge
      onComplete={jest.fn()}
      signupCaptcha={signupCaptcha}
    />
  );

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Could not load the reCAPTCHA challenge.'
  );
  expect(screen.queryByText('CAPTCHA verification required')).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
  await waitFor(() => expect(renderChallenge).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it.each([
  '/oauth/device/?user_code=ABCD-EFGH',
  '/oauth/authorize/?client_id=example&response_type=code&state=original-state',
])('passes %s to signup as the post-verification destination', async returnTo => {
  ConfigStore.set('signupLocalities', ['de']);
  ConfigStore.set('localities', [{name: 'de', url: 'https://de.example.com'}]);
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: () => 42,
    });
  const onComplete = jest.fn();
  const result = {pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'};
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: result,
  });

  render(
    <SignupForm
      onComplete={onComplete}
      returnTo={returnTo}
      signupCaptcha={signupCaptcha}
    />
  );
  await fillSignup();
  await selectDataResidency('European Union');
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await waitFor(() => expect(onComplete).toHaveBeenCalledWith(result));
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({query: {next: returnTo}})
  );
});

it('sends the attribution in place of the in-app referrer', async () => {
  ConfigStore.set('signupLocalities', ['de']);
  ConfigStore.set('localities', [{name: 'de', url: 'https://de.example.com'}]);
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: () => 42,
    });
  const onComplete = jest.fn();
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: {pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'},
  });
  const attribution = {
    referrer: 'oauth-device',
    href: 'https://sentry.example.com/oauth/device/?client_id=example-client',
    referrerUrl: 'https://app.example.com/',
  };

  render(
    <SignupForm
      attribution={attribution}
      onComplete={onComplete}
      signupCaptcha={signupCaptcha}
    />
  );
  await fillSignup();
  await selectDataResidency('European Union');
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await waitFor(() => expect(onComplete).toHaveBeenCalled());
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({data: expect.objectContaining(attribution)})
  );
});

it('prepares v3 when the form opens and gets a fresh token at submission', async () => {
  ConfigStore.set('signupLocalities', ['de']);
  ConfigStore.set('localities', [
    {name: 'us', url: 'https://us.example.com'},
    {name: 'de', url: 'https://de.example.com'},
  ]);

  const onComplete = jest.fn();
  const result = {pendingVerification: true, verifyUrl: '/auth/signup/verify-email/'};
  const execute = jest.fn().mockResolvedValue('v3-token');
  const prepare = jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({execute, ready: callback => callback(), render: () => 42});
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: result,
  });

  render(<SignupForm onComplete={onComplete} signupCaptcha={signupCaptcha} />);

  expect(prepare).toHaveBeenCalled();
  await fillSignup();
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));
  expect(await screen.findByText('Select a data storage location')).toBeVisible();
  expect(execute).not.toHaveBeenCalled();
  expect(signup).not.toHaveBeenCalled();

  await selectDataResidency('European Union');
  await userEvent.click(screen.getByRole('button', {name: 'Create account'}));

  await waitFor(() => expect(onComplete).toHaveBeenCalledWith(result));
  expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  expect(execute).toHaveBeenCalledWith(42, {action: 'signup'});
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({
      data: expect.objectContaining({
        captchaToken: 'v3-token',
        captchaAction: 'signup',
        dataStorageLocation: 'de',
      }),
    })
  );
  expect(signup).not.toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({query: expect.objectContaining({next: expect.anything()})})
  );
});

it('retries signup with the inline v2 answer when GetSentry rejects the v3 token', async () => {
  const onComplete = jest.fn();
  let solveChallenge: ((token: string) => void) | undefined;
  let expireChallenge: (() => void) | undefined;
  jest.spyOn(recaptcha, 'loadRecaptcha').mockResolvedValue({
    execute: () => Promise.resolve('v3-token'),
    ready: callback => callback(),
    render: (_element, options) => {
      solveChallenge = options?.callback;
      expireChallenge = options?.['expired-callback'];
      return 42;
    },
  });
  const rejectV3 = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    statusCode: 422,
  });

  render(<SignupForm onComplete={onComplete} signupCaptcha={signupCaptcha} />);
  await fillSignup();
  await selectDataResidency('United States');
  const submit = screen.getByRole('button', {name: 'Create account'});
  expect(
    screen.queryByRole('group', {name: 'reCAPTCHA challenge'})
  ).not.toBeInTheDocument();
  await userEvent.click(submit);

  const challenge = await screen.findByRole('group', {name: 'reCAPTCHA challenge'});
  await waitFor(() => expect(solveChallenge).toBeDefined());
  expect(rejectV3).toHaveBeenCalledTimes(1);
  expect(submit).toBeDisabled();

  await userEvent.click(challenge);
  expect(challenge).toHaveFocus();
  await userEvent.click(screen.getByRole('textbox', {name: 'Name'}));
  expect(challenge).toBeVisible();
  expect(submit).toBeDisabled();

  act(() => solveChallenge?.('expiring-token'));
  expect(submit).toBeEnabled();
  act(() => expireChallenge?.());
  expect(submit).toBeDisabled();

  const rejectV2 = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    statusCode: 422,
  });
  const solvePreviousChallenge = solveChallenge;
  act(() => solvePreviousChallenge?.('rejected-v2-token'));
  await userEvent.click(submit);
  await waitFor(() => {
    expect(rejectV2).toHaveBeenCalledTimes(1);
    expect(solveChallenge).not.toBe(solvePreviousChallenge);
  });

  await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), ' Jr.');
  expect(submit).toBeDisabled();

  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: {nextUrl: '/oauth/device/'},
  });
  act(() => solveChallenge?.('v2-token'));
  await userEvent.click(submit);

  await waitFor(() =>
    expect(onComplete).toHaveBeenCalledWith({nextUrl: '/oauth/device/'})
  );
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({
      data: expect.objectContaining({
        captchaV2Token: 'v2-token',
        email: 'jane@example.com',
      }),
    })
  );
});

it('offers the inline challenge when the browser cannot get a v3 token', async () => {
  const renderChallenge = jest.fn();
  jest.spyOn(recaptcha, 'loadRecaptcha').mockResolvedValue({
    execute: () => Promise.reject(new Error('reCAPTCHA unavailable')),
    ready: callback => callback(),
    render: (_element, options) => {
      if (options?.sitekey === signupCaptcha.v2SiteKey) {
        renderChallenge();
      }
      return 42;
    },
  });
  const signup = MockApiClient.addMockResponse({url: '/signup/', method: 'POST'});

  render(<SignupForm onComplete={jest.fn()} signupCaptcha={signupCaptcha} />);
  await fillSignup();
  await selectDataResidency('United States');
  const submit = screen.getByRole('button', {name: 'Create account'});
  await userEvent.click(submit);

  await waitFor(() => expect(renderChallenge).toHaveBeenCalledTimes(1));
  expect(submit).toBeDisabled();
  expect(signup).not.toHaveBeenCalled();
});

it('shows a signup banner only for errors without field feedback', async () => {
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: () => 42,
    });
  MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    statusCode: 400,
    body: {email: ['This email is already registered.']},
  });

  render(<SignupForm onComplete={jest.fn()} signupCaptcha={signupCaptcha} />);
  await fillSignup();
  await selectDataResidency('United States');
  const submit = screen.getByRole('button', {name: 'Create account'});
  await userEvent.click(submit);

  expect(await screen.findByText('This email is already registered.')).toBeVisible();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();

  MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    statusCode: 429,
    body: {detail: 'Too many signup attempts.'},
  });
  const email = screen.getByRole('textbox', {name: 'Email'});
  await userEvent.clear(email);
  await userEvent.type(email, 'new@example.com');
  await userEvent.click(submit);

  expect(await screen.findByRole('alert')).toHaveTextContent('Too many signup attempts.');
});

it('lets the user submit without a rejected promo code', async () => {
  jest
    .spyOn(recaptcha, 'loadRecaptcha')
    .mockResolvedValue({
      execute: () => Promise.resolve('v3-token'),
      ready: callback => callback(),
      render: () => 42,
    });
  const rejectPromoCode = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    statusCode: 400,
    body: {promoCode: ['Invalid promo code.']},
  });
  const onComplete = jest.fn();
  render(<SignupForm onComplete={onComplete} signupCaptcha={signupCaptcha} />);
  await fillSignup();
  await selectDataResidency('United States');
  const promoCodeToggle = screen.getByRole('checkbox', {name: 'I have a promo code'});
  await userEvent.click(promoCodeToggle);
  await userEvent.type(screen.getByRole('textbox', {name: 'Promo code'}), 'INVALID');
  const submit = screen.getByRole('button', {name: 'Create account'});
  await userEvent.click(submit);

  expect(await screen.findByText('Invalid promo code.')).toBeVisible();
  expect(rejectPromoCode).toHaveBeenCalledTimes(1);

  const result = {nextUrl: '/onboarding/'};
  const signup = MockApiClient.addMockResponse({
    url: '/signup/',
    method: 'POST',
    body: result,
  });
  await userEvent.click(promoCodeToggle);
  await userEvent.click(submit);

  await waitFor(() => expect(onComplete).toHaveBeenCalledWith(result));
  expect(signup).toHaveBeenCalledWith(
    '/signup/',
    expect.objectContaining({data: expect.objectContaining({promoCode: ''})})
  );
});
