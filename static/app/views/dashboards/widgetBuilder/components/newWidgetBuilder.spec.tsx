import {Fragment} from 'react';
import {DashboardFixture} from 'sentry-fixture/dashboard';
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
import {triggerResizeObservers} from 'sentry-test/resizeObserver';

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {SeerExplorerSidebarLayout} from 'sentry/views/seerExplorer/components/sidebar/seerExplorerSidebarLayout';
import {
  LLMContextProvider,
  useLLMContext,
} from 'sentry/views/seerExplorer/contexts/llmContext';
import type {LLMContextSnapshot} from 'sentry/views/seerExplorer/contexts/llmContextTypes';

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

  afterEach(() => {
    jest.restoreAllMocks();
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

  it.each([
    {
      edge: 'right',
      paneRect: {right: 900, bottom: 800},
      builderSize: {width: 900, height: 751},
      expected: 'right: 400px',
    },
    {
      edge: 'bottom',
      paneRect: {right: 1300, bottom: 640},
      builderSize: {width: 1300, height: 591},
      expected: 'bottom: 160px',
    },
  ])(
    "ends with its backdrop at the content pane's $edge edge with the preview beside the form when the pane has room for it",
    async ({paneRect, builderSize, expected}) => {
      jest.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(1300);
      jest.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(800);

      render(
        <SeerExplorerSidebarLayout>
          <WidgetBuilderV2
            isOpen
            onClose={onCloseMock}
            dashboard={DashboardFixture([])}
            dashboardFilters={{}}
            onSave={onSaveMock}
            openWidgetTemplates={false}
            setOpenWidgetTemplates={jest.fn()}
          />
        </SeerExplorerSidebarLayout>,
        {
          organization: OrganizationFixture({
            features: ['open-membership', 'visibility-explore-view', 'seer-explorer'],
            openMembership: true,
          }),
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/dashboard/1/',
              query: {project: '-1'},
            },
          },
        }
      );

      const widgetBuilderContainer = await screen.findByTestId(
        'widget-builder-container'
      );
      const contentPane = document.querySelector(
        '[data-seer-explorer-component="content-pane"]'
      )!;
      jest
        .spyOn(contentPane, 'getBoundingClientRect')
        .mockReturnValue(
          DOMRect.fromRect({width: paneRect.right, height: paneRect.bottom})
        );
      jest
        .spyOn(widgetBuilderContainer, 'clientWidth', 'get')
        .mockReturnValue(builderSize.width);
      jest
        .spyOn(widgetBuilderContainer, 'clientHeight', 'get')
        .mockReturnValue(builderSize.height);
      act(triggerResizeObservers);

      await waitFor(() => {
        expect(screen.getByTestId('widget-builder-area')).toHaveStyle(expected);
      });
      expect(await screen.findByPlaceholderText('Name')).toBeInTheDocument();
      expect(screen.getByLabelText('Draggable Preview')).toBeInTheDocument();
      expect(
        within(screen.getByTestId('widget-slideout')).queryByLabelText(
          'Draggable Preview'
        )
      ).not.toBeInTheDocument();
    }
  );

  it('ends at the content pane when the window resizes without resizing the pane', async () => {
    const clientWidth = jest
      .spyOn(document.documentElement, 'clientWidth', 'get')
      .mockReturnValue(1300);
    jest.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(800);

    render(
      <SeerExplorerSidebarLayout>
        <WidgetBuilderV2
          isOpen
          onClose={onCloseMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          onSave={onSaveMock}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </SeerExplorerSidebarLayout>,
      {
        organization: OrganizationFixture({
          features: ['open-membership', 'visibility-explore-view', 'seer-explorer'],
          openMembership: true,
        }),
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    const widgetBuilderArea = await screen.findByTestId('widget-builder-area');
    jest
      .spyOn(
        document.querySelector('[data-seer-explorer-component="content-pane"]')!,
        'getBoundingClientRect'
      )
      .mockReturnValue(DOMRect.fromRect({width: 900, height: 800}));
    clientWidth.mockReturnValue(1400);
    act(() => {
      window.dispatchEvent(new Event('resize'));
    });

    await waitFor(() => {
      expect(widgetBuilderArea).toHaveStyle('right: 500px');
    });
  });

  it('ends at the content pane when the screen is small', async () => {
    jest.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(1300);
    jest.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(800);
    jest
      .spyOn(window, 'matchMedia')
      .mockImplementation(query => ({
        matches: query.includes('max-width'),
        media: query,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        dispatchEvent: jest.fn(),
      }));

    render(
      <SeerExplorerSidebarLayout>
        <WidgetBuilderV2
          isOpen
          onClose={onCloseMock}
          dashboard={DashboardFixture([])}
          dashboardFilters={{}}
          onSave={onSaveMock}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </SeerExplorerSidebarLayout>,
      {
        organization: OrganizationFixture({
          features: ['open-membership', 'visibility-explore-view', 'seer-explorer'],
          openMembership: true,
        }),
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    const widgetBuilderArea = await screen.findByTestId('widget-builder-area');
    jest
      .spyOn(
        document.querySelector('[data-seer-explorer-component="content-pane"]')!,
        'getBoundingClientRect'
      )
      .mockReturnValue(DOMRect.fromRect({width: 900, height: 640}));
    act(triggerResizeObservers);

    await waitFor(() => {
      expect(widgetBuilderArea).toHaveStyle('right: 400px; bottom: 160px');
    });
  });

  it('ends at the content pane when the navigation resizes without resizing the pane', async () => {
    jest.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(1300);
    jest.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(800);

    render(
      <Fragment>
        <div data-navigation-component="navigation-layout" />
        <SeerExplorerSidebarLayout>
          <WidgetBuilderV2
            isOpen
            onClose={onCloseMock}
            dashboard={DashboardFixture([])}
            dashboardFilters={{}}
            onSave={onSaveMock}
            openWidgetTemplates={false}
            setOpenWidgetTemplates={jest.fn()}
          />
        </SeerExplorerSidebarLayout>
      </Fragment>,
      {
        organization: OrganizationFixture({
          features: ['open-membership', 'visibility-explore-view', 'seer-explorer'],
          openMembership: true,
        }),
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {project: '-1'},
          },
        },
      }
    );

    const widgetBuilderArea = await screen.findByTestId('widget-builder-area');
    const getPaneRect = jest
      .spyOn(
        document.querySelector('[data-seer-explorer-component="content-pane"]')!,
        'getBoundingClientRect'
      )
      .mockReturnValue(DOMRect.fromRect({width: 900, height: 800}));
    act(triggerResizeObservers);
    getPaneRect.mockReturnValue(DOMRect.fromRect({x: -190, width: 900, height: 800}));
    act(() =>
      triggerResizeObservers(
        document.querySelector('[data-navigation-component="navigation-layout"]')!
      )
    );

    await waitFor(() => {
      expect(widgetBuilderArea).toHaveStyle('right: 590px');
    });
  });

  it.each([
    {
      dimension: 'narrow',
      paneRect: {right: 900, bottom: 800},
      builderSize: {width: 600, height: 751},
    },
    {
      dimension: 'short',
      paneRect: {right: 1300, bottom: 440},
      builderSize: {width: 1026, height: 391},
    },
  ])(
    'shows the preview inside the form when the space beside Seer is too $dimension for a preview column',
    async ({paneRect, builderSize}) => {
      jest.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(1300);
      jest.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(800);

      render(
        <SeerExplorerSidebarLayout>
          <WidgetBuilderV2
            isOpen
            onClose={onCloseMock}
            dashboard={DashboardFixture([])}
            dashboardFilters={{}}
            onSave={onSaveMock}
            openWidgetTemplates={false}
            setOpenWidgetTemplates={jest.fn()}
          />
        </SeerExplorerSidebarLayout>,
        {
          organization: OrganizationFixture({
            features: ['open-membership', 'visibility-explore-view', 'seer-explorer'],
            openMembership: true,
          }),
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/dashboard/1/',
              query: {project: '-1'},
            },
          },
        }
      );

      const widgetBuilderContainer = await screen.findByTestId(
        'widget-builder-container'
      );
      jest
        .spyOn(
          document.querySelector('[data-seer-explorer-component="content-pane"]')!,
          'getBoundingClientRect'
        )
        .mockReturnValue(
          DOMRect.fromRect({width: paneRect.right, height: paneRect.bottom})
        );
      jest
        .spyOn(widgetBuilderContainer, 'clientWidth', 'get')
        .mockReturnValue(builderSize.width);
      jest
        .spyOn(widgetBuilderContainer, 'clientHeight', 'get')
        .mockReturnValue(builderSize.height);
      act(triggerResizeObservers);

      expect(
        await within(screen.getByTestId('widget-slideout')).findByLabelText(
          'Draggable Preview'
        )
      ).toBeInTheDocument();
      expect(screen.getAllByLabelText('Draggable Preview')).toHaveLength(1);
    }
  );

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
