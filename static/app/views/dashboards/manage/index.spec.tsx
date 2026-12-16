import {DashboardListItemFixture} from 'sentry-fixture/dashboard';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';
import {selectEvent} from 'sentry-test/selectEvent';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import ManageDashboards from 'sentry/views/dashboards/manage';
import {getPaginationPageLink} from 'sentry/views/organizationStats/utils';

const FEATURES = ['discover-query', 'dashboards-prebuilt-insights-dashboards'];

describe('Dashboards > Detail', () => {
  const mockAuthorizedOrg = OrganizationFixture({features: FEATURES});
  beforeEach(() => {
    act(() => ProjectsStore.loadInitialData([ProjectFixture()]));

    MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/?sort=name&per_page=9',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/starred/',
      body: [],
    });
  });
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard'})],
    });

    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(await screen.findByText('All Dashboards')).toBeInTheDocument();

    expect(await screen.findByText('Test Dashboard')).toBeInTheDocument();

    expect(screen.queryAllByTestId('loading-placeholder')).toHaveLength(0);
  });

  it('shows error message when receiving error', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      statusCode: 400,
    });
    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(await screen.findByText('Oops! Something went wrong')).toBeInTheDocument();
  });

  it('denies access on no projects', async () => {
    act(() => ProjectsStore.loadInitialData([]));

    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(
      await screen.findByText('You need at least one project to use this view')
    ).toBeInTheDocument();
  });

  it('does not fetch dashboards when there are no projects', async () => {
    act(() => ProjectsStore.loadInitialData([]));

    const dashboardsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });

    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(
      await screen.findByText('You need at least one project to use this view')
    ).toBeInTheDocument();

    expect(dashboardsRequest).not.toHaveBeenCalled();
  });

  it('creates new dashboard', async () => {
    const org = OrganizationFixture({features: FEATURES, hideAiFeatures: true});

    const {router} = render(<ManageDashboards />, {organization: org});

    await userEvent.click(await screen.findByTestId('dashboard-create'));

    expect(router.location.pathname).toBe('/organizations/org-slug/dashboards/new/');
  });

  it('opens the dashboard JSON import dialog', async () => {
    const organization = OrganizationFixture({
      features: [...FEATURES, 'dashboards-import'],
    });
    render(<ManageDashboards />, {organization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'Import Dashboard from JSON'})
    );
    renderGlobalModal();

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('heading', {name: 'Import Dashboard from JSON File'})
    ).toBeInTheDocument();
  });

  it('can sort', async () => {
    const org = OrganizationFixture({features: FEATURES});
    const dashboardsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });

    const {router} = render(<ManageDashboards />, {organization: org});

    await selectEvent.select(
      await screen.findByRole('button', {name: /sort by/i}),
      'Dashboard Name (A-Z)'
    );

    await waitFor(() =>
      expect(dashboardsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({sort: 'title'})})
      )
    );
    expect(router.location.query).toEqual({sort: 'title'});
  });

  it('defaults to recently viewed sort', async () => {
    const org = OrganizationFixture({features: FEATURES});

    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard'})],
    });

    render(<ManageDashboards />, {organization: org});

    expect(await screen.findByText('Test Dashboard')).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      '/organizations/org-slug/dashboards/',
      expect.objectContaining({query: expect.objectContaining({sort: 'recentlyViewed'})})
    );
  });

  it('requests only custom dashboards on the Custom Dashboards tab', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard'})],
    });

    render(<ManageDashboards />, {
      organization: mockAuthorizedOrg,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/',
          query: {filter: 'excludePrebuilt'},
        },
      },
    });

    expect(await screen.findByText('Custom Dashboards')).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      '/organizations/org-slug/dashboards/',
      expect.objectContaining({
        query: expect.objectContaining({filter: 'excludePrebuilt'}),
      })
    );
  });

  it('ignores the custom filter without the prebuilt dashboards feature', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard'})],
    });

    render(<ManageDashboards />, {
      organization: OrganizationFixture({features: ['discover-query']}),
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/',
          query: {filter: 'excludePrebuilt'},
        },
      },
    });

    expect(await screen.findByText('All Dashboards')).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      '/organizations/org-slug/dashboards/',
      expect.objectContaining({
        query: expect.not.objectContaining({filter: expect.anything()}),
      })
    );
  });

  it('can search', async () => {
    const org = OrganizationFixture({features: FEATURES});
    const dashboardsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });

    const {router} = render(<ManageDashboards />, {organization: org});

    await userEvent.click(await screen.findByPlaceholderText('Search Dashboards'));
    await userEvent.keyboard('dash');
    await userEvent.keyboard('[Enter]');

    await waitFor(() =>
      expect(dashboardsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({query: 'dash'})})
      )
    );
    expect(router.location.query).toEqual({query: 'dash'});
  });

  it('pushes history and clears the cursor when searching', async () => {
    const org = OrganizationFixture({features: FEATURES});
    const onNuqsUrlUpdate = jest.fn();
    const dashboardsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });

    const {router} = render(<ManageDashboards />, {
      organization: org,
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {pathname: '/mock-pathname/', query: {cursor: '0:9:0', sort: 'title'}},
      },
    });

    await userEvent.click(await screen.findByPlaceholderText('Search Dashboards'));
    await userEvent.keyboard('dash');
    await userEvent.keyboard('[Enter]');

    await waitFor(() =>
      expect(dashboardsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({query: 'dash'})})
      )
    );
    expect(router.location.query).toEqual({query: 'dash', sort: 'title'});
    expect(onNuqsUrlUpdate).toHaveBeenLastCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'push'})})
    );
  });

  it('writes the default sort when the URL sort is invalid', async () => {
    const org = OrganizationFixture({features: FEATURES});
    const dashboardsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });

    const {router} = render(<ManageDashboards />, {
      organization: org,
      initialRouterConfig: {
        location: {pathname: '/mock-pathname/', query: {sort: 'not-a-sort'}},
      },
    });

    await waitFor(() => expect(router.location.query).toEqual({sort: 'recentlyViewed'}));
    await waitFor(() =>
      expect(dashboardsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({sort: 'recentlyViewed'}),
        })
      )
    );
  });

  it('uses pagination correctly', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard 1'})],
      headers: {Link: getPaginationPageLink({numRows: 15, pageSize: 9, offset: 0})},
    });

    const {router} = render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(await screen.findByText('Test Dashboard 1')).toBeInTheDocument();
    const nextPageRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [],
    });
    await userEvent.click(await screen.findByLabelText('Next'));

    await waitFor(() =>
      expect(nextPageRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({cursor: '0:9:0'})})
      )
    );
    expect(router.location.query).toEqual({cursor: '0:9:0'});
  });

  it('disables pagination correctly', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard 1'})],
      headers: {Link: getPaginationPageLink({numRows: 15, pageSize: 9, offset: 0})},
    });

    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(await screen.findByText('Test Dashboard 1')).toBeInTheDocument();
    expect(screen.getByLabelText('Previous')).toBeDisabled();
  });

  it('renders the table view', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [DashboardListItemFixture({title: 'Test Dashboard 1'})],
      headers: {Link: getPaginationPageLink({numRows: 15, pageSize: 9, offset: 0})},
    });

    render(<ManageDashboards />, {organization: mockAuthorizedOrg});

    expect(await screen.findByTestId('grid-editable')).toBeInTheDocument();
  });
});
