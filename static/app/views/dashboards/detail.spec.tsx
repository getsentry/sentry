import * as Sentry from '@sentry/react';
import {DashboardFixture} from 'sentry-fixture/dashboard';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ReleaseFixture} from 'sentry-fixture/release';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';
import {WidgetFixture} from 'sentry-fixture/widget';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import * as dashboardActions from 'sentry/actionCreators/dashboards';
import * as modals from 'sentry/actionCreators/modal';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {TopBar} from 'sentry/views/navigation/topBar';

import {useGetStarredDashboards} from './hooks/useGetStarredDashboards';
import {PrebuiltDashboardId} from './utils/prebuiltConfigs';
import {useWidgetBuilderState} from './widgetBuilder/hooks/useWidgetBuilderState';
import {UNSAVED_FILTERS_MESSAGE} from './constants';
import CreateDashboard from './create';
import {DashboardDetailWithInjectedProps as DashboardDetail} from './detail';
import * as types from './types';
import {DashboardState} from './types';
import ViewEditDashboard from './view';

jest.mock('sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderState');
function StarredDashboardTitle() {
  const {data: dashboards = []} = useGetStarredDashboards();
  return <span aria-label="Starred dashboard title">{dashboards[0]?.title}</span>;
}

class MockIntersectionObserver {
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
  }

  callback: IntersectionObserverCallback;
  elements = new Set<Element>();

  observe(target: Element): void {
    this.elements.add(target);
    // Always intersect the element right away
    this.triggerIntersection(true);
  }

  unobserve(): void {}
  disconnect(): void {}
  takeRecords() {}

  triggerIntersection(isIntersecting = true): void {
    const entries = Array.from(this.elements).map(target => ({
      time: Date.now(),
      target,
      boundingClientRect: target.getBoundingClientRect(),
      rootBounds: null,
      intersectionRect: isIntersecting
        ? target.getBoundingClientRect()
        : new DOMRectReadOnly(),
      intersectionRatio: isIntersecting ? 1 : 0,
      isIntersecting,
    }));

    if (entries.length > 0) {
      this.callback(entries, this as any);
    }
  }
}

async function openPermissionsModal() {
  await userEvent.click(await screen.findByRole('button', {name: 'Dashboard actions'}));
  await userEvent.click(screen.getByRole('menuitemradio', {name: 'View Permissions'}));
  await screen.findByRole('heading', {name: 'View Permissions'});
}

describe('Dashboards > Detail', () => {
  const organization = OrganizationFixture({features: ['discover-query']});
  const projects = [ProjectFixture()];
  const DASHBOARD_ROUTE = '/organizations/:orgId/dashboard/:dashboardId/';
  const DASHBOARD_WIDGET_ROUTE =
    '/organizations/:orgId/dashboard/:dashboardId/widget/:widgetId/';
  const DASHBOARD_NEW_ROUTE = '/organizations/:orgId/dashboards/new/';
  const DASHBOARD_WIDGET_BUILDER_ROUTE =
    '/organizations/:orgId/dashboard/:dashboardId/widget-builder/widget/:widgetIndex/edit/';
  const DASHBOARD_NEW_WIDGET_BUILDER_ROUTE =
    '/organizations/:orgId/dashboard/:dashboardId/widget-builder/widget/new/';

  function makeDashboardRouterConfig({
    pathname,
    route,
    routes,
    query = {},
    state,
  }: {
    pathname: string;
    query?: Record<string, string | number | string[]>;
    route?: string;
    routes?: string[];
    state?: Record<string, unknown>;
  }) {
    return {
      initialRouterConfig: {
        location: {pathname, query, ...(state ? {state} : {})},
        ...(route ? {route} : {routes}),
      },
    };
  }

  async function activateDashboardEditMode() {
    await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
    await screen.findByRole('button', {name: 'Save and Finish'});
  }

  window.IntersectionObserver = MockIntersectionObserver as any;

  describe('prebuilt dashboards', () => {
    let initialData!: ReturnType<typeof initializeOrg>;

    beforeEach(() => {
      jest.spyOn(toast, 'loading').mockClear();
      MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
      act(() => ProjectsStore.loadInitialData(projects));
      initialData = initializeOrg({organization});

      MockApiClient.addMockResponse({url: '/organizations/org-slug/tags/', body: []});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: [ProjectFixture()],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [
          DashboardFixture([], {id: 'default-overview', title: 'Default'}),
          DashboardFixture([], {id: '1', title: 'Custom Errors'}),
        ],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/default-overview/',
        body: DashboardFixture([], {id: 'default-overview', title: 'Default'}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/visit/',
        method: 'POST',
        body: [],
        statusCode: 200,
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/users/',
        method: 'GET',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/sdk-updates/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        method: 'GET',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      MockApiClient.addMockResponse({
        method: 'GET',
        url: '/organizations/org-slug/issues/',
        body: [],
      });
      MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/stats/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/measurements-meta/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-items/attributes/',
        body: [],
      });
    });

    afterEach(() => {
      MockApiClient.clearMockResponses();
    });

    // TODO(nar): Flaky test
    // eslint-disable-next-line jest/no-disabled-tests
    it.skip('assigns unique IDs to all widgets so grid keys are unique', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/default-overview/',
        body: DashboardFixture(
          [
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'Default Widget 1',
              interval: '1d',
            }),
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:transaction',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'Default Widget 2',
              interval: '1d',
            }),
          ],
          {id: 'default-overview', title: 'Default'}
        ),
      });
      initialData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
      });

      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/default-overview/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      expect(await screen.findByText('Default Widget 1')).toBeInTheDocument();
      expect(screen.getByText('Default Widget 2')).toBeInTheDocument();
    });
  });

  describe('custom dashboards', () => {
    let initialData!: ReturnType<typeof initializeOrg>;
    let widgets!: Array<ReturnType<typeof WidgetFixture>>;
    let mockVisit!: jest.Mock;
    let mockPut!: jest.Mock;
    let mockScrollIntoView!: jest.Mock;

    beforeEach(() => {
      registerOverride(
        'component:dashboards-limit-provider',
        () =>
          function DashboardLimitProvider({children}) {
            return typeof children === 'function'
              ? children({
                  dashboardsLimit: 0,
                  hasReachedDashboardLimit: false,
                  isLoading: false,
                  limitMessage: null,
                })
              : children;
          }
      );
      window.confirm = jest.fn();
      MockApiClient.addMockResponse({url: '/organizations/org-slug/teams/', body: []});
      initialData = initializeOrg({organization, router: {location: LocationFixture()}});
      MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
      PageFiltersStore.init();
      PageFiltersStore.onInitializeUrlState({
        projects: [],
        environments: [],
        datetime: {start: null, end: null, period: '14d', utc: null},
      });
      widgets = [
        WidgetFixture({
          queries: [
            {
              name: '',
              conditions: 'event.type:error',
              fields: ['count()'],
              columns: [],
              aggregates: ['count()'],
              orderby: '-count()',
            },
          ],
          title: 'Errors',
          interval: '1d',
          widgetType: types.WidgetType.ERRORS,
          id: '1',
        }),
        WidgetFixture({
          queries: [
            {
              name: '',
              conditions: 'event.type:transaction',
              fields: ['count()'],
              columns: [],
              aggregates: ['count()'],
              orderby: '-count()',
            },
          ],
          title: 'Transactions',
          interval: '1d',
          widgetType: types.WidgetType.TRANSACTIONS,
          id: '2',
        }),
        WidgetFixture({
          queries: [
            {
              name: '',
              conditions: 'event.type:transaction transaction:/api/cats',
              fields: ['p50()'],
              columns: [],
              aggregates: ['p50()'],
              orderby: '-p50()',
            },
          ],
          title: 'p50 of /api/cats',
          interval: '1d',
          id: '3',
        }),
      ];
      mockVisit = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/visit/',
        method: 'POST',
        body: [],
        statusCode: 200,
      });
      MockApiClient.addMockResponse({url: '/organizations/org-slug/tags/', body: []});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: [ProjectFixture()],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [
          {
            ...DashboardFixture([], {id: 'default-overview', title: 'Default'}),
            widgetDisplay: ['area'],
          },
          {
            ...DashboardFixture([], {id: '1', title: 'Custom Errors'}),
            widgetDisplay: ['area'],
          },
        ],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {},
          createdBy: UserFixture({id: '1'}),
        }),
      });
      mockPut = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture(widgets, {id: '1', title: 'Custom Errors'}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-stats/',
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      MockApiClient.addMockResponse({
        method: 'POST',
        url: '/organizations/org-slug/dashboards/widgets/',
        body: [],
      });
      MockApiClient.addMockResponse({
        method: 'GET',
        url: '/organizations/org-slug/recent-searches/',
        body: [],
      });
      MockApiClient.addMockResponse({
        method: 'GET',
        url: '/organizations/org-slug/issues/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        method: 'GET',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/users/',
        method: 'GET',
        body: [],
      });
      MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/stats/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/sdk-updates/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/measurements-meta/',
        body: [],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-items/attributes/',
        body: [],
      });

      mockScrollIntoView = jest.fn();
      window.HTMLElement.prototype.scrollIntoView = mockScrollIntoView;
    });

    afterEach(() => {
      MockApiClient.clearMockResponses();
      jest.clearAllMocks();
    });

    function mockWidgetSeriesRequests() {
      return {
        eventsStatsMock: MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-stats/',
          body: {data: []},
        }),
        timeseriesMock: MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-timeseries/',
          body: {timeSeries: []},
        }),
      };
    }

    // Widgets refetch in an effect after the URL updates. Without waiting for it,
    // the refetch can fire after afterEach clears the mock responses.
    async function waitForWidgetsRefetchedWithoutRelease({
      eventsStatsMock,
      timeseriesMock,
    }: ReturnType<typeof mockWidgetSeriesRequests>) {
      const withQuery = (query: string) =>
        expect.objectContaining({query: expect.objectContaining({query})});

      await waitFor(() => {
        expect(eventsStatsMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events-stats/',
          withQuery('event.type:transaction')
        );
      });
      await waitFor(() => {
        expect(timeseriesMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events-timeseries/',
          withQuery('event.type:error')
        );
      });
      await waitFor(() => {
        expect(timeseriesMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events-timeseries/',
          withQuery('event.type:transaction transaction:/api/cats')
        );
      });
    }

    const previousDashboard = '/organizations/org-slug/dashboard/2/';
    it.each([
      {action: 'push', target: previousDashboard},
      {action: 'back', target: -1},
      {action: 'Create Dashboard', target: '/organizations/org-slug/dashboards/new/'},
      {action: 'Create Dashboard on a customer domain', target: '/dashboards/new/'},
    ])(
      'allows query updates and asks before leaving a dirty dashboard via $action',
      async ({target}) => {
        const pathname = '/organizations/org-slug/dashboard/1/';
        const {router} = render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={DashboardFixture([widgets[0]!], {id: '1'})}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: previousDashboard,
              route: DASHBOARD_ROUTE,
            }),
          }
        );

        router.navigate(pathname);

        await userEvent.click(await screen.findByRole('button', {name: 'Delete Widget'}));
        router.navigate('?statsPeriod=7d', {replace: true});
        expect(router.location.query.statsPeriod).toBe('7d');
        expect(window.confirm).not.toHaveBeenCalled();

        jest
          .spyOn(window, 'confirm')
          .mockReturnValueOnce(false)
          .mockReturnValueOnce(true);
        router.navigate(target);
        expect(window.confirm).toHaveBeenCalledTimes(1);
        expect(router.location.pathname).toBe(pathname);
        expect(
          screen.queryByRole('button', {name: 'Delete Widget'})
        ).not.toBeInTheDocument();

        router.navigate(target);
        await waitFor(() =>
          expect(router.location.pathname).toBe(
            target === -1 ? previousDashboard : target
          )
        );
        expect(window.confirm).toHaveBeenCalledTimes(2);
      }
    );

    it('returns to the dashboard list without a second prompt after deleting a dirty dashboard', async () => {
      const deleteRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'DELETE',
        statusCode: 204,
      });
      const {router} = render(
        <DashboardDetail
          initialState={DashboardState.EDIT}
          dashboard={DashboardFixture([widgets[0]!], {id: '1'})}
          onDashboardUpdate={jest.fn()}
        />,
        {
          organization: initialData.organization,
          ...makeDashboardRouterConfig({
            pathname: '/organizations/org-slug/dashboard/1/',
            route: DASHBOARD_ROUTE,
          }),
        }
      );
      renderGlobalModal({organization: initialData.organization});

      await userEvent.click(await screen.findByRole('button', {name: 'Delete Widget'}));
      await userEvent.click(screen.getByRole('button', {name: 'Dashboard actions'}));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Delete'}));
      const dialog = await screen.findByRole('dialog');
      await userEvent.click(within(dialog).getByRole('button', {name: 'Confirm'}));

      expect(deleteRequest).toHaveBeenCalledTimes(1);
      await waitFor(() =>
        expect(router.location.pathname).toBe('/organizations/org-slug/dashboards/')
      );
      expect(window.confirm).not.toHaveBeenCalled();
    });

    it('can remove widgets', async () => {
      const updateMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture([widgets[0]!], {id: '1', title: 'Custom Errors'}),
      });
      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      await waitFor(() => expect(mockVisit).toHaveBeenCalledTimes(1));

      await activateDashboardEditMode();

      // Remove the second and third widgets
      await userEvent.click(
        (await screen.findAllByRole('button', {name: 'Delete Widget'}))[1]!
      );
      await userEvent.click(
        (await screen.findAllByRole('button', {name: 'Delete Widget'}))[1]!
      );

      // Save changes
      await userEvent.click(screen.getByRole('button', {name: 'Save and Finish'}));

      expect(updateMock).toHaveBeenCalled();
      expect(updateMock).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            title: 'Custom Errors',
            widgets: [expect.objectContaining(widgets[0])],
          }),
        })
      );

      // Visit should not be called again on dashboard update
      expect(mockVisit).toHaveBeenCalledTimes(1);
    });

    it('renames from the actions menu without touching widgets', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/starred/',
        body: [DashboardFixture([], {id: '1', title: 'Custom Errors'})],
      });

      render(
        <OrganizationContext value={initialData.organization}>
          <StarredDashboardTitle />
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      await waitFor(() => {
        expect(screen.getByLabelText('Starred dashboard title')).toHaveTextContent(
          'Custom Errors'
        );
      });

      renderGlobalModal({organization: initialData.organization});

      const renameMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture(widgets, {id: '1', title: 'Renamed Dashboard'}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/starred/',
        body: [DashboardFixture([], {id: '1', title: 'Renamed Dashboard'})],
      });

      await userEvent.click(screen.getByRole('button', {name: 'Dashboard actions'}));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Rename'}));

      const dialog = await screen.findByRole('dialog');
      await userEvent.clear(within(dialog).getByRole('textbox'));
      await userEvent.type(within(dialog).getByRole('textbox'), 'Renamed Dashboard');
      await userEvent.click(within(dialog).getByRole('button', {name: 'Save Changes'}));

      await waitFor(() => expect(renameMock).toHaveBeenCalled());

      // Renaming never enters an edit session, so it must not carry widgets.
      expect(renameMock).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({method: 'PUT', data: {title: 'Renamed Dashboard'}})
      );

      // `onRename` feeds the new title back through `onDashboardUpdate`, so the
      // header reflects it without a refetch.
      expect(await screen.findByText('Renamed Dashboard')).toBeInTheDocument();
    });

    it('appends dashboard-level filters to series request', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {release: ['abc@1.2.0']},
        }),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-stats/',
        body: [],
      });
      const mock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });

      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      await waitFor(() =>
        expect(mock).toHaveBeenLastCalledWith(
          '/organizations/org-slug/events-timeseries/',
          expect.objectContaining({
            query: expect.objectContaining({
              query:
                '(event.type:transaction transaction:/api/cats) release:"abc@1.2.0" ',
            }),
          })
        )
      );
    });

    it('shows add widget option', async () => {
      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      await activateDashboardEditMode();
      expect(await screen.findByRole('button', {name: 'Add Widget'})).toBeInTheDocument();
    });

    it('shows top level release filter', async () => {
      const mockReleases = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [ReleaseFixture()],
      });

      initialData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
      });

      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        {
          ...makeDashboardRouterConfig({
            pathname: '/organizations/org-slug/dashboard/1/',
            route: DASHBOARD_ROUTE,
            query: {},
          }),
          organization: initialData.organization,
        }
      );
      expect(await screen.findByText('All Releases')).toBeInTheDocument();
      expect(mockReleases).toHaveBeenCalledTimes(1);
    });

    it('renders the redesigned dashboard breadcrumb in the top bar', async () => {
      const pageFrameOrganization = OrganizationFixture({
        slug: 'org-slug',
        features: [...organization.features, 'dashboards-import'],
      });

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {id: '1', title: 'Custom Errors'})}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );

      const breadcrumbs = await screen.findByRole('list');
      expect(within(breadcrumbs).getByRole('link', {name: 'Dashboards'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/dashboards/'
      );
      expect(
        screen.getByRole('heading', {name: 'Custom Errors', level: 1})
      ).toBeInTheDocument();
      expect(within(breadcrumbs).queryByText('Custom Errors')).not.toBeInTheDocument();

      // Starring trails the actions menu as its own button, rather than hiding
      // a click deep inside it.
      expect(screen.getByRole('button', {name: 'Star'})).toBeVisible();

      await userEvent.click(screen.getByRole('button', {name: 'Dashboard actions'}));
      expect(
        await screen.findByRole('menuitemradio', {name: 'View Permissions'})
      ).toBeVisible();
      expect(screen.queryByRole('menuitemradio', {name: 'Edit'})).not.toBeInTheDocument();
      expect(screen.queryByRole('menuitemradio', {name: 'Star'})).not.toBeInTheDocument();
      expect(
        screen.getByRole('menuitemradio', {name: 'Show version history'})
      ).toBeVisible();
      expect(screen.getByRole('menuitemradio', {name: 'Export'})).toBeVisible();
      expect(screen.getByRole('menuitemradio', {name: 'Duplicate'})).toBeVisible();

      // The redesigned BreadcrumbList hides its slash dividers from the a11y tree
      // (unlike the legacy breadcrumbs, whose divider surfaced as a visible img),
      // so there are no visible imgs in this view-only crumb.
      expect(within(breadcrumbs).queryAllByRole('img')).toHaveLength(0);
    });

    it('keeps supported breadcrumb actions on prebuilt dashboards', async () => {
      const pageFrameOrganization = OrganizationFixture({slug: 'org-slug'});

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {
              id: '1',
              prebuiltId: PrebuiltDashboardId.FRONTEND_SESSION_HEALTH,
              title: 'Prebuilt Dashboard',
            })}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );

      expect(await screen.findByRole('button', {name: 'Star'})).toBeVisible();

      await userEvent.click(
        await screen.findByRole('button', {name: 'Dashboard actions'})
      );

      expect(await screen.findByRole('menuitemradio', {name: 'Duplicate'})).toBeVisible();
      expect(
        screen.queryByRole('menuitemradio', {name: 'View Permissions'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Show version history'})
      ).not.toBeInTheDocument();
    });

    it('explains why breadcrumb duplicate is disabled at the dashboard limit', async () => {
      registerOverride(
        'component:dashboards-limit-provider',
        () =>
          function DashboardLimitProvider({children}) {
            return typeof children === 'function'
              ? children({
                  dashboardsLimit: 1,
                  hasReachedDashboardLimit: true,
                  isLoading: false,
                  limitMessage: 'You have reached your dashboard limit.',
                })
              : children;
          }
      );
      const pageFrameOrganization = OrganizationFixture({slug: 'org-slug'});

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {
              id: '1',
              prebuiltId: PrebuiltDashboardId.FRONTEND_SESSION_HEALTH,
              title: 'Prebuilt Dashboard',
            })}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Dashboard actions'})
      );
      const duplicate = await screen.findByRole('menuitemradio', {name: 'Duplicate'});
      expect(duplicate).toHaveAttribute('aria-disabled', 'true');

      await userEvent.hover(duplicate);
      expect(
        await screen.findByText('You have reached your dashboard limit.')
      ).toBeVisible();
    });

    it('shows access controls to org managers without dashboard edit access', async () => {
      const pageFrameOrganization = OrganizationFixture({
        slug: 'org-slug',
        access: ['org:read', 'org:write'],
      });

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {
              id: '1',
              createdBy: UserFixture({id: 'another-user'}),
              permissions: {isEditableByEveryone: false, teamsWithEditAccess: []},
              title: 'Restricted Dashboard',
            })}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );
      renderGlobalModal({organization: pageFrameOrganization});

      await openPermissionsModal();

      expect(screen.getByRole('checkbox', {name: 'Select All'})).toBeEnabled();
      expect(screen.getByRole('button', {name: 'Apply'})).toBeInTheDocument();
    });

    it('disables the edit action with unsaved filters', async () => {
      const pageFrameOrganization = OrganizationFixture({slug: 'org-slug'});

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {
              id: '1',
              projects: [1],
              title: 'Custom Errors',
            })}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/dashboard/1/',
              query: {project: '2'},
            },
          },
          organization: pageFrameOrganization,
        }
      );

      const edit = await screen.findByRole('button', {name: 'Edit'});
      expect(edit).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(edit);
      expect(await screen.findByText(UNSAVED_FILTERS_MESSAGE)).toBeVisible();
    });

    it('does not show breadcrumb actions in dashboard preview', async () => {
      const pageFrameOrganization = OrganizationFixture({slug: 'org-slug'});

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.PREVIEW}
            dashboard={DashboardFixture([], {id: '1', title: 'Preview Dashboard'})}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );

      expect(
        await screen.findByRole('heading', {name: 'Preview Dashboard', level: 1})
      ).toBeVisible();
      expect(screen.getByRole('button', {name: 'Go Back'})).toBeVisible();
      expect(screen.getByRole('button', {name: 'Save and Finish'})).toBeVisible();
      expect(
        screen.queryByRole('button', {name: 'Dashboard actions'})
      ).not.toBeInTheDocument();
    });

    it('renders the dashboard breadcrumb in the top bar', async () => {
      const pageFrameOrganization = OrganizationFixture({slug: 'org-slug'});

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {id: '1', title: 'Custom Errors'})}
            onDashboardUpdate={jest.fn()}
          />
        </TopBar.Slot.Provider>,
        {organization: pageFrameOrganization}
      );

      // The Dashboards link and view-only title are both present.
      expect(await screen.findByRole('link', {name: 'Dashboards'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/dashboards/'
      );
      expect(await screen.findByText('Custom Errors')).toBeInTheDocument();
    });

    it('hides add widget option', async () => {
      jest.spyOn(types, 'MAX_WIDGETS', 'get').mockReturnValue(1 as 30);

      render(
        <OrganizationContext value={initialData.organization}>
          <ViewEditDashboard />
        </OrganizationContext>,
        makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        })
      );

      await activateDashboardEditMode();
      expect(screen.queryByRole('button', {name: 'Add widget'})).not.toBeInTheDocument();
    });

    it('renders successfully if more widgets than stored layouts', async () => {
      // A case where someone has async added widgets to a dashboard
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(
          [
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'First Widget',
              interval: '1d',
              id: '1',
              layout: {x: 0, y: 0, w: 2, h: 6, minH: 0},
            }),
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'Second Widget',
              interval: '1d',
              id: '2',
            }),
          ],
          {id: '1', title: 'Custom Errors'}
        ),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      expect(await screen.findByText('First Widget')).toBeInTheDocument();
      expect(await screen.findByText('Second Widget')).toBeInTheDocument();
    });

    it('does not trigger request if layout not updated', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(
          [
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'First Widget',
              interval: '1d',
              id: '1',
              layout: {x: 0, y: 0, w: 2, h: 6, minH: 0},
            }),
          ],
          {id: '1', title: 'Custom Errors'}
        ),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      await activateDashboardEditMode();
      await userEvent.click(await screen.findByText('Save and Finish'));

      expect(screen.getByRole('button', {name: 'Dashboard actions'})).toBeInTheDocument();
      expect(mockPut).not.toHaveBeenCalled();
    });

    it('renders the custom resize handler for a widget', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(
          [
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'First Widget',
              interval: '1d',
              id: '1',
              layout: {x: 0, y: 0, w: 2, h: 6, minH: 0},
            }),
          ],
          {id: '1', title: 'Custom Errors'}
        ),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      await activateDashboardEditMode();
      // https://github.com/typescript-eslint/typescript-eslint/issues/10722
      // eslint-disable-next-line @typescript-eslint/non-nullable-type-assertion-style
      const widget = (await screen.findByText('First Widget')).closest(
        '.react-grid-item'
      ) as HTMLElement;
      const resizeHandle = within(widget).getByTestId('custom-resize-handle');

      expect(resizeHandle).toBeVisible();
    });

    it('does not trigger an alert when the widgets have no layout and user cancels without changes', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(
          [
            WidgetFixture({
              queries: [
                {
                  name: '',
                  conditions: 'event.type:error',
                  fields: ['count()'],
                  aggregates: ['count()'],
                  columns: [],
                  orderby: '-count()',
                },
              ],
              title: 'First Widget',
              interval: '1d',
              id: '1',
              layout: null,
            }),
          ],
          {id: '1', title: 'Custom Errors'}
        ),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      await activateDashboardEditMode();
      await userEvent.click(await screen.findByText('Cancel'));

      expect(window.confirm).not.toHaveBeenCalled();
    });

    it('opens the widget viewer modal using the widget index specified in the url', async () => {
      const openWidgetViewerModal = jest.spyOn(modals, 'openWidgetViewerModal');
      const widget = WidgetFixture({
        queries: [
          {
            name: '',
            conditions: 'event.type:error',
            fields: ['count()'],
            aggregates: ['count()'],
            columns: [],
            orderby: '',
          },
        ],
        title: 'First Widget',
        interval: '1d',
        id: '1',
        layout: null,
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([widget], {id: '1', title: 'Custom Errors'}),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/widget/0/',
          route: DASHBOARD_WIDGET_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      await waitFor(() => {
        expect(openWidgetViewerModal).toHaveBeenCalledWith(
          expect.objectContaining({
            organization: initialData.organization,
            widget,
            onClose: expect.anything(),
          })
        );
      });
    });

    it('keeps the same viewer open across search updates and opens a different widget', async () => {
      const openViewer = jest.spyOn(modals, 'openWidgetViewerModal').mockClear();
      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/widget/0/',
          route: DASHBOARD_WIDGET_ROUTE,
        }),
        organization: initialData.organization,
      });

      await waitFor(() => expect(openViewer).toHaveBeenCalledTimes(1));
      router.navigate('?viewerStart=2022-03-01T02:00:00&viewerEnd=2022-03-01T07:33:20');
      router.navigate('?sort=-count()&page=2&cursor=next', {replace: true});
      router.navigate(-1);
      router.navigate(1);
      expect(openViewer).toHaveBeenCalledTimes(1);

      router.navigate('/organizations/org-slug/dashboard/1/widget/1/');
      await waitFor(() => expect(openViewer).toHaveBeenCalledTimes(2));
      expect(openViewer).toHaveBeenLastCalledWith(
        expect.objectContaining({widget: widgets[1]})
      );
    });

    it.each([
      {action: 'Escape', close: () => userEvent.keyboard('{Escape}')},
      {
        action: 'a backdrop click',
        close: () => userEvent.click(screen.getByTestId('modal-backdrop')),
      },
    ])(
      'closes the fullscreen widget on $action and keeps the dashboard filters',
      async ({close}) => {
        const {router} = render(<ViewEditDashboard />, {
          ...makeDashboardRouterConfig({
            pathname: '/organizations/org-slug/dashboard/1/widget/0/',
            routes: [DASHBOARD_WIDGET_ROUTE, DASHBOARD_ROUTE],
            query: {statsPeriod: '7d', sort: '-count()'},
          }),
          organization: initialData.organization,
        });
        const {waitForModalToHide} = renderGlobalModal({
          organization: initialData.organization,
        });

        const dialog = await screen.findByRole('dialog');
        expect(within(dialog).getByRole('heading', {name: 'Errors'})).toBeInTheDocument();
        await close();
        await waitForModalToHide();

        expect(router.location.pathname).toBe('/organizations/org-slug/dashboard/1/');
        expect(router.location.query).toEqual({statsPeriod: '7d'});
        expect(router.historyAction).toBe('PUSH');
      }
    );

    it('redirects a missing widget to its dashboard with a single error', async () => {
      const error = jest.spyOn(toast, 'error').mockClear();
      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/widget/123/',
          routes: [DASHBOARD_WIDGET_ROUTE, DASHBOARD_ROUTE],
          query: {statsPeriod: '7d'},
        }),
        organization: initialData.organization,
      });
      const openWidgetViewerModal = jest.spyOn(modals, 'openWidgetViewerModal');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors'}),
      });
      expect(router.location.pathname).toBe(
        '/organizations/org-slug/dashboard/1/widget/123/'
      );

      expect(await screen.findByText('All Releases')).toBeInTheDocument();

      expect(openWidgetViewerModal).not.toHaveBeenCalled();

      await waitFor(() => {
        expect(router.location.pathname).toBe('/organizations/org-slug/dashboard/1/');
      });
      expect(router.location.query.statsPeriod).toBe('7d');
      expect(error).toHaveBeenCalledTimes(1);
      expect(error).toHaveBeenCalledWith('Widget not found');
    });

    it('clears the dashboard from history state after showing it', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([WidgetFixture({id: '1', title: 'Saved Widget'})], {
          id: '1',
          title: 'Custom Errors',
        }),
      });

      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d'},
          state: {
            dashboard: DashboardFixture(
              [WidgetFixture({id: '1', title: 'Unsaved Widget'})],
              {id: '1', title: 'Custom Errors'}
            ),
          },
        }),
        organization: initialData.organization,
      });

      expect(await screen.findByText('Unsaved Widget')).toBeInTheDocument();
      await waitFor(() => expect(router.location.state).toBeNull());
      expect(router.location.pathname).toBe('/organizations/org-slug/dashboard/1/');
      expect(router.location.query).toEqual({statsPeriod: '7d'});
      expect(screen.getByText('Unsaved Widget')).toBeInTheDocument();
    });

    it('asks only once per attempt to discard a new dashboard with unsaved edits', async () => {
      const pathname = '/organizations/org-slug/dashboards/new/';
      const {router} = render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname,
          route: DASHBOARD_NEW_ROUTE,
          state: {widgets: [widgets[0]!]},
          query: {statsPeriod: '7d'},
        }),
        organization: initialData.organization,
      });
      await userEvent.click(await screen.findByRole('button', {name: 'Delete Widget'}));

      jest.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
      expect(window.confirm).toHaveBeenCalledTimes(1);
      expect(router.location.pathname).toBe(pathname);
      expect(
        screen.queryByRole('button', {name: 'Delete Widget'})
      ).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
      expect(window.confirm).toHaveBeenCalledTimes(2);
      expect(router.location.pathname).toBe('/organizations/org-slug/dashboards/');
      expect(router.location.query.statsPeriod).toBe('7d');
    });

    it('saves a new dashboard with the page filters', async () => {
      const mockPOST = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        method: 'POST',
        body: [],
      });
      render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboards/new/',
          route: DASHBOARD_NEW_ROUTE,
          query: {statsPeriod: '7d', project: ['2'], environment: ['alpha', 'beta']},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('Save and Finish'));
      expect(mockPOST).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/',
        expect.objectContaining({
          data: expect.objectContaining({
            projects: [2],
            environment: ['alpha', 'beta'],
            period: '7d',
          }),
        })
      );
    });

    it('records the seer run id from the URL when a generated dashboard is saved', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        method: 'POST',
        body: DashboardFixture([], {id: '5', title: 'Generated'}),
      });
      render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboards/new/',
          route: DASHBOARD_NEW_ROUTE,
          query: {seerRunId: '123'},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('Save and Finish'));

      await waitFor(() => {
        expect(Sentry.metrics.count).toHaveBeenCalledWith(
          'dashboards.seer.create.save',
          1,
          {
            attributes: {
              organization_slug: 'org-slug',
              dashboard_id: '5',
              seer_run_id: 123,
            },
          }
        );
      });
    });

    it('tags the save failure with the seer run id from the URL when a generated dashboard fails to save', async () => {
      const setTagSpy = jest.spyOn(Sentry.Scope.prototype, 'setTag');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Internal error'},
      });
      render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboards/new/',
          route: DASHBOARD_NEW_ROUTE,
          query: {seerRunId: '123'},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('Save and Finish'));

      await waitFor(() => {
        expect(Sentry.captureMessage).toHaveBeenCalledWith(
          'Generated dashboard failed to save',
          expect.anything()
        );
      });
      expect(setTagSpy).toHaveBeenCalledWith('seer.run_id', '123');
      setTagSpy.mockRestore();
    });

    it('logs instead of reporting an error when a generated dashboard save returns a 403', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        method: 'POST',
        statusCode: 403,
        body: {detail: 'You do not have permission'},
      });
      render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboards/new/',
          route: DASHBOARD_NEW_ROUTE,
          query: {seerRunId: '123'},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('Save and Finish'));

      await waitFor(() => {
        expect(Sentry.logger.warn).toHaveBeenCalledWith(
          'Generated dashboard failed to save',
          {
            seer_run_id: 123,
            status: 403,
            response: JSON.stringify({detail: 'You do not have permission'}),
          }
        );
      });
      expect(Sentry.captureMessage).not.toHaveBeenCalledWith(
        'Generated dashboard failed to save',
        expect.anything()
      );
    });

    it('reports an error with the response body when a generated dashboard save returns a 400', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        method: 'POST',
        statusCode: 400,
        body: {widgets: ['Invalid widget']},
      });
      render(<CreateDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboards/new/',
          route: DASHBOARD_NEW_ROUTE,
          query: {seerRunId: '123'},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('Save and Finish'));

      await waitFor(() => {
        expect(Sentry.captureMessage).toHaveBeenCalledWith(
          'Generated dashboard failed to save',
          {
            extra: expect.objectContaining({
              response: JSON.stringify({widgets: ['Invalid widget']}),
            }),
          }
        );
      });
      expect(Sentry.logger.warn).not.toHaveBeenCalledWith(
        'Generated dashboard failed to save',
        expect.anything()
      );
    });

    it('opens the widget viewer with saved dashboard filters', async () => {
      const openWidgetViewerModal = jest.spyOn(modals, 'openWidgetViewerModal');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          filters: {release: ['sentry-android-shop@1.2.0']},
        }),
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/widget/1/',
          route: DASHBOARD_WIDGET_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });

      await waitFor(() => {
        expect(openWidgetViewerModal).toHaveBeenCalledWith(
          expect.objectContaining({
            dashboardFilters: {release: ['sentry-android-shop@1.2.0']},
          })
        );
      });
    });

    it.each<{drawer: string; query: Record<string, string>}>([
      {drawer: 'releases', query: {rd: 'show', rdRelease: '1.0.0'}},
      {drawer: 'dropped data', query: {droppedData: 'spans'}},
    ])('redirects the widget route when the $drawer drawer is open', async ({query}) => {
      const openWidgetViewerModal = jest.spyOn(modals, 'openWidgetViewerModal');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {id: '1', title: 'Custom Errors'}),
      });

      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          routes: [DASHBOARD_ROUTE, DASHBOARD_WIDGET_ROUTE],
          query: {statsPeriod: '7d'},
        }),
        organization: initialData.organization,
      });

      await screen.findByRole('button', {name: 'Edit'});
      const search = new URLSearchParams({...query, statsPeriod: '7d', page: '2'});
      router.navigate(`/organizations/org-slug/dashboard/1/widget/0/?${search}`);

      await waitFor(() => {
        expect(router.location.pathname).toBe('/organizations/org-slug/dashboard/1/');
      });

      expect(router.location.query).toEqual({statsPeriod: '7d', ...query});
      expect(router.historyAction).toBe('REPLACE');
      expect(openWidgetViewerModal).not.toHaveBeenCalled();
      router.navigate(-1);
      expect(router.location.pathname).toBe('/organizations/org-slug/dashboard/1/');
      expect(router.location.query).toEqual({statsPeriod: '7d'});
    });

    it('can save dashboard filters in existing dashboard', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
      });
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {
          location: {
            ...LocationFixture(),
            query: {statsPeriod: '7d', release: ['sentry-android-shop@1.2.0']},
          },
        },
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d', release: ['sentry-android-shop@1.2.0']},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByText('Save'));

      expect(mockPut).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            period: '7d',
            filters: {release: ['sentry-android-shop@1.2.0']},
          }),
        })
      );
    });

    it('can clear dashboard filters in compact select', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {release: ['sentry-android-shop@1.2.0']},
        }),
      });

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
      });
      const widgetSeriesMocks = mockWidgetSeriesRequests();
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {location: {...LocationFixture(), query: {statsPeriod: '7d'}}},
      });
      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d'},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByText('sentry-android-shop@1.2.0'));
      await userEvent.click(screen.getAllByText('Clear')[0]!);
      screen.getByText('All Releases');
      await userEvent.click(document.body);

      await waitFor(() => {
        expect(router.location.query).toEqual(
          expect.objectContaining({release: '', globalFilter: ''})
        );
      });
      await waitForWidgetsRefetchedWithoutRelease(widgetSeriesMocks);
    });

    it('writes blank filter params while keeping other params when saved filters are cleared', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {release: ['sentry-android-shop@1.2.0']},
        }),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
      });
      const widgetSeriesMocks = mockWidgetSeriesRequests();
      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d', environment: ['alpha', 'beta']},
        }),
        organization: initialData.organization,
      });

      await userEvent.click(await screen.findByText('sentry-android-shop@1.2.0'));
      await userEvent.click(screen.getAllByText('Clear')[0]!);
      await userEvent.click(document.body);

      await waitFor(() => {
        expect(router.location.query).toEqual({
          statsPeriod: '7d',
          environment: ['alpha', 'beta'],
          release: '',
          globalFilter: '',
        });
      });
      await waitForWidgetsRefetchedWithoutRelease(widgetSeriesMocks);
    });

    it('can save absolute time range in existing dashboard', async () => {
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {
          location: {
            ...LocationFixture(),
            query: {
              start: '2022-07-14T07:00:00',
              end: '2022-07-19T23:59:59',
              utc: 'true',
            },
          },
        },
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {start: '2022-07-14T07:00:00', end: '2022-07-19T23:59:59', utc: 'true'},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByText('Save'));

      expect(mockPut).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            start: '2022-07-14T07:00:00.000',
            end: '2022-07-19T23:59:59.000',
            utc: true,
          }),
        })
      );
    });

    it('can clear dashboard filters in existing dashboard', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
      });
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {
          location: {
            ...LocationFixture(),
            query: {statsPeriod: '7d', environment: ['alpha', 'beta']},
          },
        },
      });
      const {router} = render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d', environment: ['alpha', 'beta']},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByText('All Releases'));
      await userEvent.click(screen.getByText('sentry-android-shop@1.2.0'));
      await userEvent.keyboard('{Escape}');

      await waitFor(() => {
        expect(router.location.query).toEqual(
          expect.objectContaining({release: 'sentry-android-shop@1.2.0'})
        );
      });

      await userEvent.click(screen.getByTestId('filter-bar-cancel'));

      await waitFor(() => expect(router.location.query.release).toBeUndefined());
      expect(await screen.findByText('All Releases')).toBeInTheDocument();
    });

    it('disables the edit-dashboard button when there are unsaved filters', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
      });
      const testData = initializeOrg({
        organization: OrganizationFixture({
          features: ['discover-basic', 'discover-query'],
        }),
        router: {
          location: {
            ...LocationFixture(),
            query: {statsPeriod: '7d', environment: ['alpha', 'beta']},
          },
        },
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {statsPeriod: '7d', environment: ['alpha', 'beta']},
        }),
        organization: testData.organization,
      });

      expect(await screen.findByText('Save')).toBeInTheDocument();
      expect(screen.getByTestId('filter-bar-cancel')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Edit'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('ignores the order of selection of page filters to render unsaved filters', async () => {
      const testProjects = [
        ProjectFixture({id: '1', name: 'first', environments: ['alpha', 'beta']}),
        ProjectFixture({id: '2', name: 'second', environments: ['alpha', 'beta']}),
      ];

      act(() => ProjectsStore.loadInitialData(testProjects));
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: testProjects,
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {},
          environment: ['alpha', 'beta'],
        }),
      });

      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {
          location: {
            ...LocationFixture(),
            query: {
              environment: ['beta', 'alpha'], // Reversed order from saved dashboard
            },
          },
        },
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {environment: ['beta', 'alpha']},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'All Envs'}));
      expect(screen.getByRole('row', {name: 'alpha'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(screen.getByRole('row', {name: 'beta'})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      // Save and Cancel should not appear because alpha, beta is the same as beta, alpha
      expect(screen.queryByText('Save')).not.toBeInTheDocument();
      expect(screen.queryByTestId('filter-bar-cancel')).not.toBeInTheDocument();
    });

    it('uses releases from the URL query params', async () => {
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {location: {...LocationFixture(), query: {release: ['not-selected-1']}}},
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {release: ['not-selected-1']},
        }),
        organization: testData.organization,
      });

      await screen.findByText(/not-selected-1/);
      screen.getByText('Save');
      screen.getByTestId('filter-bar-cancel');
    });

    it('resets release in URL params', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture(widgets, {
          id: '1',
          title: 'Custom Errors',
          filters: {release: ['abc']},
        }),
      });
      const testData = initializeOrg({
        organization: OrganizationFixture({features: ['discover-query']}),
        router: {location: {...LocationFixture(), query: {release: ['not-selected-1']}}},
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {release: ['not-selected-1']},
        }),
        organization: testData.organization,
      });
      await screen.findByText(/not-selected-1/);
      await userEvent.click(screen.getByTestId('filter-bar-cancel'));

      expect(screen.queryByText('not-selected-1')).not.toBeInTheDocument();
    });

    it.each(['initial load', 'external push'])(
      'normalizes partial filter links on %s without leaving an incomplete entry',
      async action => {
        const savedFilter: types.GlobalFilter = {
          dataset: types.WidgetType.SPANS,
          tag: {key: 'os.name', name: 'OS Name'},
          value: 'os.name:[Windows]',
        };
        const linkedFilter: types.GlobalFilter = {
          dataset: types.WidgetType.SPANS,
          tag: {key: 'browser.name', name: 'Browser Name'},
          value: 'browser.name:[Chrome]',
        };
        for (const key of ['os.name', 'browser.name']) {
          MockApiClient.addMockResponse({
            url: `/organizations/org-slug/trace-items/attributes/${key}/values/`,
            body: [],
          });
        }
        const dashboard = DashboardFixture([], {
          id: '1',
          filters: {globalFilter: [savedFilter]},
        });
        const partial = {globalFilter: JSON.stringify(linkedFilter), statsPeriod: '7d'};
        const {router} = render(
          <DashboardDetail initialState={DashboardState.VIEW} dashboard={dashboard} />,
          {
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              route: DASHBOARD_ROUTE,
              query: action === 'initial load' ? partial : {statsPeriod: '7d'},
            }),
            organization: initialData.organization,
          }
        );
        if (action === 'external push') {
          router.navigate({search: new URLSearchParams(partial).toString()});
        }
        const merged = [JSON.stringify(savedFilter), JSON.stringify(linkedFilter)];
        await waitFor(() => expect(router.location.query.globalFilter).toEqual(merged));
        expect(router.historyAction).toBe('REPLACE');
        router.navigate(-1);
        if (action === 'external push') {
          expect(router.location.query.globalFilter).toBeUndefined();
          router.navigate(1);
        }
        expect(router.location.query.globalFilter).toEqual(merged);
        expect(router.location.query.statsPeriod).toBe('7d');
        expect(
          screen.getByRole('button', {name: /os\.name.*Windows/i})
        ).toBeInTheDocument();
        expect(
          screen.getByRole('button', {name: /browser\.name.*Chrome/i})
        ).toBeInTheDocument();
      }
    );

    it('pushes release changes without copying the optimistic dashboard', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [ReleaseFixture({version: '1.2.0', shortVersion: '1.2.0'})],
      });
      const dashboard = DashboardFixture(widgets, {id: '1'});
      const {router} = render(
        <DashboardDetail initialState={DashboardState.VIEW} dashboard={dashboard} />,
        {
          ...makeDashboardRouterConfig({
            pathname: '/organizations/org-slug/dashboard/1/',
            route: DASHBOARD_ROUTE,
            query: {environment: ['alpha', 'beta']},
            state: {dashboard},
          }),
          organization: initialData.organization,
        }
      );

      await userEvent.click(await screen.findByText('All Releases'));
      await userEvent.click(screen.getByText('1.2.0'));
      await userEvent.click(document.body);

      await waitFor(() => expect(router.location.query.release).toBe('1.2.0'));
      expect(router.location.query.environment).toEqual(['alpha', 'beta']);
      expect(router.location.state).toBeNull();

      router.navigate(-1);
      expect(await screen.findByText('All Releases')).toBeInTheDocument();
      expect(router.location.query.release).toBeUndefined();
      expect(router.location.state).toEqual({dashboard});
    });

    it('persists release selections made during search requests that do not appear in default query', async () => {
      // Default response
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            shortVersion: 'sentry-android-shop@1.2.0',
            version: 'sentry-android-shop@1.2.0',
          }),
        ],
        match: [
          MockApiClient.matchQuery({
            project: [],
            per_page: 50,
            environment: [],
            query: undefined,
            sort: 'date',
          }),
        ],
      });
      // Mocked search results
      const searchMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/releases/',
        body: [
          ReleaseFixture({
            id: '9',
            shortVersion: 'search-result',
            version: 'search-result',
          }),
        ],
        match: [
          MockApiClient.matchQuery({
            project: [],
            per_page: 50,
            environment: [],
            query: 's',
            sort: 'date',
          }),
        ],
      });
      const testData = initializeOrg({
        organization: OrganizationFixture({
          features: ['discover-basic', 'discover-query'],
        }),
        router: {location: LocationFixture()},
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: testData.organization,
      });

      await userEvent.click(await screen.findByText('All Releases'));
      await userEvent.type(screen.getByPlaceholderText('Search\u2026'), 's');

      // Wait for debounce and search to complete
      await waitFor(() => {
        expect(searchMock).toHaveBeenCalled();
      });

      await userEvent.click(await screen.findByRole('option', {name: 'search-result'}));

      // Validate that after search is cleared, search result still appears
      expect(await screen.findByText('Latest Release(s)')).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'search-result'})).toBeInTheDocument();
    });

    it('opens the permissions modal from the dashboard actions menu', async () => {
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });
      renderGlobalModal({organization: initialData.organization});

      await openPermissionsModal();

      expect(screen.getByText('Owner')).toBeInTheDocument();
      expect(screen.getByRole('checkbox', {name: 'Select All'})).toBeInTheDocument();
    });

    it('creates and updates new permissions for dashboard with no edit perms initialized', async () => {
      const mockPUT = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors'}),
      });

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });
      renderGlobalModal({organization: initialData.organization});
      await openPermissionsModal();

      // unchecks 'Select All' so only the creator has edit access
      expect(screen.getByRole('checkbox', {name: 'Select All'})).toBeChecked();
      await userEvent.click(screen.getByRole('checkbox', {name: 'Select All'}));
      expect(screen.getByRole('checkbox', {name: 'Select All'})).not.toBeChecked();

      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

      await waitFor(() => {
        expect(mockPUT).toHaveBeenCalledTimes(1);
      });
      expect(mockPUT).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            permissions: {isEditableByEveryone: false, teamsWithEditAccess: []},
          }),
        })
      );
    });

    it('creator can update permissions for dashboard', async () => {
      const mockPUT = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors'}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {
          id: '1',
          title: 'Custom Errors',
          createdBy: UserFixture({id: '781629'}),
          permissions: {isEditableByEveryone: false},
        }),
      });

      const currentUser = UserFixture({id: '781629'});
      ConfigStore.set('user', currentUser);

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });
      renderGlobalModal({organization: initialData.organization});
      await openPermissionsModal();

      // checks 'Select All' so everyone has edit access
      expect(screen.getByRole('checkbox', {name: 'Select All'})).not.toBeChecked();
      await userEvent.click(screen.getByRole('checkbox', {name: 'Select All'}));
      expect(screen.getByRole('checkbox', {name: 'Select All'})).toBeChecked();

      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

      await waitFor(() => {
        expect(mockPUT).toHaveBeenCalledTimes(1);
      });
      expect(mockPUT).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            permissions: {isEditableByEveryone: true, teamsWithEditAccess: []},
          }),
        })
      );
    });

    it('creator can update permissions with teams for dashboard', async () => {
      const mockPUT = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        method: 'PUT',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors'}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {
          id: '1',
          title: 'Custom Errors',
          createdBy: UserFixture({id: '781629'}),
          permissions: {isEditableByEveryone: false},
        }),
      });

      const currentUser = UserFixture({id: '781629'});
      ConfigStore.set('user', currentUser);

      const teamData = [
        {id: '1', slug: 'team1', name: 'Team 1'},
        {id: '2', slug: 'team2', name: 'Team 2'},
        {id: '3', slug: 'team3', name: 'Team 3'},
      ];
      const teams = teamData.map(data => TeamFixture(data));

      TeamStore.loadInitialData(teams);
      MockApiClient.addMockResponse({url: '/organizations/org-slug/teams/', body: teams});

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: initialData.organization,
      });
      renderGlobalModal({organization: initialData.organization});
      await openPermissionsModal();

      expect(screen.getByRole('checkbox', {name: 'Select All'})).not.toBeChecked();
      await userEvent.click(await screen.findByRole('checkbox', {name: 'team1'}));
      await userEvent.click(screen.getByRole('checkbox', {name: 'team2'}));
      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

      await waitFor(() => {
        expect(mockPUT).toHaveBeenCalledTimes(1);
      });
      expect(mockPUT).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/1/',
        expect.objectContaining({
          data: expect.objectContaining({
            permissions: {isEditableByEveryone: false, teamsWithEditAccess: [1, 2]},
          }),
        })
      );
    });

    it('disables edit dashboard and add widget button if user cannot edit dashboard', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [
          DashboardFixture([], {
            id: '1',
            title: 'Custom Errors',
            createdBy: UserFixture({id: '238900'}),
            permissions: {isEditableByEveryone: false},
          }),
        ],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {
          id: '1',
          title: 'Custom Errors',
          createdBy: UserFixture({id: '238900'}),
          permissions: {isEditableByEveryone: false},
        }),
      });

      const currentUser = UserFixture({id: '781629', isSuperuser: false});
      ConfigStore.set('user', currentUser);

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features, access: ['org:read']},
      });

      expect(
        await screen.findByRole('button', {name: 'Dashboard actions'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Edit'})).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Add Widget'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('disables widget edit, duplicate, and delete button when user does not have edit perms', async () => {
      const widget = {
        displayType: types.DisplayType.TABLE,
        interval: '1d',
        queries: [
          {
            name: 'Test Widget',
            fields: ['count()', 'count_unique(user)', 'epm()', 'project'],
            columns: ['project'],
            aggregates: ['count()', 'count_unique(user)', 'epm()'],
            conditions: '',
            orderby: '',
          },
        ],
        title: 'Transactions',
        id: '1',
        widgetType: types.WidgetType.TRANSACTIONS,
      };
      const mockDashboard = DashboardFixture([widget], {
        id: '1',
        title: 'Custom Errors',
        createdBy: UserFixture({id: '238900'}),
        permissions: {isEditableByEveryone: false},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: mockDashboard,
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: mockDashboard,
      });

      const currentUser = UserFixture({id: '781629'});
      ConfigStore.set('user', currentUser);

      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features, access: ['org:read']},
      });

      expect(
        await screen.findByRole('button', {name: 'Dashboard actions'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Edit'})).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Add Widget'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      await userEvent.click(await screen.findByLabelText('Widget actions'));
      expect(
        screen.getByRole('menuitemradio', {name: 'Duplicate Widget'})
      ).toHaveAttribute('aria-disabled', 'true');
      expect(screen.getByRole('menuitemradio', {name: 'Delete Widget'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(screen.getByRole('menuitemradio', {name: 'Edit Widget'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('renders favorite button in unstarred state', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors', isFavorited: false}),
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features},
      });

      expect(await screen.findByRole('button', {name: 'Star'})).toBeVisible();
    });

    it('renders favorite button in favorited state', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors', isFavorited: true}),
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features},
      });

      expect(await screen.findByRole('button', {name: 'Unstar'})).toBeVisible();
    });

    it('toggles favorite button', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors', isFavorited: true}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/favorite/',
        method: 'PUT',
        body: {isFavorited: false},
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features},
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Unstar'}));

      expect(await screen.findByRole('button', {name: 'Star'})).toBeVisible();
    });

    it('keeps the starred state after entering and leaving edit mode', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/',
        body: DashboardFixture([], {id: '1', title: 'Custom Errors', isFavorited: false}),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/1/favorite/',
        method: 'PUT',
        body: {isFavorited: true},
      });
      render(<ViewEditDashboard />, {
        ...makeDashboardRouterConfig({
          pathname: '/organizations/org-slug/dashboard/1/',
          route: DASHBOARD_ROUTE,
          query: {},
        }),
        organization: {features: initialData.organization.features},
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Star'}));
      expect(await screen.findByRole('button', {name: 'Unstar'})).toBeVisible();

      // Editing swaps the page title for an editable field, so the star is
      // unmounted and back again. Starring never refetches the dashboard, so
      // the state has to survive that or the star silently reverts.
      await activateDashboardEditMode();
      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

      expect(await screen.findByRole('button', {name: 'Unstar'})).toBeVisible();
    });

    it('does not render save or edit features on prebuilt insights dashboards', async () => {
      PageFiltersStore.onInitializeUrlState({
        projects: [],
        environments: [],
        datetime: {start: null, end: null, period: '24h', utc: null},
      });
      render(
        <DashboardDetail
          initialState={DashboardState.EMBEDDED}
          dashboard={DashboardFixture([], {
            prebuiltId: PrebuiltDashboardId.FRONTEND_SESSION_HEALTH,
          })}
          onDashboardUpdate={jest.fn()}
        />
      );

      await userEvent.click(await screen.findByText('24H'));
      await userEvent.click(screen.getByText('Last 7 days'));
      await screen.findByText('7D');

      expect(screen.queryByTestId('filter-bar-cancel')).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Save for Everyone'})
      ).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Edit'})).not.toBeInTheDocument();
      expect(screen.queryByText('Add Widget')).not.toBeInTheDocument();
    });

    describe('widget builder redesign', () => {
      let mockUpdateDashboard!: jest.SpyInstance;
      beforeEach(() => {
        jest.spyOn(toast, 'loading').mockClear();
        initialData = initializeOrg({
          organization: OrganizationFixture({features: ['discover-query']}),
        });

        // Mock just the updateDashboard function
        mockUpdateDashboard = jest
          .spyOn(dashboardActions, 'updateDashboard')
          .mockResolvedValue({
            ...DashboardFixture([WidgetFixture({id: '1', title: 'Custom Widget'})]),
          });

        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({dispatch: jest.fn(), state: {}});
      });

      afterEach(() => {
        mockUpdateDashboard.mockRestore();
      });

      it('opens the widget builder slideout when clicking add widget', async () => {
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([])}
            onDashboardUpdate={jest.fn()}
          />,
          {organization: initialData.organization}
        );
        await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Create Custom Widget'})
        );
        expect(await screen.findByText('Custom Widget Builder')).toBeInTheDocument();
      });

      it('opens the widget builder library slideout when clicking add widget from widget library', async () => {
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([])}
            onDashboardUpdate={jest.fn()}
          />,
          {organization: initialData.organization}
        );
        await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'From Widget Library'})
        );
        expect(await screen.findByText('Widget Library')).toBeInTheDocument();
      });

      it('opens the widget library when the widget builder URL sets openWidgetTemplates', async () => {
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={DashboardFixture([], {id: '1'})}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/widget-builder/widget/new/',
              route: DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              query: {openWidgetTemplates: 'true'},
            }),
          }
        );

        expect(await screen.findByText('Widget Library')).toBeInTheDocument();
      });

      it.each([
        {
          id: '1',
          initialState: DashboardState.EDIT,
          pathname: '/organizations/org-slug/dashboard/1/',
          route: '/organizations/:orgId/dashboard/:dashboardId/*',
        },
        {
          id: '',
          initialState: DashboardState.CREATE,
          pathname: '/organizations/org-slug/dashboards/new/',
          route: '/organizations/:orgId/dashboards/new/*',
        },
      ])(
        'opens the widget library without a prompt for unsaved edits on $pathname',
        async ({id, initialState, pathname, route}) => {
          const {router} = render(
            <DashboardDetail
              initialState={initialState}
              dashboard={DashboardFixture([widgets[0]!], {id})}
              onDashboardUpdate={jest.fn()}
            />,
            {
              organization: initialData.organization,
              ...makeDashboardRouterConfig({pathname, route}),
            }
          );
          await userEvent.click(
            await screen.findByRole('button', {name: 'Delete Widget'})
          );

          router.navigate(
            `${pathname}widget-builder/widget/new/?openWidgetTemplates=true`
          );

          expect(await screen.findByText('Widget Library')).toBeInTheDocument();
          expect(window.confirm).not.toHaveBeenCalled();
        }
      );

      it('opens the widget builder slideout when clicking add widget in edit mode', async () => {
        render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={DashboardFixture([])}
            onDashboardUpdate={jest.fn()}
          />,
          {organization: initialData.organization}
        );
        await userEvent.click(await screen.findByLabelText('Add Widget'));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Create Custom Widget'})
        );
        expect(await screen.findByText('Custom Widget Builder')).toBeInTheDocument();
      });

      it('opens the widget builder library slideout when clicking add widget from widget library in edit mode', async () => {
        render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={DashboardFixture([])}
            onDashboardUpdate={jest.fn()}
          />,
          {organization: initialData.organization}
        );
        await userEvent.click(await screen.findByLabelText('Add Widget'));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'From Widget Library'})
        );
        expect(await screen.findByText('Widget Library')).toBeInTheDocument();
      });

      it('allows for editing a widget in edit mode', async () => {
        const mockWidget = WidgetFixture({id: '1', title: 'Custom Widget'});
        const mockDashboard = DashboardFixture([mockWidget], {
          id: '1',
          title: 'Custom Errors',
        });
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({dispatch: jest.fn(), state: {title: 'Updated Widget'}});
        render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        expect(await screen.findByText('Custom Widget')).toBeInTheDocument();
        await userEvent.click(await screen.findByRole('button', {name: 'Edit Widget'}));

        expect(await screen.findByText('Edit Widget')).toBeInTheDocument();

        await userEvent.click(screen.getByText('Update Widget'));

        // The widget builder is closed after the widget is updated
        await waitFor(() => {
          expect(screen.queryByText('Edit Widget')).not.toBeInTheDocument();
        });

        // The widget is updated in the dashboard
        expect((await screen.findAllByText('Updated Widget')).length).toBeGreaterThan(0);
      });

      it('allows for creating a widget in edit mode', async () => {
        const mockDashboard = DashboardFixture([], {id: '1', title: 'Custom Errors'});
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({dispatch: jest.fn(), state: {title: 'Totally new widget'}});
        render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.click(await screen.findByLabelText('Add Widget'));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Create Custom Widget'})
        );

        expect(await screen.findByText('Custom Widget Builder')).toBeInTheDocument();

        await userEvent.click(screen.getByText('Add Widget'));

        // The widget builder is closed after the widget is updated
        expect((await screen.findAllByText('Totally new widget')).length).toBeGreaterThan(
          0
        );

        // The widget is added in the dashboard
        expect((await screen.findAllByText('Totally new widget')).length).toBeGreaterThan(
          0
        );
        expect(mockScrollIntoView).toHaveBeenCalled();
      });

      it('allows for editing a widget in view mode', async () => {
        const mockWidget = WidgetFixture({id: '1', title: 'Custom Widget'});
        const mockDashboard = DashboardFixture([mockWidget], {
          id: '1',
          title: 'Custom Errors',
        });
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({dispatch: jest.fn(), state: {title: 'Updated Widget Title'}});
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        expect(await screen.findByText('Custom Widget')).toBeInTheDocument();
        await userEvent.click(await screen.findByLabelText('Widget actions'));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Edit Widget'})
        );

        expect(await screen.findByText('Edit Widget')).toBeInTheDocument();

        await userEvent.click(screen.getByText('Update Widget'));

        // The widget builder is closed after the widget is updated
        await waitFor(() => {
          expect(screen.queryByText('Edit Widget')).not.toBeInTheDocument();
        });

        // The update action is called with the updated widget
        expect(mockUpdateDashboard).toHaveBeenCalledWith(
          'org-slug',
          expect.objectContaining({
            widgets: [expect.objectContaining({title: 'Updated Widget Title'})],
          }),
          {revisionSource: undefined}
        );
        expect(mockScrollIntoView).toHaveBeenCalled();
      });

      it('enforces the chart minimum height when a big number widget becomes a chart', async () => {
        const bigNumberWidget = WidgetFixture({
          id: '1',
          title: 'Big Number Widget',
          displayType: types.DisplayType.BIG_NUMBER,
          layout: {x: 0, y: 0, w: 2, h: 1, minH: 1},
        });
        const lineWidget = WidgetFixture({
          id: '2',
          title: 'Line Widget',
          displayType: types.DisplayType.LINE,
          layout: {x: 0, y: 1, w: 2, h: 2, minH: 2},
        });
        const mockDashboard = DashboardFixture([bigNumberWidget, lineWidget], {
          id: '1',
          title: 'Custom Errors',
        });
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({
            dispatch: jest.fn(),
            state: {title: 'Big Number Widget', displayType: types.DisplayType.LINE},
          });
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.click((await screen.findAllByLabelText('Widget actions'))[0]!);
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Edit Widget'})
        );
        await userEvent.click(await screen.findByText('Update Widget'));

        await waitFor(() => {
          expect(mockUpdateDashboard).toHaveBeenCalledWith(
            'org-slug',
            expect.objectContaining({
              widgets: [
                expect.objectContaining({
                  id: '1',
                  displayType: types.DisplayType.LINE,
                  layout: expect.objectContaining({x: 0, y: 0, h: 2, minH: 2}),
                }),
                expect.objectContaining({
                  id: '2',
                  layout: expect.objectContaining({x: 0, y: 2, h: 2, minH: 2}),
                }),
              ],
            }),
            {revisionSource: undefined}
          );
        });
      });

      it('leaves other undersized widgets alone when a big number widget becomes a chart', async () => {
        const bigNumberWidget = WidgetFixture({
          id: '1',
          title: 'Big Number Widget',
          displayType: types.DisplayType.BIG_NUMBER,
          layout: {x: 0, y: 0, w: 2, h: 1, minH: 1},
        });
        const legacyLineWidget = WidgetFixture({
          id: '2',
          title: 'Legacy Line Widget',
          displayType: types.DisplayType.LINE,
          layout: {x: 2, y: 0, w: 2, h: 1, minH: 1},
        });
        const mockDashboard = DashboardFixture([bigNumberWidget, legacyLineWidget], {
          id: '1',
          title: 'Custom Errors',
        });
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({
            dispatch: jest.fn(),
            state: {title: 'Big Number Widget', displayType: types.DisplayType.LINE},
          });
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.click((await screen.findAllByLabelText('Widget actions'))[0]!);
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Edit Widget'})
        );
        await userEvent.click(await screen.findByText('Update Widget'));

        await waitFor(() => {
          expect(mockUpdateDashboard).toHaveBeenCalledWith(
            'org-slug',
            expect.objectContaining({
              widgets: [
                expect.objectContaining({
                  id: '1',
                  layout: expect.objectContaining({x: 0, y: 0, h: 2, minH: 2}),
                }),
                expect.objectContaining({
                  id: '2',
                  layout: expect.objectContaining({x: 2, y: 0, h: 1, minH: 1}),
                }),
              ],
            }),
            {revisionSource: undefined}
          );
        });
      });

      it('keeps the height and lowers the minimum when a chart widget becomes a big number', async () => {
        const lineWidget = WidgetFixture({
          id: '1',
          title: 'Line Widget',
          displayType: types.DisplayType.LINE,
          layout: {x: 0, y: 0, w: 2, h: 2, minH: 2},
        });
        const bigNumberWidget = WidgetFixture({
          id: '2',
          title: 'Big Number Widget',
          displayType: types.DisplayType.BIG_NUMBER,
          layout: {x: 0, y: 2, w: 2, h: 1, minH: 1},
        });
        const mockDashboard = DashboardFixture([lineWidget, bigNumberWidget], {
          id: '1',
          title: 'Custom Errors',
        });
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({
            dispatch: jest.fn(),
            state: {title: 'Line Widget', displayType: types.DisplayType.BIG_NUMBER},
          });
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.click((await screen.findAllByLabelText('Widget actions'))[0]!);
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Edit Widget'})
        );
        await userEvent.click(await screen.findByText('Update Widget'));

        await waitFor(() => {
          expect(mockUpdateDashboard).toHaveBeenCalledWith(
            'org-slug',
            expect.objectContaining({
              widgets: [
                expect.objectContaining({
                  id: '1',
                  displayType: types.DisplayType.BIG_NUMBER,
                  layout: expect.objectContaining({x: 0, y: 0, h: 2, minH: 1}),
                }),
                expect.objectContaining({
                  id: '2',
                  layout: expect.objectContaining({x: 0, y: 2, h: 1, minH: 1}),
                }),
              ],
            }),
            {revisionSource: undefined}
          );
        });
      });

      it('enforces the chart minimum height when Seer turns a big number widget into a chart', async () => {
        const mockDashboard = DashboardFixture(
          [
            WidgetFixture({
              id: '1',
              title: 'Big Number Widget',
              displayType: types.DisplayType.BIG_NUMBER,
              layout: {x: 0, y: 0, w: 2, h: 1, minH: 1},
            }),
            WidgetFixture({
              id: '2',
              title: 'Line Widget',
              displayType: types.DisplayType.LINE,
              layout: {x: 0, y: 1, w: 2, h: 2, minH: 2},
            }),
          ],
          {id: '1', title: 'Custom Errors'}
        );
        const seerWidget = (
          title: string,
          display_type: types.DisplayType,
          layout: {h: number; min_h: number; w: number; x: number; y: number}
        ) => ({
          title,
          display_type,
          widget_type: types.WidgetType.ERRORS,
          interval: '1h',
          queries: [
            {
              name: '',
              conditions: '',
              fields: ['count()'],
              columns: [],
              aggregates: ['count()'],
              orderby: '',
            },
          ],
          layout,
        });
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/dashboards/generate/',
          method: 'POST',
          body: {run_id: '42'},
        });
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/dashboards/',
          method: 'POST',
          body: {},
        });
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/seer/explorer-chat/42/',
          body: {
            session: {
              run_id: 42,
              status: 'completed',
              updated_at: '2026-01-01T00:00:00Z',
              blocks: [
                {
                  id: 'block-1',
                  message: {content: 'Done', role: 'assistant'},
                  timestamp: '2026-01-01T00:00:00Z',
                  artifacts: [
                    {
                      key: 'dashboard',
                      reason: 'edited',
                      data: {
                        title: 'Custom Errors',
                        widgets: [
                          seerWidget('Big Number Widget', types.DisplayType.BAR, {
                            x: 0,
                            y: 0,
                            w: 2,
                            h: 1,
                            min_h: 1,
                          }),
                          seerWidget('Line Widget', types.DisplayType.LINE, {
                            x: 0,
                            y: 1,
                            w: 2,
                            h: 2,
                            min_h: 2,
                          }),
                        ],
                      },
                    },
                  ],
                },
              ],
            },
          },
        });
        render(
          <DashboardDetail
            initialState={DashboardState.EDIT}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.type(
          await screen.findByPlaceholderText('Ask Seer to modify this dashboard...'),
          'Make the big number a bar chart{Enter}'
        );
        await screen.findByText(/Double check your whole dashboard before saving/);
        await userEvent.click(screen.getByRole('button', {name: 'Save and Finish'}));

        await waitFor(() => {
          expect(mockUpdateDashboard).toHaveBeenCalledWith(
            'org-slug',
            expect.objectContaining({
              widgets: [
                expect.objectContaining({
                  title: 'Big Number Widget',
                  displayType: types.DisplayType.BAR,
                  layout: expect.objectContaining({x: 0, y: 0, h: 2, minH: 2}),
                }),
                expect.objectContaining({
                  title: 'Line Widget',
                  layout: expect.objectContaining({x: 0, y: 2, h: 2, minH: 2}),
                }),
              ],
            }),
            {revisionSource: 'edit-with-agent'}
          );
        });
      });

      it('allows for creating a widget in view mode', async () => {
        const mockDashboard = DashboardFixture([], {id: '1', title: 'Custom Errors'});
        jest
          .mocked(useWidgetBuilderState)
          .mockReturnValue({dispatch: jest.fn(), state: {title: 'Totally new widget'}});
        render(
          <DashboardDetail
            initialState={DashboardState.VIEW}
            dashboard={mockDashboard}
            onDashboardUpdate={jest.fn()}
          />,
          {
            organization: initialData.organization,
            ...makeDashboardRouterConfig({
              pathname: '/organizations/org-slug/dashboard/1/',
              routes: [
                DASHBOARD_ROUTE,
                DASHBOARD_WIDGET_BUILDER_ROUTE,
                DASHBOARD_NEW_WIDGET_BUILDER_ROUTE,
              ],
              query: {},
            }),
          }
        );

        await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Create Custom Widget'})
        );

        expect(await screen.findByText('Custom Widget Builder')).toBeInTheDocument();

        await userEvent.click(
          await within(screen.getByTestId('widget-slideout')).findByText('Add Widget')
        );

        // The update action is called with the new widget
        expect(mockUpdateDashboard).toHaveBeenCalledWith(
          'org-slug',
          expect.objectContaining({
            widgets: [expect.objectContaining({title: 'Totally new widget'})],
          }),
          {revisionSource: undefined}
        );
        await waitFor(() => {
          expect(toast.loading).toHaveBeenCalledWith('Saving widget');
        });
      });
    });
  });
});
