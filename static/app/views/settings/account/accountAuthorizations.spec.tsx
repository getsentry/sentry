import {ApiApplicationFixture} from 'sentry-fixture/apiApplication';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import AccountAuthorizations from './accountAuthorizations';

describe('AccountAuthorizations', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders empty', async () => {
    MockApiClient.addMockResponse({url: '/api-authorizations/', method: 'GET', body: []});

    render(<AccountAuthorizations />);
    expect(
      await screen.findByText("You haven't approved any third party applications.")
    ).toBeInTheDocument();
  });

  it('lists organizations that require SSO, and how to authorize them', async () => {
    MockApiClient.addMockResponse({
      url: '/api-authorizations/',
      body: [
        {
          application: ApiApplicationFixture(),
          homepageUrl: 'test.com',
          id: '1',
          scopes: [],
          ssoOrganizations: [
            {id: '1', slug: 'acme', name: 'Acme', status: 'authorized'},
            {id: '2', slug: 'globex', name: 'Globex', status: 'unauthorized'},
          ],
        },
      ],
    });

    render(<AccountAuthorizations />);

    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(screen.getByText('Globex')).toBeInTheDocument();
    expect(screen.getByText('No access')).toBeInTheDocument();
    expect(screen.getByText(/reconnect the app/)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: /Authorize/})).not.toBeInTheDocument();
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
});
