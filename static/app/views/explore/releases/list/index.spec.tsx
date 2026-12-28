import type {OnUrlUpdateFunction} from 'nuqs/adapters/testing';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ReleaseFixture} from 'sentry-fixture/release';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {WildcardOperators} from 'sentry/components/searchSyntax/parser';
import {ReleasesSortOption} from 'sentry/constants/releases';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PreprodBuildsDisplay} from 'sentry/utils/preprod/preprodBuildsDisplay';
import ReleasesList from 'sentry/views/explore/releases/list/';

import {ReleasesDisplayOption} from './releasesDisplayOptions';
import {ReleasesStatusOption} from './releasesStatusOptions';

describe('ReleasesList', () => {
  const organization = OrganizationFixture({features: []});
  const projects = [ProjectFixture({features: ['releases']})];
  const semverVersionInfo = {
    buildHash: null,
    description: '1.2.3',
    package: 'package',
    version: {raw: '1.2.3', major: 1, minor: 2, patch: 3, buildCode: null, components: 3},
  };

  let endpointMock: jest.Mock;
  let sessionApiMock: jest.Mock;
  let sdkVersionsMock: jest.Mock;

  beforeEach(() => {
    act(() => ProjectsStore.loadInitialData(projects));
    act(() =>
      PageFiltersStore.onInitializeUrlState({
        projects: [],
        environments: [],
        datetime: {period: null, utc: null, start: null, end: null},
      })
    );
    endpointMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [
        ReleaseFixture({
          version: '1.0.0',
          versionInfo: {
            ...semverVersionInfo,
            version: {...semverVersionInfo.version, raw: '1.0.0'},
          },
        }),
        ReleaseFixture({
          version: '1.0.1',
          versionInfo: {
            ...semverVersionInfo,
            version: {...semverVersionInfo.version, raw: '1.0.1'},
          },
        }),
        {
          ...ReleaseFixture({version: 'af4f231ec9a8'}),
          projects: [
            {
              id: 4383604,
              name: 'Sentry-IOS-Shop',
              slug: 'sentry-ios-shop',
              hasHealthData: false,
            },
          ],
        },
      ],
    });

    sessionApiMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: null,
    });

    MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});

    MockApiClient.addMockResponse({
      url: `/projects/org-slug/${projects[0]!.slug}/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builds/`,
      body: [],
    });
    sdkVersionsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders list', async () => {
    PageFiltersStore.updateProjects([-1], null);
    render(<ReleasesList />, {organization});
    const items = await screen.findAllByTestId('release-panel');

    expect(items).toHaveLength(3);

    expect(within(items.at(0)!).getByText('1.0.0')).toBeInTheDocument();
    expect(within(items.at(0)!).getByText('Adoption')).toBeInTheDocument();
    expect(within(items.at(1)!).getByText('1.0.1')).toBeInTheDocument();

    expect(await within(items.at(1)!).findByText('0%')).toBeInTheDocument();
    expect(within(items.at(2)!).getByText('af4f231ec9a8')).toBeInTheDocument();
    expect(within(items.at(2)!).getByText('Project Slug')).toBeInTheDocument();
  });

  it('renders the SDK version of each release from only its own projects when events report one', async () => {
    sdkVersionsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {
        data: [
          {
            'project.id': 4383603,
            release: '1.0.1',
            'sdk.name': 'sentry.javascript.react',
            'sdk.version': '9.12.0',
            'count()': 10,
          },
          {
            'project.id': 4383604,
            release: '1.0.1',
            'sdk.name': 'sentry.cocoa',
            'sdk.version': '8.40.0',
            'count()': 20,
          },
        ],
      },
    });

    render(<ReleasesList />, {organization});
    const items = await screen.findAllByTestId('release-panel');

    expect(
      await within(items.at(1)!).findByText('SDK 9.12.0 · sentry.javascript.react')
    ).toBeInTheDocument();
    expect(within(items.at(0)!).queryByText(/^SDK /)).not.toBeInTheDocument();
    expect(within(items.at(1)!).queryByText('+1')).not.toBeInTheDocument();
    expect(sdkVersionsMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events/`,
      expect.objectContaining({
        query: expect.objectContaining({
          query:
            'has:sdk.version ( release:1.0.0 OR release:1.0.1 OR release:af4f231ec9a8 )',
          statsPeriod: '90d',
        }),
      })
    );
  });

  it('displays quickstart when appropriate', async () => {
    const projectWithoutReleases = ProjectFixture({
      id: '4',
      slug: 'test-slug-2',
      name: 'test-name-2',
      features: [],
    });
    ProjectsStore.loadInitialData([projectWithoutReleases]);
    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sentry-apps/',
      body: [],
    });
    PageFiltersStore.updateProjects([Number(projectWithoutReleases.id)], null);
    render(<ReleasesList />, {organization});
    expect(await screen.findByText('Set up Releases')).toBeInTheDocument();
    expect(screen.queryByTestId('release-panel')).not.toBeInTheDocument();
  });

  it('displays query empty state', async () => {
    ProjectsStore.loadInitialData([ProjectFixture({features: ['releases']})]);
    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {query: 'abc'},
        },
      },
    });
    expect(
      await screen.findByText("There are no releases that match: 'abc'.")
    ).toBeInTheDocument();
  });

  it('displays date range empty state', async () => {
    ProjectsStore.loadInitialData([ProjectFixture({features: ['releases']})]);
    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.SESSIONS, statsPeriod: '7d'},
        },
      },
    });
    expect(
      await screen.findByText('There are no releases with data in the last 7 days.')
    ).toBeInTheDocument();
  });

  it('displays the sorted empty state', async () => {
    ProjectsStore.loadInitialData([ProjectFixture({features: ['releases']})]);
    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
    const {unmount: unmountUser24Hours} = render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.USERS_24_HOURS, statsPeriod: '7d'},
        },
      },
    });
    expect(
      await screen.findByText(
        'There are no releases with active user data (users in the last 24 hours).'
      )
    ).toBeInTheDocument();
    unmountUser24Hours();

    const {unmount: unmountSession24Hours} = render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.SESSIONS_24_HOURS, statsPeriod: '7d'},
        },
      },
    });
    expect(
      await screen.findByText(
        'There are no releases with active session data (sessions in the last 24 hours).'
      )
    ).toBeInTheDocument();
    unmountSession24Hours();

    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.BUILD},
        },
      },
    });
    expect(
      await screen.findByText('There are no releases with semantic versioning.')
    ).toBeInTheDocument();
  });

  it('displays request errors', async () => {
    const errorMessage = 'dumpster fire';
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/',
      body: {detail: errorMessage},
      statusCode: 400,
    });

    PageFiltersStore.updateProjects([3], null);
    render(<ReleasesList />, {organization});

    expect(await screen.findByText(errorMessage)).toBeInTheDocument();

    // we want release header to be visible despite the error message
    expect(
      await screen.findByRole('combobox', {name: 'Add a search term'})
    ).toBeInTheDocument();
  });

  it('searches for a release', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
      body: [],
    });

    const onNuqsUrlUpdate = jest.fn<
      ReturnType<OnUrlUpdateFunction>,
      Parameters<OnUrlUpdateFunction>
    >();
    const {router} = render(<ReleasesList />, {
      organization,
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {query: 'derp', cursor: '0:20:0'},
        },
      },
    });
    const input = await screen.findByDisplayValue('derp');
    expect(input).toBeInTheDocument();

    expect(endpointMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/releases/`,
      expect.objectContaining({query: expect.objectContaining({query: 'derp'})})
    );

    await userEvent.clear(input);
    await userEvent.type(input, 'a{enter}');

    await waitFor(() => expect(router.location.query.query).toBe('a'));
    expect(router.location.query.cursor).toBeUndefined();
    expect(screen.getByDisplayValue('a')).toBeInTheDocument();
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'push'})})
    );
  });

  it('pushes the next cursor and requests the next page when Next is clicked', async () => {
    endpointMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [ReleaseFixture({version: '1.0.0'})],
      headers: {
        Link: '<http://127.0.0.1:8000/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1", <http://127.0.0.1:8000/?cursor=0:20:0>; rel="next"; results="true"; cursor="0:20:0"',
      },
    });
    const onNuqsUrlUpdate = jest.fn<
      ReturnType<OnUrlUpdateFunction>,
      Parameters<OnUrlUpdateFunction>
    >();
    const {router} = render(<ReleasesList />, {
      organization,
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {query: 'derp'},
        },
      },
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));

    await waitFor(() => expect(router.location.query.cursor).toBe('0:20:0'));
    expect(router.location.query.query).toBe('derp');
    const [{searchParams, options}] = onNuqsUrlUpdate.mock.calls[0]!;
    expect(searchParams.get('cursor')).toBe('0:20:0');
    expect(options.history).toBe('push');
    expect(endpointMock).toHaveBeenLastCalledWith(
      `/organizations/${organization.slug}/releases/`,
      expect.objectContaining({
        query: expect.objectContaining({cursor: '0:20:0', query: 'derp'}),
      })
    );
  });

  it('replaces an unsupported stats period with the closest supported one when the page loads', async () => {
    const onNuqsUrlUpdate = jest.fn<
      ReturnType<OnUrlUpdateFunction>,
      Parameters<OnUrlUpdateFunction>
    >();
    const {router} = render(<ReleasesList />, {
      organization,
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {statsPeriod: '3d', sort: ReleasesSortOption.SESSIONS},
        },
      },
    });

    await waitFor(() => expect(router.location.query.statsPeriod).toBe('48h'));
    expect(router.location.query.sort).toBe(ReleasesSortOption.SESSIONS);
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'replace'})})
    );
  });

  it('sorts releases', async () => {
    const {router} = render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.SESSIONS},
        },
      },
    });
    await waitFor(() => {
      expect(endpointMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/releases/`,
        expect.objectContaining({
          query: expect.objectContaining({sort: ReleasesSortOption.SESSIONS}),
        })
      );
    });

    await userEvent.click(await screen.findByText('Sort By'));

    const dateCreatedOption = screen.getByText('Date Created');
    expect(dateCreatedOption).toBeInTheDocument();

    await userEvent.click(dateCreatedOption);

    expect(router.location.query.sort).toBe(ReleasesSortOption.DATE);
  });

  it('disables adoption sort when more than one environment is selected', async () => {
    PageFiltersStore.updateEnvironments(['a', 'b']);
    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {sort: ReleasesSortOption.ADOPTION},
        },
      },
    });
    const sortDropdown = await screen.findByText('Sort By');

    expect(sortDropdown.parentElement).toHaveTextContent('Sort ByDate Created');
  });

  it('display the right Crash Free column', async () => {
    const {router} = render(<ReleasesList />, {organization});

    // Find and click on the display menu's trigger button
    const statusTriggerButton = screen.getByRole('button', {name: 'Display Sessions'});
    expect(statusTriggerButton).toBeInTheDocument();
    await userEvent.click(statusTriggerButton);

    // Expect to have 2 options in the status dropdown
    const crashFreeSessionsOption = screen.getAllByText('Sessions')[1];
    const crashFreeUsersOption = screen.getByText('Users');
    expect(crashFreeSessionsOption).toBeInTheDocument();
    expect(crashFreeUsersOption).toBeInTheDocument();

    await userEvent.click(crashFreeUsersOption);

    expect(router.location.query.display).toBe(ReleasesDisplayOption.USERS);
  });

  it('displays archived releases', async () => {
    const {router} = render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {status: ReleasesStatusOption.ARCHIVED},
        },
      },
    });
    expect(
      await screen.findByText('These releases have been archived.')
    ).toBeInTheDocument();

    // Find and click on the status menu's trigger button
    const archivedTrigger = screen.getByRole('button', {name: 'Status Archived'});
    expect(archivedTrigger).toBeInTheDocument();
    await userEvent.click(archivedTrigger);

    // Expect to have 2 options in the status dropdown
    const statusActiveOption = screen.getByRole('option', {name: 'Active'});
    let statusArchivedOption = screen.getByRole('option', {name: 'Archived'});
    expect(statusActiveOption).toBeInTheDocument();
    expect(statusArchivedOption).toBeInTheDocument();

    await userEvent.click(statusActiveOption);
    expect(router.location.query.status).toBe(ReleasesStatusOption.ACTIVE);

    await userEvent.click(await screen.findByRole('button', {name: 'Status Active'}));
    statusArchivedOption = screen.getByRole('option', {name: 'Archived'});
    await userEvent.click(statusArchivedOption);
    expect(router.location.query.status).toBe(ReleasesStatusOption.ARCHIVED);
  });

  it('calls api with only explicitly permitted query params', async () => {
    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {somethingBad: 'XXX'},
        },
      },
    });
    await waitFor(() => {
      expect(endpointMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/releases/`,
        expect.objectContaining({
          query: expect.not.objectContaining({somethingBad: 'XXX'}),
        })
      );
    });
  });

  it('calls session api for health data', async () => {
    render(<ReleasesList />, {organization});

    await waitFor(() => expect(sessionApiMock).toHaveBeenCalledTimes(6));

    expect(sessionApiMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/sessions/`,
      expect.objectContaining({
        query: expect.objectContaining({
          field: ['sum(session)'],
          groupBy: ['project', 'release', 'session.status'],
          interval: '1d',
          query: 'release:1.0.0 OR release:1.0.1 OR release:af4f231ec9a8',
          statsPeriod: '14d',
        }),
      })
    );

    expect(sessionApiMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/sessions/`,
      expect.objectContaining({
        query: expect.objectContaining({
          field: ['sum(session)'],
          groupBy: ['project'],
          interval: '1h',
          query: undefined,
          statsPeriod: '24h',
        }),
      })
    );

    expect(sessionApiMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/sessions/`,
      expect.objectContaining({
        query: expect.objectContaining({
          field: ['sum(session)'],
          groupBy: ['project', 'release'],
          interval: '1h',
          query: 'release:1.0.0 OR release:1.0.1 OR release:af4f231ec9a8',
          statsPeriod: '24h',
        }),
      })
    );
  });

  it('shows health rows only for selected projects in global header', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [
        {
          ...ReleaseFixture({version: '2.0.0'}),
          projects: [
            {id: 1, name: 'Test', slug: 'test'},
            {id: 2, name: 'Test2', slug: 'test2'},
            {id: 3, name: 'Test3', slug: 'test3'},
          ],
        },
      ],
    });
    PageFiltersStore.updateProjects([2], null);
    render(<ReleasesList />, {organization});
    const hiddenProjectsMessage = await screen.findByText(/hidden projects/);
    expect(hiddenProjectsMessage).toHaveTextContent('2 hidden projects');

    expect(screen.getAllByRole('button', {name: 'View'})).toHaveLength(1);

    expect(screen.getByTestId('badge-display-name')).toHaveTextContent('test2');
  });

  it('does not hide health rows when "All Projects" are selected in global header', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [ReleaseFixture({version: '2.0.0'})],
    });
    PageFiltersStore.updateProjects([-1], null);
    render(<ReleasesList />, {organization});

    expect(await screen.findByRole('button', {name: 'View'})).toBeInTheDocument();
    expect(screen.queryByText(/hidden projects/)).not.toBeInTheDocument();
  });

  it('shows the Sessions v2 rates and their change from the previous release with sessions-v2', async () => {
    const sessionsV2Organization = OrganizationFixture({features: ['sessions-v2']});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [
        {
          ...ReleaseFixture({version: '2.0.0'}),
          projects: [{id: 1, name: 'Test', slug: 'test', newGroups: 0}],
        },
      ],
    });
    const healthV2 = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sessions-v2/releases/`,
      body: [
        {
          release: '2.0.0',
          projectId: 1,
          sessions: 100,
          users: 40,
          healthyRate: 0.8,
          crashFreeRate: 0.99,
          healthyUserRate: 0.75,
          crashFreeUserRate: 0.98,
          markers: [{id: '1', name: 'Checkout failed', kind: 'session', rate: 0.08}],
          classifiers: [],
          previous: {
            release: '1.9.0',
            projectId: 1,
            sessions: 300,
            users: 90,
            healthyRate: 0.97,
            crashFreeRate: 0.995,
            healthyUserRate: 0.95,
            crashFreeUserRate: 0.99,
            markers: [{id: '1', name: 'Checkout failed', kind: 'session', rate: 0.01}],
            classifiers: [],
          },
        },
      ],
    });
    PageFiltersStore.updateProjects([-1], null);
    render(<ReleasesList />, {organization: sessionsV2Organization});

    const healthy = await screen.findByTestId('healthy-rate-v2');
    expect(within(healthy).getByText('80%')).toBeInTheDocument();
    expect(within(healthy).getByText('−17.0 pts')).toBeInTheDocument();
    const markers = screen.getByTestId('markers-v2');
    expect(within(markers).getByText('Checkout failed')).toBeInTheDocument();
    expect(within(markers).getByText('+7.0 pts')).toBeInTheDocument();
    expect(screen.getByText('Healthy Sessions')).toBeInTheDocument();
    expect(healthV2).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/sessions-v2/releases/`,
      expect.objectContaining({query: expect.objectContaining({release: ['2.0.0']})})
    );
  });

  it('does not ask for Sessions v2 rates without sessions-v2', async () => {
    const healthV2 = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sessions-v2/releases/`,
      body: [],
    });
    PageFiltersStore.updateProjects([-1], null);
    render(<ReleasesList />, {organization});

    await screen.findAllByTestId('release-panel');
    expect(screen.queryByText('Healthy Sessions')).not.toBeInTheDocument();
    expect(healthV2).not.toHaveBeenCalled();
  });

  it('shows health rows past the first five projects when expanded', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [
        {
          ...ReleaseFixture({version: '2.0.0'}),
          projects: Array.from({length: 7}, (_, index) => ({
            id: index + 1,
            name: `Test${index + 1}`,
            slug: `test${index + 1}`,
          })),
        },
      ],
    });
    PageFiltersStore.updateProjects([-1], null);
    render(<ReleasesList />, {organization});

    expect(await screen.findAllByRole('button', {name: 'View'})).toHaveLength(5);

    await userEvent.click(screen.getByRole('button', {name: 'Show 2 More'}));

    expect(screen.getAllByRole('button', {name: 'View'})).toHaveLength(7);

    await userEvent.click(screen.getByRole('button', {name: 'Collapse'}));

    expect(screen.getAllByRole('button', {name: 'View'})).toHaveLength(5);
    expect(screen.getByRole('button', {name: 'Show 2 More'})).toBeInTheDocument();
  });

  it('renders mobile builds when the mobile-builds tab is selected', async () => {
    const mobileProject = ProjectFixture({
      id: '12',
      slug: 'mobile-project',
      platform: 'android',
      features: ['releases'],
    });

    ProjectsStore.loadInitialData([mobileProject]);
    PageFiltersStore.updateProjects([Number(mobileProject.id)], null);

    const buildsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builds/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });

    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {tab: 'mobile-builds', statsPeriod: '7d'},
        },
      },
    });

    expect(await screen.findByText(/Upload Mobile Builds to Sentry/)).toBeInTheDocument();

    expect(buildsMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/builds/`,
      expect.objectContaining({
        query: expect.objectContaining({per_page: 25, statsPeriod: '7d'}),
      })
    );
  });

  function renderMobileBuildsTab(queryOverrides: Record<string, string> = {}) {
    const mobileProject = ProjectFixture({
      id: '15',
      slug: 'mobile-project-4',
      platform: 'android',
      features: ['releases'],
    });
    ProjectsStore.loadInitialData([mobileProject]);
    PageFiltersStore.updateProjects([Number(mobileProject.id)], null);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builds/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'POST',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/install_groups/values/`,
      body: [],
    });

    return render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {tab: 'mobile-builds', ...queryOverrides},
        },
      },
    });
  }

  it('does not fetch releases while viewing mobile builds', async () => {
    renderMobileBuildsTab({query: 'sha:abcdef1'});

    expect(await screen.findByTestId('query-builder-input')).toBeInTheDocument();
    expect(endpointMock).not.toHaveBeenCalled();
  });

  it('toggles display mode in the mobile-builds tab and injects installable:true', async () => {
    const {router} = renderMobileBuildsTab();

    const displayTrigger = await screen.findByRole('button', {name: 'Display Size'});
    await userEvent.click(displayTrigger);

    const distributionOption = screen.getByRole('option', {name: 'Distribution'});
    await userEvent.click(distributionOption);

    expect(router.location.query.display).toBe(PreprodBuildsDisplay.DISTRIBUTION);
    expect(router.location.query.cursor).toBeUndefined();
    expect(router.location.query.query).toBe('installable:true');
  });

  it('strips installable:true when switching from Distribution to Size', async () => {
    const {router} = renderMobileBuildsTab({
      display: 'distribution',
      query: 'installable:true',
    });

    const displayTrigger = await screen.findByRole('button', {
      name: 'Display Distribution',
    });
    await userEvent.click(displayTrigger);

    const sizeOption = screen.getByRole('option', {name: 'Size'});
    await userEvent.click(sizeOption);

    expect(router.location.query.display).toBe(PreprodBuildsDisplay.SIZE);
    expect(router.location.query.query).toBeFalsy();
  });

  it('restores the previous display with one back navigation when the display changes', async () => {
    const {router} = renderMobileBuildsTab();

    await userEvent.click(await screen.findByRole('button', {name: 'Display Size'}));
    await userEvent.click(screen.getByRole('option', {name: 'Distribution'}));
    await screen.findByRole('button', {name: 'Display Distribution'});

    router.navigate(-1);
    await screen.findByRole('button', {name: 'Display Size'});

    expect(router.location.query.display).toBeUndefined();
    expect(router.location.query.query).toBeUndefined();
  });

  it('keeps the previous cursor when navigating back after a search', async () => {
    const {router} = renderMobileBuildsTab({display: 'distribution', cursor: '0:25:0'});

    const searchInput = await screen.findByTestId('query-builder-input');
    await userEvent.type(searchInput, 'install_groups:alpha{enter}');
    await waitFor(() => {
      expect(router.location.query.query).toBe('install_groups:alpha');
    });

    router.navigate(-1);
    await waitFor(() => {
      expect(
        screen.queryByRole('row', {name: 'install_groups:alpha'})
      ).not.toBeInTheDocument();
    });

    expect(router.location.query.query).toBeUndefined();
    expect(router.location.query.cursor).toBe('0:25:0');
  });

  it('shows the Download CSV button on the distribution display', async () => {
    renderMobileBuildsTab({display: 'distribution'});
    expect(await screen.findByRole('button', {name: 'Download CSV'})).toBeInTheDocument();
  });

  it('hides the Download CSV button on the size display', async () => {
    renderMobileBuildsTab();
    // Wait for the controls to render before asserting the button is absent.
    expect(await screen.findByRole('button', {name: 'Display Size'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Download CSV'})).not.toBeInTheDocument();
  });

  it('allows searching within the mobile-builds tab', async () => {
    const mobileProject = ProjectFixture({
      id: '13',
      slug: 'mobile-project-2',
      platform: 'android',
      features: ['releases'],
    });

    ProjectsStore.loadInitialData([mobileProject]);
    PageFiltersStore.updateProjects([Number(mobileProject.id)], null);

    const buildsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builds/`,
      body: [
        {
          id: 'build-id',
          project_id: 13,
          project_slug: 'mobile-project-2',
          state: 1,
          app_info: {
            app_id: 'com.example.app',
            name: 'Example App',
            platform: 'android',
            build_number: '1',
            version: '1.0.0',
            date_added: '2024-01-01T00:00:00Z',
          },
          size_info: {},
          vcs_info: {head_sha: 'abcdef1', pr_number: 123, head_ref: 'main'},
        },
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'POST',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/branch/values/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });
    render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {tab: 'mobile-builds', query: 'sha:abcdef1'},
        },
      },
    });

    expect(await screen.findByTestId('query-builder-input')).toBeInTheDocument();

    await waitFor(() =>
      expect(buildsMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/builds/`,
        expect.objectContaining({
          query: expect.objectContaining({
            per_page: 25,
            statsPeriod: '14d',
            query: 'sha:abcdef1 !size_state:not_ran',
          }),
        })
      )
    );

    const searchInput = screen.getByTestId('query-builder-input');

    // Type additional search term and press Enter to submit
    await userEvent.type(searchInput, ' branch:main{enter}');

    // Wait for the API call with the complete search query
    // Note: The SearchQueryBuilder appends to the existing query rather than replacing
    await waitFor(() =>
      expect(buildsMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/builds/`,
        expect.objectContaining({
          query: expect.objectContaining({
            per_page: 25,
            statsPeriod: '14d',
            query: `sha:abcdef1 branch:${WildcardOperators.CONTAINS}main !size_state:not_ran`,
          }),
        })
      )
    );
  });

  it('resets tab when switching back to releases tab from mobile builds', async () => {
    const mobileProject = ProjectFixture({
      id: '14',
      slug: 'mobile-project-3',
      platform: 'android',
      features: ['releases'],
    });

    ProjectsStore.loadInitialData([mobileProject]);
    PageFiltersStore.updateProjects([Number(mobileProject.id)], null);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builds/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      body: [],
    });

    const {router} = render(<ReleasesList />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/releases/`,
          query: {tab: 'mobile-builds', query: 'sha:abcdef1', statsPeriod: '7d'},
        },
      },
    });

    await userEvent.click(screen.getByRole('tab', {name: 'Releases'}));

    expect(router.location.query.tab).toBeUndefined();
  });

  it('autocompletes semver search tag', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/release.version/values/`,
      body: [
        {
          count: null,
          firstSeen: null,
          key: 'release.version',
          lastSeen: null,
          name: 'sentry@0.5.3',
          value: 'sentry@0.5.3',
        },
      ],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'POST',
    });
    render(<ReleasesList />, {organization});
    const smartSearchBar = await screen.findByRole('combobox', {
      name: 'Add a search term',
    });
    await userEvent.click(smartSearchBar);
    await userEvent.clear(smartSearchBar);
    expect(await screen.findByRole('option', {name: 'release'})).toBeInTheDocument();

    await userEvent.clear(smartSearchBar);
    await userEvent.click(screen.getByRole('option', {name: 'release.version'}));

    expect(await screen.findByText('sentry@0.5.3')).toBeInTheDocument();
  });
});
