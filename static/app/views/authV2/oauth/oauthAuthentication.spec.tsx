import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import type {AuthConfig} from 'sentry/types/auth';

import {OAuthAuthentication} from './oauthAuthentication';

it.each([
  {ssoRequired: false, authenticated: false, showAccountLogin: true},
  {ssoRequired: true, authenticated: false, showAccountLogin: false},
  {ssoRequired: true, authenticated: true, showAccountLogin: true},
])(
  'offers account login=$showAccountLogin when SSO required=$ssoRequired and authenticated=$authenticated',
  async ({ssoRequired, authenticated, showAccountLogin}) => {
    MockApiClient.addMockResponse({
      url: '/auth/organizations/org-slug/config/',
      body: {
        organization: {name: 'Example Org', slug: 'org-slug', avatarUrl: null},
        provider: {key: 'saml2', name: 'SAML'},
        loginMethod: 'sso',
        ssoRequired,
        authenticated,
      },
    });
    render(
      <OAuthAuthentication
        authConfig={{
          pendingMfa: null,
          serverHostname: 'sentry.example.com',
          canRegister: true,
          hasNewsletter: false,
          singleOrganizationSlug: 'org-slug',
          googleLoginLink: '/auth/google/',
        }}
        returnTo="/oauth/authorize/"
        onAuthenticated={jest.fn()}
      />
    );
    await waitFor(() => expect(screen.getByRole('button', {name: 'SSO'})).toBeVisible());
    expect(screen.queryAllByRole('button', {name: 'Google'})).toHaveLength(
      showAccountLogin ? 1 : 0
    );
    expect(screen.queryAllByRole('textbox', {name: 'Email'})).toHaveLength(
      showAccountLogin ? 1 : 0
    );
    expect(screen.queryAllByRole('link', {name: 'Create an account'})).toHaveLength(
      showAccountLogin ? 1 : 0
    );
    expect(
      screen.queryAllByText(
        'New to Sentry? Sign in with SAML to create your account. If you can’t, ask an admin of Example Org for access.'
      )
    ).toHaveLength(showAccountLogin ? 0 : 1);
  }
);

function renderWithoutOrganization(authConfig: Partial<AuthConfig>) {
  render(
    <OAuthAuthentication
      authConfig={{
        pendingMfa: null,
        serverHostname: 'sentry.example.com',
        canRegister: false,
        hasNewsletter: false,
        ...authConfig,
      }}
      returnTo="/oauth/authorize/"
      onAuthenticated={jest.fn()}
    />
  );
}

it.each([
  {authConfig: {canRegister: true}},
  {authConfig: {canRegister: true, signupUrl: 'https://example.com/signup/'}},
])('links to registration when it is enabled', async ({authConfig}) => {
  renderWithoutOrganization(authConfig);
  expect(await screen.findByRole('link', {name: 'Create an account'})).toHaveAttribute(
    'href',
    '/auth/register/'
  );
});

it('links to the external signup with the OAuth destination', async () => {
  renderWithoutOrganization({signupUrl: 'https://example.com/signup/'});
  const link = await screen.findByRole('link', {name: 'Create an account'});
  const href = new URL(link.getAttribute('href')!);
  expect(href.origin + href.pathname).toBe('https://example.com/signup/');
  expect(href.searchParams.get('next')).toBe(
    new URL('/oauth/authorize/', window.location.origin).toString()
  );
});

it('tells the person to ask an admin when registration is unavailable', async () => {
  renderWithoutOrganization({});
  expect(await screen.findByRole('textbox', {name: 'Email'})).toBeVisible();
  expect(screen.queryByRole('link', {name: 'Create an account'})).not.toBeInTheDocument();
  expect(
    screen.getByText('New to Sentry? Ask a Sentry admin to invite you.')
  ).toBeVisible();
});

it('shows no account creation hint while MFA is pending', async () => {
  renderWithoutOrganization({
    canRegister: true,
    pendingMfa: {mfaRequired: true, mfaMethods: [{id: 'totp'}]},
  });
  expect(await screen.findByText('Enter the code from your Authenticator')).toBeVisible();
  expect(screen.queryByText(/New to Sentry\?/)).not.toBeInTheDocument();
});
