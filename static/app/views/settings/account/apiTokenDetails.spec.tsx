import {ApiTokenFixture} from 'sentry-fixture/apiToken';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';

import ApiTokenDetails from './apiTokenDetails';

const ROUTER_CONFIG = {
  initialRouterConfig: {
    route: '/api/auth-tokens/:tokenId/',
    location: {pathname: '/api/auth-tokens/1/'},
  },
};

describe('ApiTokenDetails', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set('features', new Set());
  });

  it('renders token name, preview, and scopes', async () => {
    MockApiClient.addMockResponse({
      method: 'GET',
      url: '/api-tokens/1/',
      body: ApiTokenFixture({
        id: '1',
        name: 'My Token',
        scopes: ['project:read', 'project:write'],
        tokenLastCharacters: 'n123',
      }),
    });

    render(<ApiTokenDetails />, ROUTER_CONFIG);

    const nameInput = await screen.findByRole('textbox', {name: /name/i});
    expect(nameInput).toHaveValue('My Token');
    expect(screen.getByText('************n123')).toBeInTheDocument();
    expect(screen.getByText('project:read, project:write')).toBeInTheDocument();
  });

  it('shows error state when token fails to load', async () => {
    MockApiClient.addMockResponse({
      method: 'GET',
      url: '/api-tokens/1/',
      statusCode: 500,
    });

    render(<ApiTokenDetails />, ROUTER_CONFIG);

    expect(await screen.findByText('Failed to load personal token.')).toBeInTheDocument();
  });

  it('renames token to new name', async () => {
    jest.spyOn(toast, 'success');

    const mock1 = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1'}),
    });

    render(<ApiTokenDetails />, ROUTER_CONFIG);

    await waitFor(() => expect(mock1).toHaveBeenCalledTimes(1));

    const assignMock = MockApiClient.addMockResponse({
      method: 'PUT',
      url: '/api-tokens/1/',
    });

    await userEvent.type(await screen.findByRole('textbox', {name: /name/i}), ' new');

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/1/',
        expect.objectContaining({
          method: 'PUT',
          data: expect.objectContaining({name: 'token1 new'}),
        })
      )
    );

    expect(toast.success).toHaveBeenCalled();
  });

  it('removes token name', async () => {
    jest.spyOn(toast, 'success');

    const mock1 = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1'}),
    });

    render(<ApiTokenDetails />, ROUTER_CONFIG);

    await waitFor(() => expect(mock1).toHaveBeenCalledTimes(1));

    const assignMock = MockApiClient.addMockResponse({
      method: 'PUT',
      url: '/api-tokens/1/',
    });

    await userEvent.clear(await screen.findByRole('textbox', {name: /name/i}));

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/1/',
        expect.objectContaining({
          method: 'PUT',
          data: expect.objectContaining({name: ''}),
        })
      )
    );

    expect(toast.success).toHaveBeenCalled();
  });

  it('does not accept long name', async () => {
    jest.spyOn(toast, 'error');

    const mock1 = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1'}),
    });

    render(<ApiTokenDetails />, ROUTER_CONFIG);

    await waitFor(() => expect(mock1).toHaveBeenCalledTimes(1));

    const assignMock = MockApiClient.addMockResponse({
      method: 'PUT',
      url: '/api-tokens/1/',
      statusCode: 400,
    });

    await userEvent.type(
      await screen.findByRole('textbox', {name: /name/i}),
      'Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. Duis aute irure dolor in'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(assignMock).toHaveBeenCalledWith(
        '/api-tokens/1/',
        expect.objectContaining({
          method: 'PUT',
          data: expect.objectContaining({
            name: 'token1Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. Duis aute irure dolor in',
          }),
        })
      )
    );

    expect(toast.error).toHaveBeenCalled();
  });

  it('changes only the organizations', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [
        {id: '1', name: 'First', slug: 'first', ssoRequired: false},
        // Chosen before, so it can stay without SSO.
        {id: '2', name: 'Second', slug: 'second', ssoRequired: true},
      ],
    });
    MockApiClient.addMockResponse({
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1', organizationIds: ['1', '2']}),
    });
    const save = MockApiClient.addMockResponse({
      url: '/api-tokens/1/',
      method: 'PUT',
      body: {},
    });
    render(<ApiTokenDetails />, ROUTER_CONFIG);

    expect(await screen.findByText('First, Second')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Edit organizations'}));
    expect(screen.getByRole('checkbox', {name: 'Second'})).toBeChecked();
    expect(screen.queryByRole('button', {name: /with SSO/})).not.toBeInTheDocument();
    // The page's own save button would leave without saving the organizations.
    expect(screen.queryByRole('button', {name: 'Save Changes'})).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole('textbox'), '{Enter}');
    expect(save).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('checkbox', {name: 'First'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        '/api-tokens/1/',
        expect.objectContaining({data: {organizationIds: ['2']}})
      )
    );
    expect(await screen.findByRole('button', {name: 'Save Changes'})).toBeInTheDocument();
  });

  it('keeps an unsaved name while the user completes SSO', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [
        {id: '1', name: 'First', slug: 'first', ssoRequired: false},
        {id: '2', name: 'Second', slug: 'second', ssoRequired: true},
      ],
    });
    MockApiClient.addMockResponse({
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1', organizationIds: ['1']}),
    });
    const {unmount} = render(<ApiTokenDetails />, ROUTER_CONFIG);

    await userEvent.type(await screen.findByRole('textbox', {name: /name/i}), '-new');
    await userEvent.click(
      await screen.findByRole('button', {name: 'Edit organizations'})
    );
    const sso = screen.getByRole('button', {name: 'Authorize Second with SSO'});
    sso.addEventListener('click', event => event.preventDefault());
    await userEvent.click(sso);
    unmount();

    render(<ApiTokenDetails />, ROUTER_CONFIG);
    expect(await screen.findByRole('textbox', {name: /name/i})).toHaveValue('token1-new');
  });

  it('can retry when the organizations fail to load', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({url: '/organizations/', statusCode: 500, body: {}});
    MockApiClient.addMockResponse({
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1', organizationIds: ['1']}),
    });
    render(<ApiTokenDetails />, ROUTER_CONFIG);

    const retry = await screen.findByRole('button', {name: 'Retry'});
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [{id: '1', name: 'First', slug: 'first', ssoRequired: false}],
    });
    await userEvent.click(retry);
    expect(await screen.findByText('First')).toBeInTheDocument();
  });

  it('can leave when the organizations fail to load after SSO', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [{id: '1', name: 'First', slug: 'first', ssoRequired: true}],
    });
    MockApiClient.addMockResponse({
      url: '/api-tokens/1/',
      body: ApiTokenFixture({id: '1', name: 'token1', organizationIds: []}),
    });
    const {unmount} = render(<ApiTokenDetails />, ROUTER_CONFIG);
    await userEvent.click(
      await screen.findByRole('button', {name: 'Edit organizations'})
    );
    const sso = screen.getByRole('button', {name: 'Authorize First with SSO'});
    sso.addEventListener('click', event => event.preventDefault());
    await userEvent.click(sso);
    unmount();

    MockApiClient.addMockResponse({url: '/organizations/', statusCode: 500, body: {}});
    render(<ApiTokenDetails />, ROUTER_CONFIG);

    expect(await screen.findByRole('button', {name: 'Retry'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeInTheDocument();
  });
});
