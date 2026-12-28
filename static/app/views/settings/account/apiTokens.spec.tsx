import {ApiTokenFixture} from 'sentry-fixture/apiToken';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  within,
} from 'sentry-test/reactTestingLibrary';

import {isDemoModeActive} from 'sentry/utils/demoMode';

import ApiTokens from './apiTokens';
import {PENDING_AUTHORIZATION_KEY} from './useAuthorizeToken';

jest.mock('sentry/utils/demoMode');

describe('ApiTokens', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
  });

  it('renders empty result', async () => {
    MockApiClient.addMockResponse({url: '/api-tokens/', body: null});

    render(<ApiTokens />);

    expect(
      await screen.findByText("You haven't created any authentication tokens yet.")
    ).toBeInTheDocument();
  });

  it('renders with result', async () => {
    const token1 = ApiTokenFixture({id: '1', name: 'token1'});
    const token2 = ApiTokenFixture({id: '2', name: 'token2'});

    MockApiClient.addMockResponse({url: '/api-tokens/', body: [token1, token2]});

    render(<ApiTokens />);

    expect(await screen.findByText('token1')).toBeInTheDocument();
    expect(screen.getByText('token2')).toBeInTheDocument();
  });

  it('renders empty in demo mode even if there are tokens', async () => {
    jest.mocked(isDemoModeActive).mockReturnValue(true);

    MockApiClient.addMockResponse({url: '/api-tokens/', body: [ApiTokenFixture()]});

    render(<ApiTokens />);

    expect(
      await screen.findByText("You haven't created any authentication tokens yet.")
    ).toBeInTheDocument();

    jest.mocked(isDemoModeActive).mockReset();
  });

  it('lists organizations that require SSO for each token', async () => {
    const acme = {id: '1', slug: 'acme', name: 'Acme'};
    const globex = {id: '2', slug: 'globex', name: 'Globex'};
    MockApiClient.addMockResponse({
      url: '/api-tokens/',
      body: [
        ApiTokenFixture({
          id: '1',
          name: 'token1',
          ssoOrganizations: [
            {...acme, status: 'authorized'},
            {...globex, status: 'unauthorized'},
          ],
        }),
        ApiTokenFixture({
          id: '2',
          name: 'token2',
          ssoOrganizations: [
            {...acme, status: 'legacy'},
            {...globex, status: 'replace'},
          ],
        }),
      ],
    });

    render(<ApiTokens />);

    const token1 = within(await screen.findByRole('row', {name: /token1/}));
    expect(token1.getByText('Authorized')).toBeInTheDocument();
    expect(token1.getByText('No access')).toBeInTheDocument();
    expect(token1.getAllByRole('button', {name: /Authorize/})).toHaveLength(1);
    expect(
      token1.getByRole('button', {name: 'Authorize Globex with SSO'})
    ).toBeInTheDocument();

    const token2 = within(screen.getByRole('row', {name: /token2/}));
    expect(token2.getByText('Has access for now')).toBeInTheDocument();
    expect(token2.getByText('No access. Create a new token.')).toBeInTheDocument();
    expect(token2.getAllByRole('button', {name: /Authorize/})).toHaveLength(1);
    expect(
      token2.getByRole('button', {name: 'Authorize Acme with SSO'})
    ).toBeInTheDocument();
  });

  it('authorizes a token for an organization', async () => {
    const organization = {id: '2', slug: 'globex', name: 'Globex'};
    MockApiClient.addMockResponse({
      url: '/api-tokens/',
      body: [
        ApiTokenFixture({ssoOrganizations: [{...organization, status: 'unauthorized'}]}),
      ],
    });
    const authorizeMock = MockApiClient.addMockResponse({
      url: '/api-tokens/1/sso-authorizations/',
      method: 'POST',
    });

    render(<ApiTokens />);
    const button = await screen.findByRole('button', {name: 'Authorize Globex with SSO'});

    MockApiClient.addMockResponse({
      url: '/api-tokens/',
      body: [
        ApiTokenFixture({ssoOrganizations: [{...organization, status: 'authorized'}]}),
      ],
    });
    await userEvent.click(button);

    expect(await screen.findByText('Authorized')).toBeInTheDocument();
    expect(authorizeMock).toHaveBeenCalledWith(
      '/api-tokens/1/sso-authorizations/',
      expect.objectContaining({data: {organizationId: '2'}, allowAuthError: false})
    );
    expect(sessionStorage.getItem(PENDING_AUTHORIZATION_KEY)).toBeNull();
  });

  it('authorizes the token once after returning from SSO', async () => {
    MockApiClient.addMockResponse({url: '/api-tokens/', body: [ApiTokenFixture()]});
    const authorizeMock = MockApiClient.addMockResponse({
      url: '/api-tokens/1/sso-authorizations/',
      method: 'POST',
      statusCode: 401,
      body: {detail: {code: 'sso-required', extra: {loginUrl: '/auth/login/globex/'}}},
    });
    sessionStorage.setItem(
      PENDING_AUTHORIZATION_KEY,
      JSON.stringify({tokenId: '1', organization: {id: '2', name: 'Globex'}})
    );

    render(<ApiTokens />);

    expect(
      await screen.findByText(
        "Unable to authorize the token for Globex. Make sure you've completed SSO and try again."
      )
    ).toBeInTheDocument();
    expect(authorizeMock).toHaveBeenCalledTimes(1);
    expect(authorizeMock).toHaveBeenCalledWith(
      '/api-tokens/1/sso-authorizations/',
      expect.objectContaining({data: {organizationId: '2'}, allowAuthError: true})
    );
    expect(sessionStorage.getItem(PENDING_AUTHORIZATION_KEY)).toBeNull();
  });

  it('can delete token', async () => {
    MockApiClient.addMockResponse({url: '/api-tokens/', body: [ApiTokenFixture()]});

    const deleteTokenMock = MockApiClient.addMockResponse({
      url: '/api-tokens/',
      method: 'DELETE',
    });

    render(<ApiTokens />);
    renderGlobalModal();
    const removeButton = await screen.findByRole('button', {name: 'Revoke'});
    expect(removeButton).toBeInTheDocument();
    expect(deleteTokenMock).not.toHaveBeenCalled();

    // mock response for refetch after delete
    MockApiClient.addMockResponse({url: '/api-tokens/', body: []});

    await userEvent.click(removeButton);
    // Confirm modal
    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    // Wait for list to update
    expect(
      await screen.findByText("You haven't created any authentication tokens yet.")
    ).toBeInTheDocument();

    // Should have called delete
    expect(deleteTokenMock).toHaveBeenCalledTimes(1);
    expect(deleteTokenMock).toHaveBeenCalledWith(
      '/api-tokens/',
      expect.objectContaining({method: 'DELETE'})
    );
  });
});
