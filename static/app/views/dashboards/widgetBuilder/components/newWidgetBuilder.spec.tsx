import {DashboardFixture} from 'sentry-fixture/dashboard';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {
  LLMContextProvider,
  useLLMContext,
} from 'sentry/views/seerExplorer/contexts/llmContext';
import type {LLMContextSnapshot} from 'sentry/views/seerExplorer/contexts/llmContextTypes';
import {
  SeerExplorerContext,
  type SeerExplorerContextValue,
} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {WidgetBuilderV2} from './newWidgetBuilder';

const organization = OrganizationFixture({
  features: ['open-membership', 'visibility-explore-view'],
});

const projects = [
  ProjectFixture({id: '1', slug: 'project-1', isMember: true}),
  ProjectFixture({id: '2', slug: 'project-2', isMember: true}),
  ProjectFixture({id: '3', slug: 'project-3', isMember: false}),
];

describe('NewWidgetBuilder', () => {
  const onCloseMock = jest.fn();
  const onSaveMock = jest.fn();

  beforeEach(() => {
    OrganizationStore.init();

    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {start: null, end: null, period: '14d', utc: null},
    });

    OrganizationStore.onUpdate(organization, {replace: true});
    ProjectsStore.loadInitialData(projects);

    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});

    MockApiClient.addMockResponse({url: '/organizations/org-slug/tags/', body: []});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboard/1/',
      body: [],
    });

    MockApiClient.addMockResponse({url: '/organizations/org-slug/issues/', body: []});

    MockApiClient.addMockResponse({url: '/organizations/org-slug/events/', body: []});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/stats/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/measurements-meta/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });
  });

  it('renders', async () => {
    render(
      <PageFiltersContainer skipLoadLastUsed skipInitializeUrlParams disablePersistence>
        <WidgetBuilderV2
          isOpen
          onClose={onCloseMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          onSave={onSaveMock}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </PageFiltersContainer>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    expect(await screen.findByText('Custom Widget Builder')).toBeInTheDocument();

    expect(await screen.findByLabelText('Close Widget Builder')).toBeInTheDocument();

    expect(await screen.findByRole('button', {name: 'All Projects'})).toBeInTheDocument();
    expect(await screen.findByRole('button', {name: 'All Envs'})).toBeInTheDocument();
    expect(await screen.findByRole('button', {name: '14D'})).toBeInTheDocument();
    expect(await screen.findByRole('button', {name: 'All Releases'})).toBeInTheDocument();

    expect(await screen.findByPlaceholderText('Name')).toBeInTheDocument();
    expect(await screen.findByText('+ Add Description')).toBeInTheDocument();

    expect(await screen.findByRole('button', {name: 'Errors'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Errors'}));
    expect(await screen.findByRole('option', {name: 'Errors'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Spans'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Issues'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Releases'})).toBeInTheDocument();

    expect(screen.getByText('Table')).toBeInTheDocument();

    expect(screen.getByText('Filter')).toBeInTheDocument();
    expect(screen.getByLabelText('Create a search query')).toBeInTheDocument();

    // Test sort by selector for table display type
    expect(screen.getByText('Sort by')).toBeInTheDocument();
    expect(screen.getByText('High to low')).toBeInTheDocument();
    expect(screen.getByText('Select a column\u{2026}')).toBeInTheDocument();

    expect(await screen.findByPlaceholderText('Name')).toBeInTheDocument();
    expect(await screen.findByTestId('add-description')).toBeInTheDocument();

    expect(screen.getByLabelText('Widget panel')).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.queryByText('Group by')).not.toBeInTheDocument();
    });
  });

  it('render the filter alias field and add filter button on chart widgets', async () => {
    render(
      <WidgetBuilderV2
        isOpen
        onClose={onCloseMock}
        dashboard={DashboardFixture([])}
        dashboardFilters={{}}
        onSave={onSaveMock}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {
              project: '-1',
              displayType: 'line',
              dataset: 'error-events',
              yAxis: ['count_unique(user)'],
              sort: ['-count_unique(user)'],
              query: ['is:unresolved'],
            },
          },
        },
      }
    );

    // see if alias field and add button are there
    expect(screen.getByPlaceholderText('Legend Alias')).toBeInTheDocument();
    expect(screen.getByText('+ Add Filter')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByLabelText('Remove this filter')).not.toBeInTheDocument();
    });
    // add a field and see if delete buttons are there
    await userEvent.click(screen.getByText('+ Add Filter'));
    expect(await screen.findAllByLabelText('Remove this filter')).toHaveLength(2);
  });

  it('does not render the filter alias field and add filter button on other widgets', async () => {
    render(
      <WidgetBuilderV2
        isOpen
        onClose={onCloseMock}
        dashboard={DashboardFixture([])}
        dashboardFilters={{}}
        onSave={onSaveMock}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    // see if alias field and add button are not there
    await waitFor(() => {
      expect(screen.queryByPlaceholderText('Legend Alias')).not.toBeInTheDocument();
    });
    expect(screen.queryByText('+ Add Filter')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Remove this filter')).not.toBeInTheDocument();
  });

  it('renders the group by field on chart widgets', async () => {
    render(
      <WidgetBuilderV2
        isOpen
        onClose={onCloseMock}
        dashboard={DashboardFixture([])}
        dashboardFilters={{}}
        onSave={onSaveMock}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {
              project: '-1',
              displayType: 'line',
              dataset: 'error-events',
              yAxis: ['count_unique(user)'],
              sort: ['-count_unique(user)'],
              query: [''],
            },
          },
        },
      }
    );

    expect(await screen.findByText('Group by')).toBeInTheDocument();
    expect(await screen.findByText('Select group')).toBeInTheDocument();
    expect(await screen.findByText('+ Add Group')).toBeInTheDocument();
  });

  it('renders empty widget preview when no widget selected from templates', async () => {
    render(
      <WidgetBuilderV2
        isOpen
        onClose={onCloseMock}
        dashboard={DashboardFixture([])}
        dashboardFilters={{}}
        onSave={onSaveMock}
        openWidgetTemplates
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    expect(await screen.findByText('Widget Library')).toBeInTheDocument();

    expect(await screen.findByText('Select a widget to preview')).toBeInTheDocument();
  });

  it('populates LLM context with builder state', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextCapture />
        <WidgetBuilderV2
          isOpen
          onClose={onCloseMock}
          onSave={onSaveMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </LLMContextProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/widget-builder/widget/new/',
            query: {
              displayType: DisplayType.LINE,
              dataset: WidgetType.ERRORS,
              title: 'My Widget',
              yAxis: 'count()',
              field: 'browser.name',
              query: 'browser.name:Firefox',
            },
          },
        },
      }
    );

    await waitFor(() => {
      const node = getSnapshot().nodes.find(n => n.nodeType === 'widget-builder');
      expect(node).toBeDefined();
    });

    const node = getSnapshot().nodes.find(n => n.nodeType === 'widget-builder')!;
    const data = node.data as Record<string, unknown>;
    expect(data.mode).toBe('creating');
    expect(data.title).toBe('My Widget');
    expect(data.dataset).toBe(WidgetType.ERRORS);
    expect(data.displayType).toBe(DisplayType.LINE);
    expect(data.visualize).toEqual(['count()']);
    expect(data.fields).toEqual(['browser.name']);
    expect(data.query).toEqual(['browser.name:Firefox']);
    expect(node.priority).toBe(1);
    expect(data.dashboardTitle).toBe('Dashboard');
    expect(data.dashboardWidgetCount).toBe(0);
    expect(data.dashboardFilters).toEqual([]);
  });

  it('hides the Seer Explorer sidebar while the builder is open', async () => {
    const releaseSidebar = jest.fn();
    const seerExplorer: SeerExplorerContextValue = {
      autoOpenSeerExplorer: jest.fn(),
      closeSeerExplorer: jest.fn(),
      hideSidebar: jest.fn(),
      isOpen: true,
      isSidebarSuppressed: false,
      openChatPrompt: jest.fn(),
      openSeerExplorer: jest.fn(),
      sessionState: 'inactive',
      sidebarContainerRef: {current: null},
      setSidebarPosition: jest.fn(),
      sidebarAppendInitialQuery: false,
      sidebarAutoFocus: true,
      sidebarInitialQuery: undefined,
      sidebarKey: 0,
      sidebarPosition: 'auto',
      suppressSidebar: jest.fn(() => releaseSidebar),
      toggleSeerExplorer: jest.fn(),
      unreadCount: 0,
    };
    const builder = (isOpen: boolean) => (
      <SeerExplorerContext.Provider value={seerExplorer}>
        <WidgetBuilderV2
          isOpen={isOpen}
          onClose={onCloseMock}
          onSave={onSaveMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </SeerExplorerContext.Provider>
    );

    const {rerender} = render(builder(true), {organization});
    expect(await screen.findByPlaceholderText('Name')).toBeInTheDocument();
    rerender(builder(false));

    await waitFor(() =>
      expect(screen.queryByPlaceholderText('Name')).not.toBeInTheDocument()
    );
    expect(seerExplorer.suppressSidebar).toHaveBeenCalledTimes(1);
    expect(releaseSidebar).toHaveBeenCalledTimes(1);
  });

  it('does not register LLM context when the builder is closed', () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextCapture />
        <WidgetBuilderV2
          isOpen={false}
          onClose={onCloseMock}
          onSave={onSaveMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </LLMContextProvider>
    );

    const node = getSnapshot().nodes.find(n => n.nodeType === 'widget-builder');
    expect(node).toBeUndefined();
  });
});

function makeContextCapture() {
  const ref: {current: (() => LLMContextSnapshot) | null} = {current: null};
  function ContextCapture() {
    const {getLLMContext} = useLLMContext();
    ref.current = getLLMContext;
    return null;
  }
  return {
    ContextCapture,
    getSnapshot: () => {
      if (!ref.current) {
        throw new Error('ContextCapture not mounted');
      }
      return ref.current();
    },
  };
}
