import {ApiTokenFixture} from 'sentry-fixture/apiToken';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import ApiNewToken from './apiNewToken';

describe('ApiNewToken', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set('features', new Set());
  });

  it('renders', () => {
    render(<ApiNewToken />);
  });

  it('renders with disabled "Create Token" button', () => {
    render(<ApiNewToken />);

    expect(screen.getByRole('button', {name: 'Create Token'})).toBeDisabled();
  });

  it('submits with correct hierarchical scopes', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);
    const createButton = screen.getByRole('button', {name: 'Create Token'});

    const selectByValue = (name: string, value: string) =>
      selectEvent.select(screen.getByRole('combobox', {name}), value);

    // Assigning Admin here will also grant read + write access to the resource
    await selectByValue('Project', 'Admin');
    await selectByValue('Release', 'Admin');
    await selectByValue('Team', 'Admin');
    await selectByValue('Issue & Event', 'Admin');
    await selectByValue('Organization', 'Admin');
    await selectByValue('Member', 'Admin');

    await userEvent.click(createButton);

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            scopes: expect.arrayContaining([
              'project:read',
              'project:write',
              'project:admin',
              'project:releases',
              'team:read',
              'team:write',
              'team:admin',
              'event:read',
              'event:write',
              'event:admin',
              'org:read',
              'org:write',
              'org:admin',
              'org:integrations',
              'member:read',
              'member:write',
              'member:admin',
            ]),
          }),
        })
      )
    );
  });

  it('creates token with optional name', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);
    const createButton = screen.getByRole('button', {name: 'Create Token'});

    const selectByValue = (name: string, value: string) =>
      selectEvent.select(screen.getByRole('combobox', {name}), value);

    await selectByValue('Project', 'Admin');
    await selectByValue('Release', 'Admin');

    await userEvent.type(screen.getByLabelText('Name'), 'My Token');

    await userEvent.click(createButton);

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            name: 'My Token',
            scopes: expect.arrayContaining([
              'project:read',
              'project:write',
              'project:admin',
              'project:releases',
            ]),
          }),
        })
      )
    );
  });

  it('creates token without name', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);
    const createButton = screen.getByRole('button', {name: 'Create Token'});

    const selectByValue = (name: string, value: string) =>
      selectEvent.select(screen.getByRole('combobox', {name}), value);

    await selectByValue('Project', 'Admin');
    await selectByValue('Release', 'Admin');

    await userEvent.click(createButton);

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            name: '', // expect a blank name
            scopes: expect.arrayContaining([
              'project:read',
              'project:write',
              'project:admin',
              'project:releases',
            ]),
          }),
        })
      )
    );
  });

  it('shows new token modal after successful creation', async () => {
    MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
      body: ApiTokenFixture({token: 'sntrys_test_token_123'}),
    });

    render(<ApiNewToken />);
    renderGlobalModal();

    await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    expect(await screen.findByLabelText('Generated token')).toHaveValue(
      'sntrys_test_token_123'
    );
  });

  it('displays permissions preview when scopes are selected', async () => {
    render(<ApiNewToken />);

    await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
    expect(screen.getByText(/project:read/)).toBeInTheDocument();

    await selectEvent.select(screen.getByRole('combobox', {name: 'Team'}), 'Admin');
    expect(screen.getByText(/team:admin/)).toBeInTheDocument();
  });

  it('shows error message when token creation fails', async () => {
    jest.spyOn(toast, 'error');

    MockApiClient.addMockResponse({method: 'POST', url: '/api-tokens/', statusCode: 400});

    render(<ApiNewToken />);

    await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it('does not render CI-only permissions for personal tokens', () => {
    render(<ApiNewToken />);
    expect(
      screen.queryByRole('checkbox', {name: 'Continuous Integration (CI)'})
    ).not.toBeInTheDocument();
  });

  it('does not render granular permissions without the flag', () => {
    render(<ApiNewToken />);
    expect(screen.getByRole('combobox', {name: 'Project'})).toBeInTheDocument();
    expect(screen.queryByRole('combobox', {name: 'Dashboards'})).not.toBeInTheDocument();
  });

  it('submits attachment scopes', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Attachments'}),
      'Read & Write'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            scopes: ['attachment:read', 'attachment:write'],
          }),
        })
      )
    );
  });

  it('submits saved query scopes', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Saved Queries'}),
      'Read & Write'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            scopes: ['saved_query:read', 'saved_query:write'],
          }),
        })
      )
    );
  });

  it('submits user preference scopes', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'User Preferences'}),
      'Read & Write'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            scopes: ['user_preference:read', 'user_preference:write'],
          }),
        })
      )
    );
  });

  it.each([
    {selection: 'Read', scopes: ['inbox:read']},
    {selection: 'Read & Write', scopes: ['inbox:read', 'inbox:write']},
  ])('submits personal inbox scopes for $selection', async ({selection, scopes}) => {
    const createToken = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });
    render(<ApiNewToken />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Personal Inbox'}),
      selection
    );
    expect(screen.getByText(scopes.join(', '))).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    expect(createToken).toHaveBeenCalledWith(
      '/api-tokens/',
      expect.objectContaining({data: expect.objectContaining({scopes})})
    );
  });

  it('submits service account scopes', async () => {
    const assignMock = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });

    render(<ApiNewToken />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Service Accounts'}),
      'Read & Write'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({
          data: expect.objectContaining({
            scopes: ['service_account:read', 'service_account:write'],
          }),
        })
      )
    );
  });

  describe('with permission-bundles', () => {
    const organization = OrganizationFixture({features: ['permission-bundles']});

    function mockScopeBundles() {
      return MockApiClient.addMockResponse({
        url: '/scope-bundles/',
        body: {
          'bundle:read_only': {
            label: 'Read-only bundle',
            description: 'Read access across Sentry.',
            permissions: [
              {
                label: 'Teams',
                description: 'View teams and their membership.',
                scopes: ['team:read'],
              },
              {
                label: 'Alerts',
                description: 'View alert rules.',
                scopes: ['alerts:read'],
              },
            ],
          },
        },
      });
    }

    it('hides bundles without the flag', () => {
      const scopeBundles = mockScopeBundles();
      render(<ApiNewToken />);
      expect(screen.queryByRole('radio', {name: /^Custom/})).not.toBeInTheDocument();
      expect(scopeBundles).not.toHaveBeenCalled();
    });

    it('offers each bundle and custom permissions, with nothing chosen', async () => {
      mockScopeBundles();
      render(<ApiNewToken />, {organization});

      expect(
        await screen.findByRole('radio', {name: /^Read-only bundle/})
      ).not.toBeChecked();
      expect(screen.getByRole('radio', {name: /^Custom/})).not.toBeChecked();
      expect(screen.queryByRole('combobox', {name: 'Project'})).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Create Token'})).toBeDisabled();
      expect(screen.getByLabelText('experimental')).toBeInTheDocument();
      expect(screen.getByText(/Sentry-managed group of permissions/)).toBeInTheDocument();
      expect(
        screen.getByText(/Your role still limits every permission/)
      ).toBeInTheDocument();
    });

    it('lists the permissions a bundle includes', async () => {
      mockScopeBundles();
      render(<ApiNewToken />, {organization});

      expect(await screen.findByText('Read access across Sentry.')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'View permissions'}));
      expect(screen.getByText('View teams and their membership.')).toBeInTheDocument();
      expect(screen.getByText('View alert rules.')).toBeInTheDocument();
    });

    it('shows custom permissions only while custom is chosen', async () => {
      mockScopeBundles();
      render(<ApiNewToken />, {organization});

      await userEvent.click(await screen.findByRole('radio', {name: /^Custom/}));
      expect(screen.getByRole('combobox', {name: 'Project'})).toBeInTheDocument();

      await userEvent.click(screen.getByRole('radio', {name: /^Read-only bundle/}));
      expect(screen.queryByRole('combobox', {name: 'Project'})).not.toBeInTheDocument();
    });

    it('submits only the bundle, not custom permissions', async () => {
      mockScopeBundles();
      const createToken = MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
      });

      render(<ApiNewToken />, {organization});

      await userEvent.click(await screen.findByRole('radio', {name: /^Custom/}));
      await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
      await userEvent.click(screen.getByRole('radio', {name: /^Read-only bundle/}));
      await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

      await waitFor(() =>
        expect(createToken).toHaveBeenCalledWith(
          '/api-tokens/',
          expect.objectContaining({
            data: expect.objectContaining({scopes: ['bundle:read_only']}),
          })
        )
      );
    });
  });

  describe('with organizations', () => {
    const organizations = [
      {id: '1', name: 'Open', slug: 'open', ssoRequired: false},
      {id: '2', name: 'Secure', slug: 'secure', ssoRequired: true},
    ];

    beforeEach(() => {
      sessionStorage.clear();
      ConfigStore.set('customerDomain', null);
      ConfigStore.set('features', new Set(['api:token-organizations']));
      MockApiClient.addMockResponse({url: '/organizations/', body: organizations});
    });

    it('creates a token for the selected organizations', async () => {
      const create = MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
        body: ApiTokenFixture(),
      });
      render(<ApiNewToken />);

      expect(await screen.findByRole('checkbox', {name: 'Open'})).toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'Secure'})).not.toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'Secure'})).toBeDisabled();

      await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
      await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          '/api-tokens/',
          expect.objectContaining({
            data: {name: '', scopes: ['project:read'], organizationIds: ['1']},
          })
        )
      );
    });

    it('waits for every page of organizations', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/',
        body: [organizations[0]],
        headers: {
          Link: '<http://localhost/api/0/organizations/?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"',
        },
      });
      MockApiClient.addMockResponse({
        url: '/organizations/',
        body: [{id: '3', name: 'Another', slug: 'another', ssoRequired: false}],
        match: [MockApiClient.matchQuery({cursor: '0:100:0'})],
      });
      render(<ApiNewToken />);

      expect(await screen.findByRole('checkbox', {name: 'Open'})).toBeChecked();
      expect(screen.getAllByRole('checkbox').map(box => box.ariaLabel)).toEqual([
        'Another',
        'Open',
      ]);
    });

    it('keeps the form while completing SSO, and selects the organization', async () => {
      const {unmount} = render(<ApiNewToken />, {
        initialRouterConfig: {
          location: {pathname: '/settings/account/api/auth-tokens/new-token/'},
        },
      });
      await userEvent.type(await screen.findByLabelText('Name'), 'My Token');
      await userEvent.click(await screen.findByRole('checkbox', {name: 'Open'}));

      const authorize = screen.getByRole('button', {name: 'Authorize Secure with SSO'});
      expect(authorize).toHaveAttribute(
        'href',
        'http://localhost/auth/login/secure/?link=1&next=http%3A%2F%2Flocalhost%2Fsettings%2Faccount%2Fapi%2Fauth-tokens%2Fnew-token%2F'
      );
      authorize.addEventListener('click', event => event.preventDefault());
      await userEvent.click(authorize);
      unmount();

      MockApiClient.addMockResponse({
        url: '/organizations/',
        body: organizations.map(org => ({...org, ssoRequired: false})),
      });
      const returned = render(<ApiNewToken />);

      expect(await screen.findByRole('checkbox', {name: 'Secure'})).toBeChecked();
      expect(screen.getByRole('checkbox', {name: 'Open'})).not.toBeChecked();
      expect(screen.getByLabelText('Name')).toHaveValue('My Token');
      returned.unmount();

      // A later visit starts over.
      render(<ApiNewToken />);
      expect(await screen.findByRole('checkbox', {name: 'Open'})).toBeChecked();
      expect(screen.getByLabelText('Name')).toHaveValue('');
    });

    it("completes SSO on the main domain from an organization's own domain", async () => {
      ConfigStore.set('customerDomain', {
        subdomain: 'open',
        organizationUrl: 'https://open.sentry.io',
        sentryUrl: 'https://sentry.io',
      });
      render(<ApiNewToken />);

      expect(
        await screen.findByRole('button', {name: 'Authorize Secure with SSO'})
      ).toHaveAttribute(
        'href',
        expect.stringContaining('https://sentry.io/auth/login/secure/?link=1&next=')
      );
    });

    it('shows no error when the user closes the password prompt', async () => {
      jest.spyOn(toast, 'error');
      MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
        statusCode: 401,
        body: {
          detail: {code: 'sudo-required', message: 'Account verification required.'},
        },
      });
      MockApiClient.addMockResponse({url: '/authenticators/', body: []});
      render(<ApiNewToken />);
      renderGlobalModal();
      await screen.findByRole('checkbox', {name: 'Open'});
      await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
      await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

      await userEvent.click(await screen.findByRole('button', {name: 'Close Modal'}));

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Create Token'})).toBeEnabled()
      );
      expect(toast.error).not.toHaveBeenCalled();
    });

    it('asks a user without a password to sign in again', async () => {
      MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
        statusCode: 403,
        body: {detail: {code: 'recent-sign-in-required', message: 'Sign in again'}},
      });
      const logout = MockApiClient.addMockResponse({
        method: 'DELETE',
        url: '/auth/',
        body: {},
      });
      MockApiClient.addMockResponse({url: '/auth-v2/csrf/', body: {}});
      const authConfig = MockApiClient.addMockResponse({url: '/auth/config/', body: {}});
      render(<ApiNewToken />, {
        initialRouterConfig: {location: {pathname: '/settings/account/api/new/'}},
      });
      await screen.findByRole('checkbox', {name: 'Open'});
      await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
      await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

      await userEvent.click(await screen.findByRole('button', {name: 'Sign In Again'}));

      await waitFor(() =>
        expect(testableWindowLocation.assign).toHaveBeenCalledWith('/auth/login/')
      );
      expect(logout).toHaveBeenCalled();
      expect(authConfig).toHaveBeenCalledWith(
        '/auth/config/',
        expect.objectContaining({query: {next: '/settings/account/api/new/'}})
      );
    });
  });

  it('shows why creation was refused when a limit is reached', async () => {
    const detail = 'Too many personal tokens were created today.';
    MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
      statusCode: 429,
      body: {detail},
    });
    jest.spyOn(toast, 'error');

    render(<ApiNewToken />);
    await selectEvent.select(screen.getByRole('combobox', {name: 'Project'}), 'Read');
    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(detail));
  });
});
