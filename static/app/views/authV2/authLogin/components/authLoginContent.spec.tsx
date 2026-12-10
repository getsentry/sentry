import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {AuthConfig} from 'sentry/types/auth';
import type {AuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';

import {AuthLoginContent} from './authLoginContent';

const authConfig: AuthConfig = {
  canRegister: false,
  githubLoginLink: '',
  googleLoginLink: '',
  hasNewsletter: false,
  pendingMfa: null,
  serverHostname: 'sentry.example.com',
  vstsLoginLink: '',
};

const providerConfig: AuthConfig = {
  ...authConfig,
  githubLoginLink: '/auth/login/github/',
  googleLoginLink: '/auth/login/google/',
};

const authOrganization: AuthOrganization = {
  authenticated: false,
  memberAuthenticated: false,
  canRegister: false,
  joinRequestUrl: null,
  loginMethod: 'password',
  ssoRequired: false,
  organization: {avatarUrl: null, name: 'Acme', slug: 'acme'},
  provider: null,
  warnings: [],
};

const ssoOrganization: AuthOrganization = {
  ...authOrganization,
  loginMethod: 'sso',
  ssoRequired: true,
  provider: {key: 'saml2', name: 'SAML'},
};

const defaultProps = {
  accountAuthConfig: authConfig,
  authOrganization: undefined,
  canRegister: false,
  hasAuthOrganizationError: false,
  hasInitialAuthConfigError: false,
  isAuthConfigFetching: false,
  isAuthOrganizationFetching: false,
  isOrganizationSlugInputVisible: false,
  loginConfig: authConfig,
  mainState: 'login',
  onAuthenticated: jest.fn(),
  onCancelMfa: jest.fn(),
  onCancelPendingMfa: jest.fn(),
  onClearOrganization: undefined,
  onClearOrganizationSso: undefined,
  onCloseOrganizationSlugInput: jest.fn(),
  onMfaRequired: jest.fn(),
  onOpenOrganizationSlugInput: jest.fn(),
  onRetryAuthConfig: jest.fn(),
  onRetryAuthOrganization: jest.fn(),
  onSelectOrganization: jest.fn(),
  organizationSlug: undefined,
  organizationSsoOnly: null,
  pendingMfaMethods: undefined,
  showEmailAuth: true,
} satisfies React.ComponentProps<typeof AuthLoginContent>;

describe('AuthLoginContent', () => {
  beforeAll(() => {
    Object.defineProperty(document, 'elementFromPoint', {
      configurable: true,
      value: jest.fn(() => null),
    });
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  afterAll(() => {
    Reflect.deleteProperty(document, 'elementFromPoint');
  });

  it('renders the heading and the email form by default', () => {
    render(<AuthLoginContent {...defaultProps} />);

    expect(screen.getByRole('heading', {name: 'Sign in to Sentry'})).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Email'})).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Organization SSO'})).toBeInTheDocument();
  });

  describe('canRegister', () => {
    it('links to registration when true', () => {
      render(<AuthLoginContent {...defaultProps} canRegister />);

      expect(screen.getByRole('link', {name: 'Create an account'})).toHaveAttribute(
        'href',
        '/auth/register/'
      );
    });

    it('hides the registration link when false', () => {
      render(<AuthLoginContent {...defaultProps} canRegister={false} />);

      expect(screen.queryByText(/New to Sentry/)).not.toBeInTheDocument();
    });
  });

  describe('accountAuthConfig', () => {
    it('renders provider buttons from the config', () => {
      render(<AuthLoginContent {...defaultProps} accountAuthConfig={providerConfig} />);

      expect(screen.getByRole('button', {name: 'GitHub'})).toHaveAttribute(
        'href',
        '/auth/login/github/'
      );
      expect(screen.getByRole('button', {name: 'Google'})).toHaveAttribute(
        'href',
        '/auth/login/google/'
      );
      expect(screen.queryByRole('button', {name: 'Azure'})).not.toBeInTheDocument();
    });

    it('renders no provider buttons when the config is withheld', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={undefined}
          loginConfig={providerConfig}
        />
      );

      expect(screen.queryByRole('button', {name: 'GitHub'})).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Google'})).not.toBeInTheDocument();
    });
  });

  describe('loginConfig', () => {
    it('does not drive the provider buttons', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={authConfig}
          loginConfig={providerConfig}
        />
      );

      expect(screen.queryByRole('button', {name: 'GitHub'})).not.toBeInTheDocument();
    });

    it('does not drive the registration link', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          canRegister={false}
          loginConfig={{...authConfig, canRegister: true}}
        />
      );

      expect(screen.queryByText(/New to Sentry/)).not.toBeInTheDocument();
    });
  });

  describe('showEmailAuth', () => {
    it('shows the email form and an "or" divider below provider buttons', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={providerConfig}
          showEmailAuth
        />
      );

      expect(screen.getByRole('textbox', {name: 'Email'})).toBeInTheDocument();
      expect(screen.getByText('or')).toBeInTheDocument();
    });

    it('hides the email form and the divider when false', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={providerConfig}
          showEmailAuth={false}
        />
      );

      expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
      expect(screen.queryByText('or')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'GitHub'})).toBeInTheDocument();
    });
  });

  describe('organizationSlug', () => {
    it('is sent with the email login as the destination hint', async () => {
      const request = MockApiClient.addMockResponse({
        url: '/auth/login/',
        method: 'POST',
        body: {nextUri: '/organizations/acme/', user: UserFixture()},
      });
      render(<AuthLoginContent {...defaultProps} organizationSlug="acme" />);

      await userEvent.type(screen.getByRole('textbox', {name: 'Email'}), 'a@example.com');
      await userEvent.type(screen.getByLabelText('Password'), 'secret');
      await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));

      await waitFor(() =>
        expect(request).toHaveBeenCalledWith(
          '/auth/login/',
          expect.objectContaining({
            data: {username: 'a@example.com', password: 'secret', orgSlug: 'acme'},
          })
        )
      );
    });

    it('is not used to pick the organization card', () => {
      render(<AuthLoginContent {...defaultProps} organizationSlug="acme" />);

      expect(screen.queryByText('Acme')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Organization SSO'})).toBeInTheDocument();
    });
  });

  describe('email authentication results', () => {
    it('calls onAuthenticated with the login result', async () => {
      const user = UserFixture();
      MockApiClient.addMockResponse({
        url: '/auth/login/',
        method: 'POST',
        body: {nextUri: '/organizations/', user},
      });
      render(<AuthLoginContent {...defaultProps} />);

      await userEvent.type(screen.getByRole('textbox', {name: 'Email'}), 'a@example.com');
      await userEvent.type(screen.getByLabelText('Password'), 'secret');
      await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));

      await waitFor(() =>
        expect(defaultProps.onAuthenticated).toHaveBeenCalledWith(
          expect.objectContaining({nextUri: '/organizations/', user})
        )
      );
      expect(defaultProps.onMfaRequired).not.toHaveBeenCalled();
    });

    it('calls onMfaRequired with the offered methods', async () => {
      MockApiClient.addMockResponse({
        url: '/auth/login/',
        method: 'POST',
        body: {mfaRequired: true, mfaMethods: [{id: 'totp'}, {id: 'recovery'}]},
      });
      render(<AuthLoginContent {...defaultProps} />);

      await userEvent.type(screen.getByRole('textbox', {name: 'Email'}), 'a@example.com');
      await userEvent.type(screen.getByLabelText('Password'), 'secret');
      await userEvent.click(screen.getByRole('button', {name: 'Log in to Sentry'}));

      await waitFor(() =>
        expect(defaultProps.onMfaRequired).toHaveBeenCalledWith([
          {id: 'totp'},
          {id: 'recovery'},
        ])
      );
      expect(defaultProps.onAuthenticated).not.toHaveBeenCalled();
    });
  });

  describe('organization switcher', () => {
    it('opens the slug input from the SSO button', async () => {
      render(<AuthLoginContent {...defaultProps} />);

      await userEvent.click(screen.getByRole('button', {name: 'Organization SSO'}));

      expect(defaultProps.onOpenOrganizationSlugInput).toHaveBeenCalledTimes(1);
    });

    it('shows the slug input when isOrganizationSlugInputVisible', async () => {
      render(<AuthLoginContent {...defaultProps} isOrganizationSlugInputVisible />);

      expect(
        screen.getByRole('textbox', {name: 'Organization Slug'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Organization SSO'})
      ).not.toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Cancel organization SSO'})
      );
      expect(defaultProps.onCloseOrganizationSlugInput).toHaveBeenCalledTimes(1);
    });

    it('selects a located organization', async () => {
      MockApiClient.addMockResponse({
        url: '/auth/organizations/acme/config/',
        body: authOrganization,
      });
      render(<AuthLoginContent {...defaultProps} isOrganizationSlugInputVisible />);

      await userEvent.type(
        screen.getByRole('textbox', {name: 'Organization Slug'}),
        'acme'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Locate'}));

      await waitFor(() =>
        expect(defaultProps.onSelectOrganization).toHaveBeenCalledWith('acme')
      );
    });

    it('shows the organization card in place of the slug controls', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          authOrganization={authOrganization}
          isOrganizationSlugInputVisible
        />
      );

      expect(screen.getByText('Acme')).toBeInTheDocument();
      expect(
        screen.queryByRole('textbox', {name: 'Organization Slug'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Organization SSO'})
      ).not.toBeInTheDocument();
    });

    it('lets the user clear the organization when onClearOrganization is set', async () => {
      const onClearOrganization = jest.fn();
      render(
        <AuthLoginContent
          {...defaultProps}
          authOrganization={authOrganization}
          onClearOrganization={onClearOrganization}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Clear organization login context'})
      );

      expect(onClearOrganization).toHaveBeenCalledTimes(1);
    });

    it('offers no clear button without onClearOrganization', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          authOrganization={authOrganization}
          onClearOrganization={undefined}
        />
      );

      expect(screen.getByText('Acme')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Clear organization login context'})
      ).not.toBeInTheDocument();
    });
  });

  describe('organization without a Single Sign-On provider', () => {
    it('offers no SSO button, since it can never be used', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={undefined}
          authOrganization={authOrganization}
          showEmailAuth={false}
        />
      );

      expect(screen.getByText('Acme')).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'SSO'})).not.toBeInTheDocument();
    });

    it('control: offers an enabled SSO button when the organization has a provider', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={undefined}
          authOrganization={ssoOrganization}
          showEmailAuth={false}
        />
      );

      expect(screen.getByRole('button', {name: 'SSO'})).toBeEnabled();
    });
  });

  describe('hasInitialAuthConfigError', () => {
    it('replaces the login form with a retry', async () => {
      render(<AuthLoginContent {...defaultProps} hasInitialAuthConfigError />);

      expect(screen.getByText('Unable to load the login page. Try again.')).toBeVisible();
      expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
      expect(screen.getByRole('heading', {name: 'Sign in to Sentry'})).toBeVisible();

      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
      expect(defaultProps.onRetryAuthConfig).toHaveBeenCalledTimes(1);
      expect(defaultProps.onRetryAuthOrganization).not.toHaveBeenCalled();
    });

    it('marks Retry busy while isAuthConfigFetching', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasInitialAuthConfigError
          isAuthConfigFetching
        />
      );

      expect(screen.getByRole('button', {name: 'Retry'})).toHaveAttribute(
        'aria-busy',
        'true'
      );
    });

    it('ignores isAuthOrganizationFetching', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasInitialAuthConfigError
          isAuthOrganizationFetching
        />
      );

      expect(screen.getByRole('button', {name: 'Retry'})).not.toHaveAttribute(
        'aria-busy',
        'true'
      );
    });
  });

  describe('hasAuthOrganizationError', () => {
    it('replaces the login form with an organization retry', async () => {
      render(<AuthLoginContent {...defaultProps} hasAuthOrganizationError />);

      expect(
        screen.getByText('Unable to load organization authentication. Please try again.')
      ).toBeVisible();
      expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
      expect(defaultProps.onRetryAuthOrganization).toHaveBeenCalledTimes(1);
      expect(defaultProps.onRetryAuthConfig).not.toHaveBeenCalled();
    });

    it('marks Retry busy while isAuthOrganizationFetching', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasAuthOrganizationError
          isAuthOrganizationFetching
        />
      );

      expect(screen.getByRole('button', {name: 'Retry'})).toHaveAttribute(
        'aria-busy',
        'true'
      );
    });

    it('ignores isAuthConfigFetching', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasAuthOrganizationError
          isAuthConfigFetching
        />
      );

      expect(screen.getByRole('button', {name: 'Retry'})).not.toHaveAttribute(
        'aria-busy',
        'true'
      );
    });
  });

  describe('pendingMfaMethods', () => {
    it('renders the second-factor step instead of the login form', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          pendingMfaMethods={[{id: 'totp'}, {id: 'recovery'}]}
        />
      );

      expect(screen.getByText('Enter the code from your Authenticator')).toBeVisible();
      expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Organization SSO'})
      ).not.toBeInTheDocument();
    });

    it('cancels through onCancelPendingMfa, not onCancelMfa', async () => {
      MockApiClient.addMockResponse({url: '/auth/2fa/', method: 'DELETE'});
      render(<AuthLoginContent {...defaultProps} pendingMfaMethods={[{id: 'totp'}]} />);

      await userEvent.click(screen.getByRole('button', {name: 'Back to Login'}));

      await waitFor(() =>
        expect(defaultProps.onCancelPendingMfa).toHaveBeenCalledTimes(1)
      );
      expect(defaultProps.onCancelMfa).not.toHaveBeenCalled();
    });

    it('ignores accountAuthConfig and showEmailAuth', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          accountAuthConfig={providerConfig}
          pendingMfaMethods={[{id: 'totp'}]}
          showEmailAuth
        />
      );

      expect(screen.queryByRole('button', {name: 'GitHub'})).not.toBeInTheDocument();
    });

    it('hides the registration link', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          canRegister
          pendingMfaMethods={[{id: 'totp'}]}
        />
      );

      expect(screen.queryByText(/New to Sentry/)).not.toBeInTheDocument();
    });
  });

  describe('organizationSsoOnly', () => {
    it('renders the required SSO card instead of the login form', () => {
      render(
        <AuthLoginContent {...defaultProps} organizationSsoOnly={ssoOrganization} />
      );

      expect(screen.getByText('Acme')).toBeInTheDocument();
      expect(screen.getByText('Members sign in with SAML')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'SSO'})).toBeInTheDocument();
      expect(screen.queryByRole('textbox', {name: 'Email'})).not.toBeInTheDocument();
      expect(screen.queryByText(/New to Sentry/)).not.toBeInTheDocument();
    });

    it('offers "Wrong organization" through onClearOrganizationSso', async () => {
      const onClearOrganizationSso = jest.fn();
      render(
        <AuthLoginContent
          {...defaultProps}
          onClearOrganizationSso={onClearOrganizationSso}
          organizationSsoOnly={ssoOrganization}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Wrong organization'}));

      expect(onClearOrganizationSso).toHaveBeenCalledTimes(1);
      expect(defaultProps.onCancelMfa).not.toHaveBeenCalled();
    });

    it('offers no way out without onClearOrganizationSso', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          onClearOrganizationSso={undefined}
          organizationSsoOnly={ssoOrganization}
        />
      );

      expect(
        screen.queryByRole('button', {name: 'Wrong organization'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Clear organization login context'})
      ).not.toBeInTheDocument();
    });

    it('does not use onClearOrganization', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          onClearOrganization={jest.fn()}
          organizationSsoOnly={ssoOrganization}
        />
      );

      expect(
        screen.queryByRole('button', {name: 'Wrong organization'})
      ).not.toBeInTheDocument();
    });
  });

  describe('state precedence', () => {
    it('prefers the auth config error over every other state', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasAuthOrganizationError
          hasInitialAuthConfigError
          organizationSsoOnly={ssoOrganization}
          pendingMfaMethods={[{id: 'totp'}]}
        />
      );

      expect(screen.getByText('Unable to load the login page. Try again.')).toBeVisible();
    });

    it('prefers the organization error over MFA and SSO', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          hasAuthOrganizationError
          organizationSsoOnly={ssoOrganization}
          pendingMfaMethods={[{id: 'totp'}]}
        />
      );

      expect(
        screen.getByText('Unable to load organization authentication. Please try again.')
      ).toBeVisible();
    });

    it('prefers MFA over required SSO', () => {
      render(
        <AuthLoginContent
          {...defaultProps}
          organizationSsoOnly={ssoOrganization}
          pendingMfaMethods={[{id: 'totp'}]}
        />
      );

      expect(screen.getByText('Enter the code from your Authenticator')).toBeVisible();
      expect(screen.queryByText('Members sign in with SAML')).not.toBeInTheDocument();
    });
  });
});
