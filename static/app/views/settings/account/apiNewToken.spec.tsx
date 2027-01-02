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

  it('requires a permission to create a token', async () => {
    const createToken = MockApiClient.addMockResponse({
      method: 'POST',
      url: '/api-tokens/',
    });
    render(<ApiNewToken />);

    await userEvent.click(screen.getByRole('button', {name: 'Create Token'}));

    expect(await screen.findByText('Select at least one permission')).toBeInTheDocument();
    expect(screen.getByRole('combobox', {name: 'Project'})).toBeInvalid();
    expect(createToken).not.toHaveBeenCalled();
  });

  it('offers the personal token permissions', () => {
    render(<ApiNewToken />);

    expect(screen.getByRole('combobox', {name: 'Personal Inbox'})).toBeInTheDocument();
    expect(screen.getByRole('combobox', {name: 'Attachments'})).toBeInTheDocument();
    expect(
      screen.queryByRole('combobox', {name: 'Distribution'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('checkbox', {name: 'Continuous Integration (CI)'})
    ).not.toBeInTheDocument();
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
    {selection: 'Read', scopes: ['inbox:read']},
    {selection: 'Read & Write', scopes: ['inbox:read', 'inbox:write']},
  ])('submits personal inbox scopes for $selection', async ({selection, scopes}) => {
    MockApiClient.clearMockResponses();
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
      expect(screen.getByLabelText('experimental')).toBeInTheDocument();
      expect(screen.getByText(/Sentry-managed group of permissions/)).toBeInTheDocument();
      expect(
        screen.getByText(/Your role still limits every permission/)
      ).toBeInTheDocument();
    });

    it('requires a bundle or custom permissions to create a token', async () => {
      mockScopeBundles();
      const createToken = MockApiClient.addMockResponse({
        method: 'POST',
        url: '/api-tokens/',
      });
      render(<ApiNewToken />, {organization});

      await userEvent.click(await screen.findByRole('button', {name: 'Create Token'}));

      expect(
        await screen.findByText('Choose a permission bundle or custom permissions')
      ).toBeInTheDocument();
      expect(createToken).not.toHaveBeenCalled();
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
