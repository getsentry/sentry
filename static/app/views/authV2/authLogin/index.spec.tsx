import {Fragment} from 'react';
import {focusManager} from '@tanstack/react-query';
import Cookies from 'js-cookie';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import type {AuthConfig} from 'sentry/types/auth';
import {trackAnalytics} from 'sentry/utils/analytics';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {AuthPageLoadingProvider} from 'sentry/views/authV2/useAuthPageLoading';

import type {AuthOrganization} from './hooks/useAuthOrganization';
import AuthLogin from './index';
import type {AuthenticatedResult} from './types';

jest.mock('sentry/utils/analytics');

const NOT_A_MEMBER_WARNING =
  'Your account (demo@example.com) is not a member of the Acme organization. Ask an organization admin to invite you, or sign in with a different account.';

const passwordOrganization: AuthOrganization = {
  authenticated: true,
  memberAuthenticated: false,
  canRegister: false,
  joinRequestUrl: '/join-request/acme/',
  loginMethod: 'password',
  ssoRequired: false,
  organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
  provider: null,
  warnings: [NOT_A_MEMBER_WARNING],
};

describe('AuthLogin', () => {
  beforeAll(() => {
    Object.defineProperty(document, 'elementFromPoint', {
      configurable: true,
      value: jest.fn(() => null),
    });
  });

  beforeEach(() => {
    jest.mocked(trackAnalytics).mockClear();
    ConfigStore.set('singleOrganization', false);
  });

  afterEach(() => {
    focusManager.setFocused(undefined);
    Cookies.remove('sentry-signup-preview');
  });

  afterAll(() => {
    Reflect.deleteProperty(document, 'elementFromPoint');
  });

  function mockAuthConfig(singleOrganizationSlug?: string) {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
        ...(singleOrganizationSlug ? {singleOrganizationSlug} : {}),
      } satisfies AuthConfig,
    });
  }

  function mockDemoOrganizationConfig() {
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: '/join-request/acme/',
        loginMethod: 'demo',
        ssoRequired: false,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: null,
        warnings: [],
      },
    });
  }

  function renderWithLoadingState() {
    return render(
      <AuthPageLoadingProvider>
        {isLoading => (
          <Fragment>
            <div>{isLoading ? 'Loading authentication' : 'Authentication ready'}</div>
            <AuthLogin />
          </Fragment>
        )}
      </AuthPageLoadingProvider>
    );
  }

  it('does not render the sign-in flow while auth config is loading', async () => {
    const authConfig = Promise.withResolvers<AuthConfig>();
    MockApiClient.addMockResponse({url: '/auth/config/', body: () => authConfig.promise});

    renderWithLoadingState();

    expect(screen.getByText('Loading authentication')).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Organization SSO'})
    ).not.toBeInTheDocument();

    act(() => {
      authConfig.resolve({
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
      });
    });

    expect(
      await screen.findByRole('heading', {name: 'Sign in to Sentry'})
    ).toBeInTheDocument();
    expect(screen.getByText('Authentication ready')).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'auth.login.rendered',
      {organization: null, entrypoint: 'generic', state: 'login'},
      {startSession: true}
    );
  });

  it('shows a retry when the initial auth config request fails', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/auth/config/',
      statusCode: 503,
      body: {detail: 'Config unavailable'},
    });

    renderWithLoadingState();

    expect(
      await screen.findByText('Unable to load the login page. Try again.')
    ).toBeVisible();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  });

  it('redirects when the auth config only contains a next URI', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });

    renderWithLoadingState();

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
    expect(screen.getByText('Loading authentication')).toBeInTheDocument();
  });

  it('replaces the generic login route and shows password auth for a single org', async () => {
    ConfigStore.set('singleOrganization', true);
    mockAuthConfig('sentry');
    MockApiClient.addMockResponse({
      url: '/auth/organizations/sentry/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'password',
        ssoRequired: false,
        organization: {avatarUrl: null, name: 'Sentry', slug: 'sentry'},
        provider: null,
        warnings: [],
      },
    });

    const {router} = render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    await waitFor(() => {
      expect(screen.getByText('Sentry')).toBeVisible();
      expect(screen.getByRole('textbox', {name: 'Email'})).toBeVisible();
      expect(screen.getByLabelText('Password')).toBeVisible();
    });
    expect(router.location.pathname).toBe('/auth/login/sentry/');
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
    expect(
      screen.queryByRole('button', {name: 'Clear organization login context'})
    ).not.toBeInTheDocument();
  });

  it('shows both SSO and password auth when SSO is optional for a single org', async () => {
    ConfigStore.set('singleOrganization', true);
    mockAuthConfig('sentry');
    MockApiClient.addMockResponse({
      url: '/auth/organizations/sentry/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: false,
        organization: {avatarUrl: null, name: 'Sentry', slug: 'sentry'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/sentry/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    expect(await screen.findByRole('textbox', {name: 'Email'})).toBeVisible();
    expect(screen.getByLabelText('Password')).toBeVisible();
    expect(screen.getByRole('button', {name: 'SSO'})).toBeEnabled();
    expect(
      screen.queryByRole('button', {name: 'Clear organization login context'})
    ).not.toBeInTheDocument();
  });

  it('offers password auth to an authenticated user without single-org access', async () => {
    ConfigStore.set('singleOrganization', true);
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/sentry/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/sentry/config/',
      body: {
        authenticated: true,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'password',
        ssoRequired: false,
        organization: {avatarUrl: null, name: 'Sentry', slug: 'sentry'},
        provider: null,
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/sentry/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    expect(await screen.findByRole('textbox', {name: 'Email'})).toBeVisible();
    expect(screen.getByLabelText('Password')).toBeVisible();
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
    expect(
      screen.queryByRole('button', {name: 'Clear organization login context'})
    ).not.toBeInTheDocument();
  });

  it('requires SSO without offering another org in single-org mode', async () => {
    ConfigStore.set('singleOrganization', true);
    mockAuthConfig('sentry');
    MockApiClient.addMockResponse({
      url: '/auth/organizations/sentry/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Sentry', slug: 'sentry'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/sentry/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    expect(await screen.findByRole('button', {name: 'SSO'})).toBeEnabled();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Wrong organization'})
    ).not.toBeInTheDocument();
  });

  it('authenticates a demo organization before rendering the sign-in flow', async () => {
    const demoLogin = Promise.withResolvers<AuthenticatedResult>();
    mockAuthConfig();
    mockDemoOrganizationConfig();
    const request = MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/demo/',
      method: 'POST',
      body: () => demoLogin.promise,
    });

    render(
      <AuthPageLoadingProvider>
        {isLoading => (
          <Fragment>
            <div>{isLoading ? 'Loading authentication' : 'Authentication ready'}</div>
            <AuthLogin />
          </Fragment>
        )}
      </AuthPageLoadingProvider>,
      {
        initialRouterConfig: {
          location: {pathname: '/auth/login/acme/'},
          route: '/auth/login/:orgSlug/',
        },
      }
    );

    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    expect(request).toHaveBeenCalledWith(
      '/auth/organizations/acme/demo/',
      expect.objectContaining({method: 'POST', data: {nextUri: null}})
    );
    expect(screen.getByText('Loading authentication')).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();

    act(() => {
      demoLogin.resolve({nextUri: '/organizations/acme/issues/', user: UserFixture()});
    });

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
    expect(screen.getByText('Loading authentication')).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
  });

  it('uses the existing MFA flow for demo authentication', async () => {
    mockAuthConfig();
    mockDemoOrganizationConfig();
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/demo/',
      method: 'POST',
      statusCode: 202,
      body: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(await screen.findByRole('textbox', {name: 'One-time password'})).toBeVisible();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
  });

  it('renders the error boundary when demo authentication fails', async () => {
    const errorSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    mockAuthConfig();
    mockDemoOrganizationConfig();
    const request = MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/demo/',
      method: 'POST',
      statusCode: 503,
      body: {detail: 'Demo login unavailable'},
    });

    render(
      <ErrorBoundary>
        <AuthLogin />
      </ErrorBoundary>,
      {
        initialRouterConfig: {
          location: {pathname: '/auth/login/acme/'},
          route: '/auth/login/:orgSlug/',
        },
      }
    );

    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    expect(await screen.findByTestId('error-boundary')).toBeVisible();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(1);
    errorSpy.mockRestore();
  });

  it('focuses organization SSO when the authenticated user still requires it', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: true,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'SSO'})).toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Clear organization login context'})
    ).not.toBeInTheDocument();
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
  });

  it('resumes on focus after SSO completes in another tab', async () => {
    mockAuthConfig();
    const organizationAuth = {
      authenticated: false,
      memberAuthenticated: false,
      canRegister: false,
      joinRequestUrl: null,
      loginMethod: 'sso',
      ssoRequired: true,
      organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
      provider: {key: 'saml2', name: 'SAML'},
      warnings: [],
    };
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: organizationAuth,
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(await screen.findByRole('button', {name: 'SSO'})).toBeVisible();
    act(() => focusManager.setFocused(false));

    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {...organizationAuth, authenticated: true, memberAuthenticated: true},
    });

    act(() => focusManager.setFocused(true));

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
  });

  it('keeps the loaded organization login when a focus refetch fails', async () => {
    mockAuthConfig();
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(await screen.findByRole('button', {name: 'SSO'})).toBeVisible();
    act(() => focusManager.setFocused(false));

    const failedRefetch = MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      statusCode: 503,
      body: {detail: 'Provider unavailable'},
    });

    act(() => focusManager.setFocused(true));

    await waitFor(() => expect(failedRefetch).toHaveBeenCalled());
    expect(screen.getByRole('button', {name: 'SSO'})).toBeVisible();
    expect(
      screen.queryByText('Unable to load organization authentication. Please try again.')
    ).not.toBeInTheDocument();
  });

  it('redirects when the authenticated user can access the organization', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: true,
        memberAuthenticated: true,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
  });

  it('redirects when the authenticated organization is not found', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      statusCode: 404,
      body: {detail: 'Organization not found'},
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
    expect(
      screen.queryByRole('heading', {name: 'Sign in to Sentry'})
    ).not.toBeInTheDocument();
  });

  it('shows a retry when the authenticated organization lookup fails', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {nextUri: '/organizations/acme/issues/'},
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      statusCode: 503,
      body: {detail: 'Provider unavailable'},
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(
      await screen.findByText(
        'Unable to load organization authentication. Please try again.'
      )
    ).toBeVisible();
    expect(screen.getByRole('button', {name: 'Retry'})).toBeEnabled();
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
  });

  it('renders authentication providers from the auth config', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '/identity/login/github/',
        googleLoginLink: '/identity/login/google/',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '/identity/login/vsts/',
      } satisfies AuthConfig,
    });

    render(<AuthLogin />);

    expect(await screen.findByRole('button', {name: 'Google'})).toHaveAttribute(
      'href',
      '/identity/login/google/'
    );
    expect(screen.getByRole('button', {name: 'GitHub'})).toHaveAttribute(
      'href',
      '/identity/login/github/'
    );
    expect(screen.getByRole('button', {name: 'Azure'})).toHaveAttribute(
      'href',
      '/identity/login/vsts/'
    );
    expect(screen.getByRole('link', {name: 'Create an account'})).toHaveAttribute(
      'href',
      '/auth/register/'
    );
  });

  it('renders social login providers after the built-in providers', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '/identity/login/github/',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        socialLoginProviders: [
          {
            key: 'example-idp',
            label: 'Example IdP',
            loginLink: '/identity/login/example-idp/',
            iconUrl: '/_static/example-idp.svg',
          },
        ],
      } satisfies AuthConfig,
    });

    render(<AuthLogin />);

    const socialButton = await screen.findByRole('button', {name: 'Example IdP'});
    expect(socialButton).toHaveAttribute('href', '/identity/login/example-idp/');
    expect(within(socialButton).getByRole('presentation')).toHaveAttribute(
      'src',
      '/_static/example-idp.svg'
    );
    expect(
      screen
        .getAllByRole('button', {name: /^(GitHub|Example IdP)$/})
        .map(button => button.textContent)
    ).toEqual(['GitHub', 'Example IdP']);
  });

  it('links to registration when the SaaS signup preview is enabled', async () => {
    registerOverride(
      'component:signup-form',
      () =>
        function SignupPreview() {
          return null;
        }
    );
    Cookies.set('sentry-signup-preview', '1');
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: false,
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        signupCaptcha: {v2SiteKey: 'v2-key', v3SiteKey: 'v3-key'},
      } satisfies AuthConfig,
    });

    render(<AuthLogin />);

    expect(await screen.findByRole('link', {name: 'Create an account'})).toHaveAttribute(
      'href',
      '/auth/register/'
    );
  });

  it('renders warnings above the configured login banner', async () => {
    const authConfig: AuthConfig = {
      canRegister: true,
      githubLoginLink: '',
      googleLoginLink: '',
      hasNewsletter: false,
      loginBannerMarkdown:
        'Try agent monitoring. [Learn more](https://example.com/agents).',
      pendingMfa: null,
      serverHostname: 'sentry.example.com',
      vstsLoginLink: '',
      warning: 'Your session has expired.',
    };
    MockApiClient.addMockResponse({url: '/auth/config/', body: authConfig});

    render(<AuthLogin />);

    const warning = await screen.findByText('Your session has expired.');
    const bannerLink = screen.getByRole('link', {name: 'Learn more'});

    expect(bannerLink).toHaveAttribute('href', 'https://example.com/agents');
    expect(warning.compareDocumentPosition(bannerLink)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    );
  });

  it('does not render a banner without banner configuration', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
      } satisfies AuthConfig,
    });

    render(<AuthLogin />);

    expect(await screen.findByRole('heading', {name: 'Sign in to Sentry'})).toBeVisible();
    expect(screen.queryByRole('link', {name: 'Learn more'})).not.toBeInTheDocument();
  });

  it('replaces organization lookup with the organization context', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
      } satisfies AuthConfig,
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: '/join-request/acme/',
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });
    const {router} = render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Organization SSO'}));
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Organization Slug'}),
      'acme'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Locate'}));

    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Organization SSO'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'SSO'})).toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
    expect(screen.queryByText('or')).not.toBeInTheDocument();
    await userEvent.hover(screen.getByRole('img', {name: 'More information'}));
    expect(
      await screen.findByText(
        'This organization requires SSO authentication. You may still log in with an email and password to access other organizations and account settings.'
      )
    ).toBeVisible();

    await userEvent.click(screen.getByRole('button', {name: 'Wrong organization'}));
    expect(router.location.pathname).toBe('/auth/login/');
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Organization SSO'})).toBeVisible()
    );
    expect(
      screen.queryByRole('textbox', {name: 'Organization Slug'})
    ).not.toBeInTheDocument();
  });

  it('performs a full-page navigation after password authentication', async () => {
    mockAuthConfig();
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'password',
        ssoRequired: false,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: null,
        warnings: [],
      },
    });
    const request = MockApiClient.addMockResponse({
      url: '/auth/login/',
      method: 'POST',
      body: {nextUri: 'https://acme.sentry.io/issues/', user: UserFixture()},
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Email'}),
      'user@example.com'
    );
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        '/auth/login/',
        expect.objectContaining({
          method: 'POST',
          data: {username: 'user@example.com', password: 'secret', orgSlug: 'acme'},
        })
      )
    );
    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        'https://acme.sentry.io/issues/'
      )
    );
  });

  it('performs a full-page navigation after second-factor authentication', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '/identity/login/github/',
        googleLoginLink: '/identity/login/google/',
        hasNewsletter: false,
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '/identity/login/vsts/',
      } satisfies AuthConfig,
    });
    MockApiClient.addMockResponse({
      url: '/auth/login/',
      method: 'POST',
      statusCode: 202,
      body: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
    });
    MockApiClient.addMockResponse({
      url: '/auth/2fa/',
      method: 'POST',
      body: {nextUri: '/organizations/acme/issues/', user: UserFixture()},
    });

    render(<AuthLogin />);

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Email'}),
      'user@example.com'
    );
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));

    const otpInput = await screen.findByRole('textbox', {name: 'One-time password'});
    expect(screen.queryByRole('button', {name: 'Google'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'GitHub'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Azure'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Organization SSO'})
    ).not.toBeInTheDocument();
    expect(screen.queryByText('or')).not.toBeInTheDocument();

    await userEvent.type(otpInput, '123456');

    await waitFor(() =>
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        '/organizations/acme/issues/'
      )
    );
  });

  it('resumes a pending second-factor authentication', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
      },
    });

    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: '/join-request/acme/',
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/acme/'},
        route: '/auth/login/:orgSlug/',
      },
    });

    expect(await screen.findByRole('textbox', {name: 'One-time password'})).toBeVisible();
    expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
    expect(screen.queryByText('Acme')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'SSO'})).not.toBeInTheDocument();
    expect(screen.queryByText('or')).not.toBeInTheDocument();
  });

  it('returns to login when auth config fails to refetch after cancellation', async () => {
    MockApiClient.addMockResponse({
      url: '/auth/config/',
      body: {
        canRegister: true,
        githubLoginLink: '',
        googleLoginLink: '',
        hasNewsletter: false,
        pendingMfa: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
        serverHostname: 'sentry.example.com',
        vstsLoginLink: '',
      },
    });
    MockApiClient.addMockResponse({
      url: '/auth/organizations/acme/config/',
      body: {
        authenticated: false,
        memberAuthenticated: false,
        canRegister: false,
        joinRequestUrl: null,
        loginMethod: 'sso',
        ssoRequired: true,
        organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
        provider: {key: 'saml2', name: 'SAML'},
        warnings: [],
      },
    });

    render(<AuthLogin />, {
      initialRouterConfig: {
        location: {pathname: '/auth/login/'},
        route: '/auth/login/:orgSlug?/',
      },
    });

    const cancelRequest = MockApiClient.addMockResponse({
      url: '/auth/2fa/',
      method: 'DELETE',
      statusCode: 204,
    });
    const configRefetch = MockApiClient.addMockResponse({
      url: '/auth/config/',
      statusCode: 503,
      body: {detail: 'Config unavailable'},
    });
    await userEvent.click(await screen.findByRole('button', {name: 'Back to Login'}));
    await waitFor(() => expect(cancelRequest).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(screen.getByRole('textbox', {name: 'Email'})).toBeVisible()
    );
    await waitFor(() => expect(configRefetch).toHaveBeenCalledTimes(1));
    await userEvent.click(screen.getByRole('button', {name: 'Organization SSO'}));
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Organization Slug'}),
      'acme'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Locate'}));

    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'SSO'})).toBeInTheDocument();
    expect(
      screen.queryByRole('textbox', {name: 'One-time password'})
    ).not.toBeInTheDocument();
  });

  describe('for an authenticated user who is not a member of the organization', () => {
    beforeEach(() => {
      // The session is authenticated, so the global config only holds a next URI.
      MockApiClient.addMockResponse({
        url: '/auth/config/',
        body: {nextUri: '/organizations/'},
      });
    });

    afterAll(() => {
      Reflect.deleteProperty(document, 'elementFromPoint');
    });

    describe('reported problem: organization without SSO', () => {
      beforeEach(() => {
        MockApiClient.addMockResponse({
          url: '/auth/organizations/acme/config/',
          body: passwordOrganization,
        });
      });

      it('offers the email and password form', async () => {
        render(<AuthLogin />, {
          initialRouterConfig: {
            location: {pathname: '/auth/login/acme/'},
            route: '/auth/login/:orgSlug/',
          },
        });

        expect(await screen.findByText('Acme')).toBeInTheDocument();
        expect(screen.getByRole('textbox', {name: 'Email'})).toBeInTheDocument();
        expect(screen.getByLabelText('Password')).toBeInTheDocument();
      });

      it('does not offer a Single Sign-On button for an organization without a provider', async () => {
        render(<AuthLogin />, {
          initialRouterConfig: {
            location: {pathname: '/auth/login/acme/'},
            route: '/auth/login/:orgSlug/',
          },
        });

        expect(await screen.findByText('Acme')).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'SSO'})).not.toBeInTheDocument();
      });

      it('does not redirect away', async () => {
        render(<AuthLogin />, {
          initialRouterConfig: {
            location: {pathname: '/auth/login/acme/'},
            route: '/auth/login/:orgSlug/',
          },
        });

        expect(await screen.findByText('Acme')).toBeInTheDocument();
        expect(testableWindowLocation.assign).not.toHaveBeenCalled();
      });
    });

    describe('control: same organization for a visitor without a session', () => {
      it('shows the email and password form', async () => {
        MockApiClient.addMockResponse({
          url: '/auth/config/',
          body: {
            canRegister: true,
            githubLoginLink: '',
            googleLoginLink: '',
            hasNewsletter: false,
            pendingMfa: null,
            serverHostname: 'sentry.example.com',
            vstsLoginLink: '',
          },
        });
        MockApiClient.addMockResponse({
          url: '/auth/organizations/acme/config/',
          body: {...passwordOrganization, authenticated: false, warnings: []},
        });

        render(<AuthLogin />, {
          initialRouterConfig: {
            location: {pathname: '/auth/login/acme/'},
            route: '/auth/login/:orgSlug/',
          },
        });

        expect(await screen.findByRole('textbox', {name: 'Email'})).toBeInTheDocument();
        expect(screen.getByLabelText('Password')).toBeInTheDocument();
      });
    });

    describe('control: organization that requires SSO', () => {
      it('keeps the SSO card in focus without the email form', async () => {
        MockApiClient.addMockResponse({
          url: '/auth/organizations/acme/config/',
          body: {
            ...passwordOrganization,
            loginMethod: 'sso',
            ssoRequired: true,
            provider: {key: 'saml2', name: 'SAML'},
          } satisfies AuthOrganization,
        });

        render(<AuthLogin />, {
          initialRouterConfig: {
            location: {pathname: '/auth/login/acme/'},
            route: '/auth/login/:orgSlug/',
          },
        });

        expect(await screen.findByRole('button', {name: 'SSO'})).toBeEnabled();
        expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
        await waitFor(() => expect(testableWindowLocation.assign).not.toHaveBeenCalled());
      });
    });
  });
});
