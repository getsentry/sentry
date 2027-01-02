import * as Sentry from '@sentry/react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import * as orgsActionCreators from 'sentry/actionCreators/organizations';
import {openSudo} from 'sentry/actionCreators/sudoModal';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {Organization} from 'sentry/types/organization';
import * as intercom from 'sentry/utils/intercom';
import {useOrganization} from 'sentry/utils/useOrganization';

import {OrganizationContextProvider} from './organizationContext';

jest.mock('sentry/actionCreators/sudoModal');

describe('OrganizationContext', () => {
  let getOrgMock: jest.Mock;
  let getProjectsMock: jest.Mock;
  let getTeamsMock: jest.Mock;

  const organization = OrganizationFixture();
  const project = ProjectFixture();
  const team = TeamFixture();

  const initialRouterConfig = {
    route: '/organizations/:orgId/',
    location: {pathname: `/organizations/${organization.slug}/`},
  };

  function setupOrgMocks(org: Organization) {
    const orgMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/`,
      body: org,
    });
    const projectMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/projects/`,
      body: [project],
    });
    const teamMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/teams/`,
      body: [team],
      // Without the header, parsing the response fails and teams are never loaded
      headers: {Link: ''},
    });

    return {orgMock, projectMock, teamMock};
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();

    const {orgMock, projectMock, teamMock} = setupOrgMocks(organization);
    getOrgMock = orgMock;
    getProjectsMock = projectMock;
    getTeamsMock = teamMock;

    TeamStore.reset();
    ProjectsStore.reset();
    ConfigStore.init();
    OrganizationStore.reset();
  });

  /**
   * Used to test that the organization context is propegated
   */
  function OrganizationName() {
    const org = useOrganization({allowNull: true});

    return <div>{org?.slug ?? 'no-org'}</div>;
  }

  it('fetches org, projects, teams, and provides organization context', async () => {
    render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );

    expect(await screen.findByText(organization.slug)).toBeInTheDocument();
    expect(getOrgMock).toHaveBeenCalled();
    expect(getProjectsMock).toHaveBeenCalled();
    expect(getTeamsMock).toHaveBeenCalled();
  });

  it('fetches new org when router params change', async () => {
    // First render with org-slug
    const {router: testRouter} = render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );

    expect(await screen.findByText(organization.slug)).toBeInTheDocument();
    expect(JSON.stringify(OrganizationStore.getState().organization)).toEqual(
      JSON.stringify(organization)
    );

    const anotherOrg = OrganizationFixture({slug: 'another-org'});

    const {orgMock, projectMock, teamMock} = setupOrgMocks(anotherOrg);

    const switchOrganization = jest.spyOn(orgsActionCreators, 'switchOrganization');
    const shutdownIntercom = jest.spyOn(intercom, 'shutdownIntercom');

    // re-render with another-org
    testRouter.navigate(`/organizations/${anotherOrg.slug}/`);

    expect(await screen.findByText(anotherOrg.slug)).toBeInTheDocument();
    expect(orgMock).toHaveBeenCalled();
    expect(projectMock).toHaveBeenCalled();
    expect(teamMock).toHaveBeenCalled();
    expect(switchOrganization).toHaveBeenCalled();
    expect(shutdownIntercom).toHaveBeenCalled();
    expect(JSON.stringify(OrganizationStore.getState().organization)).toEqual(
      JSON.stringify(anotherOrg)
    );
  });

  it('loads an org again when switching back to it while it is cached', async () => {
    const anotherOrg = OrganizationFixture({id: '99', slug: 'another-org'});
    setupOrgMocks(anotherOrg);

    const {router: testRouter} = render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );
    expect(await screen.findByText(organization.slug)).toBeInTheDocument();

    // Everything must be cached before leaving the org
    await waitFor(() => expect(TeamStore.getState().loading).toBe(false));
    await waitFor(() => expect(ProjectsStore.getState().loading).toBe(false));

    act(() => testRouter.navigate(`/organizations/${anotherOrg.slug}/`));
    expect(await screen.findByText(anotherOrg.slug)).toBeInTheDocument();

    act(() => testRouter.navigate(`/organizations/${organization.slug}/`));
    expect(await screen.findByText(organization.slug)).toBeInTheDocument();

    expect(OrganizationStore.getState().organization?.slug).toBe(organization.slug);
    expect(ProjectsStore.getState().loading).toBe(false);
    expect(TeamStore.getState().loading).toBe(false);
  });

  it('drops filters of the previous org when switching back to a cached org', async () => {
    act(() => PageFiltersStore.onReset());
    const anotherOrg = OrganizationFixture({id: '99', slug: 'another-org'});
    setupOrgMocks(anotherOrg);
    MockApiClient.addMockResponse({
      url: `/organizations/${anotherOrg.slug}/projects/`,
      body: [
        ProjectFixture({id: '24', slug: 'foreign-one', environments: ['staging']}),
        ProjectFixture({id: '25', slug: 'foreign-two'}),
      ],
    });

    function FilteredPage() {
      const org = useOrganization({allowNull: true});
      return org ? (
        <PageFiltersContainer>
          <div>{`ready ${org.slug}`}</div>
        </PageFiltersContainer>
      ) : null;
    }

    const {router: testRouter} = render(
      <OrganizationContextProvider>
        <FilteredPage />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );
    expect(await screen.findByText(`ready ${organization.slug}`)).toBeInTheDocument();

    const filters = '?environment=staging&project=24&statsPeriod=24h';
    act(() => testRouter.navigate(`/organizations/${anotherOrg.slug}/${filters}`));
    expect(await screen.findByText(`ready ${anotherOrg.slug}`)).toBeInTheDocument();
    expect(testRouter.location.query.project).toBe('24');

    act(() => testRouter.navigate(`/organizations/${organization.slug}/${filters}`));
    expect(await screen.findByText(`ready ${organization.slug}`)).toBeInTheDocument();
    await waitFor(() => expect(testRouter.location.query.project).not.toBe('24'));
    expect(testRouter.location.query.environment).toBeUndefined();
  });

  it('opens sudo modal for superusers for nonmember org with active staff', async () => {
    ConfigStore.set('user', UserFixture({isSuperuser: true, isStaff: true}));
    organization.access = [];

    getOrgMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });

    render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );

    await waitFor(() => !OrganizationStore.getState().loading);

    await waitFor(() => expect(openSudo).toHaveBeenCalled());
  });

  it('opens sudo modal for superusers on 403s', async () => {
    const errorSpy = jest.spyOn(Sentry.logger, 'error').mockImplementation();
    ConfigStore.set('user', UserFixture({isSuperuser: true}));

    getOrgMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/',
      statusCode: 403,
    });

    render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {initialRouterConfig}
    );

    await waitFor(() => !OrganizationStore.getState().loading);

    await waitFor(() => expect(openSudo).toHaveBeenCalled());
    expect(errorSpy).toHaveBeenCalledWith('Failed to load organization', {
      'error.type': 'RequestError',
      'http.response_status_code': 403,
    });
    errorSpy.mockRestore();
  });

  /**
   * This test will rarely happen since most configurations are now using customer domains
   */
  it('uses last organization slug from ConfigStore', async () => {
    const configStoreOrg = OrganizationFixture({slug: 'config-store-org'});

    ConfigStore.set('lastOrganization', configStoreOrg.slug);

    const {orgMock, projectMock, teamMock} = setupOrgMocks(configStoreOrg);

    // orgId is not present in the router.
    render(
      <OrganizationContextProvider>
        <OrganizationName />
      </OrganizationContextProvider>,
      {
        initialRouterConfig: {
          route: '/organizations/',
          location: {pathname: '/organizations/'},
        },
      }
    );

    expect(await screen.findByText(configStoreOrg.slug)).toBeInTheDocument();
    expect(orgMock).toHaveBeenCalled();
    expect(projectMock).toHaveBeenCalled();
    expect(teamMock).toHaveBeenCalled();
  });
});
