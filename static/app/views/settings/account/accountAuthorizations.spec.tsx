import {ApiApplicationFixture} from 'sentry-fixture/apiApplication';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import AccountAuthorizations from './accountAuthorizations';

describe('AccountAuthorizations', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set('features', new Set());
  });

  it('renders empty', async () => {
    MockApiClient.addMockResponse({url: '/api-authorizations/', method: 'GET', body: []});

    render(<AccountAuthorizations />);
    expect(
      await screen.findByText("You haven't approved any third party applications.")
    ).toBeInTheDocument();
  });

  it('revokes authorizations correctly', async () => {
    MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      method: 'GET',
      body: [
        {
          application: ApiApplicationFixture({name: 'Delete Shrimp'}),
          homepageUrl: 'test.com',
          id: 'delete_shrimp',
          scopes: [],
        },
        {
          application: ApiApplicationFixture({name: 'Keep Shrimp'}),
          homepageUrl: 'test2.com',
          id: 'keep_shrimp',
          scopes: [],
        },
      ],
    });
    const deleteMock = MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      method: 'DELETE',
    });

    render(<AccountAuthorizations />);
    expect(await screen.findByText('Delete Shrimp')).toBeInTheDocument();
    expect(await screen.findByText('Keep Shrimp')).toBeInTheDocument();

    // delete the 'Detete Shrimp' authorization
    await userEvent.click(screen.getByTestId('delete_shrimp'));

    expect(deleteMock).toHaveBeenCalledWith(
      '/api-authorizations/',
      expect.objectContaining({method: 'DELETE', data: {authorization: 'delete_shrimp'}})
    );

    await waitFor(() =>
      expect(screen.queryByText('Delete Shrimp')).not.toBeInTheDocument()
    );
    await screen.findByText('Keep Shrimp');
  });

  it('changes the organizations of an application', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [
        {id: '1', name: 'First', slug: 'first', ssoRequired: false},
        {id: '2', name: 'Second', slug: 'second', ssoRequired: false},
      ],
    });
    const authorization = {
      application: ApiApplicationFixture({name: 'Shrimp'}),
      homepageUrl: 'test.com',
      id: '7',
      scopes: [],
      organization: null,
      organizationIds: ['1'],
    };
    MockApiClient.addMockResponse({url: '/api-authorizations/', body: [authorization]});
    const save = MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      method: 'PUT',
      body: {},
    });
    render(<AccountAuthorizations />);

    expect(await screen.findByText('First')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Edit organizations'}));
    expect(screen.getByRole('checkbox', {name: 'Second'})).not.toBeChecked();
    await userEvent.click(screen.getByRole('checkbox', {name: 'Second'}));
    MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      body: [{...authorization, organizationIds: ['1', '2']}],
    });
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    expect(await screen.findByText('First, Second')).toBeInTheDocument();
    expect(save).toHaveBeenCalledWith(
      '/api-authorizations/',
      expect.objectContaining({data: {authorization: '7', organizationIds: ['1', '2']}})
    );
  });

  it('shows an application whose organizations the API leaves out', async () => {
    ConfigStore.set('features', new Set(['api:token-organizations']));
    MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [{id: '1', name: 'First', slug: 'first', ssoRequired: false}],
    });
    MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      body: [
        {
          application: ApiApplicationFixture({name: 'Shrimp'}),
          homepageUrl: 'test.com',
          id: '7',
          scopes: [],
          organization: null,
        },
      ],
    });
    render(<AccountAuthorizations />);

    expect(await screen.findByText('All your organizations')).toBeInTheDocument();
  });
});
