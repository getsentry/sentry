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

import ApiNewToken from './apiNewToken';

describe('ApiNewToken', () => {
  it('renders', () => {
    render(<ApiNewToken />);
  });

  it('renders with disabled "Create Token" button', () => {
    render(<ApiNewToken />);

    expect(screen.getByRole('button', {name: 'Create Token'})).toBeDisabled();
  });

  it('submits with correct hierarchical scopes', async () => {
    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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

    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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
    MockApiClient.clearMockResponses();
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
    {features: [], selection: 'Read', scopes: ['inbox:read']},
    {features: [], selection: 'Read & Write', scopes: ['inbox:read', 'inbox:write']},
    {
      features: ['granular-permission-scopes-ui'] as const,
      selection: 'Write',
      scopes: ['inbox:read', 'inbox:write'],
    },
  ])(
    'submits personal inbox scopes for $selection with $features',
    async ({features, selection, scopes}) => {
      MockApiClient.clearMockResponses();
      const createToken = MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
      });
      render(<ApiNewToken />, {
        organization: OrganizationFixture({features: [...features]}),
      });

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
    }
  );

  it('submits service account scopes', async () => {
    MockApiClient.clearMockResponses();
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

  describe('with granular-permission-scopes-ui', () => {
    const organization = OrganizationFixture({
      features: ['granular-permission-scopes-ui'],
    });

    it('replaces the existing permissions with granular ones', () => {
      render(<ApiNewToken />, {organization});
      expect(screen.getByRole('combobox', {name: 'Dashboards'})).toBeInTheDocument();
      expect(screen.queryByRole('combobox', {name: 'Project'})).not.toBeInTheDocument();
    });

    it('submits the selected levels and the levels before them', async () => {
      MockApiClient.clearMockResponses();
      const assignMock = MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
      });

      render(<ApiNewToken />, {organization});

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Dashboards'}),
        'Write'
      );
      await selectEvent.select(screen.getByRole('combobox', {name: 'Members'}), 'Read');
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Member Invites'}),
        'Invite'
      );

      const expectedScopes = [
        'dashboard:read',
        'dashboard:write',
        'member:invite',
        'member:read',
      ];
      expect(screen.getByText(expectedScopes.join(', '))).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

      await waitFor(() =>
        expect(assignMock).toHaveBeenCalledWith(
          '/api-tokens/',
          expect.objectContaining({
            data: expect.objectContaining({scopes: expectedScopes}),
          })
        )
      );
    });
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
});
