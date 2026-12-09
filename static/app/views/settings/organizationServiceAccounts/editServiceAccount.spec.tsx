import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import EditServiceAccount from './editServiceAccount';
import type {ServiceAccountToken} from './types';

describe('EditServiceAccount', () => {
  const organization = OrganizationFixture({
    features: ['service-accounts'],
    access: [...OrganizationFixture().access, 'service_account:write'],
  });
  const account = {
    id: '10',
    name: 'deploy',
    scopes: ['org:read', 'project:read'],
    projectIds: ['1'],
    allProjects: false,
    ownerKind: 'organization',
    dateCreated: '2026-11-01T00:00:00Z',
  };
  const accountUrl = `/organizations/${organization.slug}/service-accounts/10/`;
  const tokensUrl = `/organizations/${organization.slug}/service-accounts/10/tokens/`;
  const token: ServiceAccountToken = {
    id: '5',
    name: 'GitHub Actions: prod',
    scopes: ['org:read', 'project:read'],
    tokenLastCharacters: 'a1b2',
    dateCreated: '2026-11-02T00:00:00Z',
    dateLastUsed: null,
    dateExpires: null,
  };

  function renderEdit() {
    return render(<EditServiceAccount />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/service-accounts/10/edit/`},
        route: '/settings/:orgId/service-accounts/:serviceAccountId/edit/',
      },
    });
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([ProjectFixture({id: '1', slug: 'frontend'})]);
  });

  it('saves the account and returns to its details', async () => {
    MockApiClient.addMockResponse({url: accountUrl, body: account});
    MockApiClient.addMockResponse({url: tokensUrl, body: [token]});
    const request = MockApiClient.addMockResponse({
      url: accountUrl,
      method: 'PUT',
      body: {...account, name: 'deploy-prod'},
    });

    const {router} = renderEdit();

    const name = await screen.findByRole('textbox', {name: 'Name'});
    await userEvent.clear(name);
    await userEvent.type(name, 'deploy-prod');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(request).toHaveBeenCalledWith(
      accountUrl,
      expect.objectContaining({
        data: {
          name: 'deploy-prod',
          allProjects: false,
          projectIds: [1],
          scopes: ['org:read', 'project:read'],
        },
      })
    );
    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/settings/${organization.slug}/service-accounts/10/`
      )
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('asks before removing a scope that tokens were created with', async () => {
    MockApiClient.addMockResponse({url: accountUrl, body: account});
    MockApiClient.addMockResponse({url: tokensUrl, body: [token]});
    const request = MockApiClient.addMockResponse({
      url: accountUrl,
      method: 'PUT',
      body: {...account, scopes: ['org:read']},
    });

    render(<EditServiceAccount />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/service-accounts/10/edit/`},
        route: '/settings/:orgId/service-accounts/:serviceAccountId/edit/',
      },
    });
    renderGlobalModal({organization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'Project permission'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'No Access'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(
      'project:read removed from 1 token: GitHub Actions: prod'
    );
    expect(request).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        accountUrl,
        expect.objectContaining({data: expect.objectContaining({scopes: ['org:read']})})
      )
    );
  });

  it('does not save when the token change is canceled', async () => {
    MockApiClient.addMockResponse({url: accountUrl, body: account});
    MockApiClient.addMockResponse({url: tokensUrl, body: [token]});
    const request = MockApiClient.addMockResponse({
      url: accountUrl,
      method: 'PUT',
      body: account,
    });

    const {router} = render(<EditServiceAccount />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/service-accounts/10/edit/`},
        route: '/settings/:orgId/service-accounts/:serviceAccountId/edit/',
      },
    });
    renderGlobalModal({organization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'Project permission'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'No Access'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Cancel'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(request).not.toHaveBeenCalled();
    expect(router.location.pathname).toBe(
      `/settings/${organization.slug}/service-accounts/10/edit/`
    );
  });

  it('does not show the form for an account owned by a Seer automation', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/service-accounts/10/`,
      body: {...account, ownerKind: 'seer_workflow_config'},
    });

    renderEdit();

    expect(
      await screen.findByText(
        'This account belongs to a Seer automation. Change it from the automation.'
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Name'})).not.toBeInTheDocument();
  });
});
