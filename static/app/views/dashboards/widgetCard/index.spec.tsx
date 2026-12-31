import {DashboardFixture} from 'sentry-fixture/dashboard';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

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

import * as modal from 'sentry/actionCreators/modal';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {FieldKind} from 'sentry/utils/fields';
import {SavedDashboardQueryPriorityProvider} from 'sentry/views/dashboards/hooks/useDashboardQueryPriority';
import type {DashboardFilters, Widget} from 'sentry/views/dashboards/types';
import {
  DashboardFilterKeys,
  DisplayType,
  WidgetType,
} from 'sentry/views/dashboards/types';
import WidgetCard from 'sentry/views/dashboards/widgetCard';
import {WidgetLegendSelectionState} from 'sentry/views/dashboards/widgetLegendSelectionState';
import {TableWidgetVisualization} from 'sentry/views/dashboards/widgets/tableWidget/tableWidgetVisualization';

import {ReleaseWidgetQueries} from './releaseWidgetQueries';

jest.mock('sentry/views/dashboards/widgets/tableWidget/tableWidgetVisualization', () => ({
  TableWidgetVisualization: jest.fn(() => <div />),
}));
jest.mock('sentry/views/dashboards/widgetCard/releaseWidgetQueries');

describe('Dashboards > WidgetCard', () => {
  const {organization} = initializeOrg({
    organization: OrganizationFixture({features: ['discover-basic']}),
  });

  const renderWithProviders = (component: React.ReactElement, features: string[] = []) =>
    render(component, {
      organization: {...organization, features: [...organization.features, ...features]},
      initialRouterConfig: {
        route: '/organizations/:orgId/dashboard/:dashboardId/',
        location: {pathname: '/organizations/org-slug/dashboard/42/'},
      },
    });

  const multipleQueryWidget: Widget = {
    title: 'Errors',
    description: 'Valid widget description',
    interval: '5m',
    displayType: DisplayType.LINE,
    widgetType: WidgetType.ERRORS,
    queries: [
      {
        conditions: 'event.type:error',
        fields: ['count()', 'failure_count()'],
        aggregates: ['count()', 'failure_count()'],
        columns: [],
        name: 'errors',
        orderby: '',
      },
      {
        conditions: 'event.type:default',
        fields: ['count()', 'failure_count()'],
        aggregates: ['count()', 'failure_count()'],
        columns: [],
        name: 'default',
        orderby: '',
      },
    ],
  };

  const transactionQueryWidget: Widget = {
    title: 'Transactions',
    description: 'Valid widget description',
    interval: '5m',
    displayType: DisplayType.LINE,
    widgetType: WidgetType.TRANSACTIONS,
    queries: [
      {
        conditions: 'event.type:transaction',
        fields: ['count()', 'failure_count()'],
        aggregates: ['count()', 'failure_count()'],
        columns: [],
        name: 'transactions',
        orderby: '',
      },
      {
        conditions: '',
        fields: ['count()', 'failure_count()'],
        aggregates: ['count()', 'failure_count()'],
        columns: [],
        name: 'default',
        orderby: '',
      },
    ],
    exploreUrls: [
      '/organizations/org-slug/explore/traces/results1',
      '/organizations/org-slug/explore/traces/results2',
    ],
  };
  const selection = {
    projects: [1],
    environments: ['prod'],
    datetime: {period: '14d', start: null, end: null, utc: false},
  };

  let eventsMock: jest.Mock;

  const widgetLegendState = new WidgetLegendSelectionState({
    location: LocationFixture(),
    dashboard: DashboardFixture([multipleQueryWidget]),
    organization,
    navigate: jest.fn(),
  });

  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState(selection);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {meta: {}},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {meta: {}},
    });
    eventsMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {meta: {fields: {title: 'string'}}, data: [{title: 'title'}]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/stats/',
      body: [],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders with Open in Explore button and opens the Query Selector Modal when clicked', async () => {
    renderWithProviders(
      <WidgetCard
        widget={multipleQueryWidget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Open in Explore'}));
    renderGlobalModal();

    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getAllByRole('button', {name: 'Open in Explore'})).toHaveLength(
      multipleQueryWidget.queries.length
    );
  });

  it('renders with Open in Explore button', async () => {
    renderWithProviders(
      <WidgetCard
        widget={{...multipleQueryWidget, queries: [multipleQueryWidget.queries[0]!]}}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?environment=prod&field=count%28%29&field=failure_count%28%29&name=Errors&project=1&query=event.type%3Aerror&queryDataset=error-events&statsPeriod=14d&yAxis=count%28%29&yAxis=failure_count%28%29'
    );
  });

  it('renders widget description in dashboard', async () => {
    renderWithProviders(
      <WidgetCard
        widget={multipleQueryWidget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.hover(await screen.findByLabelText('Widget description'));
    expect(await screen.findByText('Valid widget description')).toBeInTheDocument();
  });

  it('renders Open in Explore button with prepended fields pulled from equations', async () => {
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          queries: [
            {
              ...multipleQueryWidget.queries[0]!,
              fields: [
                'equation|(count() + failure_count()) / count_if(transaction.duration,equals,300)',
              ],
              columns: [],
              aggregates: [
                'equation|(count() + failure_count()) / count_if(transaction.duration,equals,300)',
              ],
            },
          ],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?environment=prod&field=count_if%28transaction.duration%2Cequals%2C300%29&field=failure_count%28%29&field=count%28%29&field=equation%7C%28count%28%29%20%2B%20failure_count%28%29%29%20%2F%20count_if%28transaction.duration%2Cequals%2C300%29&name=Errors&project=1&query=event.type%3Aerror&queryDataset=error-events&statsPeriod=14d&yAxis=equation%7C%28count%28%29%20%2B%20failure_count%28%29%29%20%2F%20count_if%28transaction.duration%2Cequals%2C300%29'
    );
  });

  it('renders button to open Explore with Top N', async () => {
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TOP_N,
          queries: [
            {
              ...multipleQueryWidget.queries[0]!,
              fields: ['transaction', 'count()'],
              columns: ['transaction'],
              aggregates: ['count()'],
            },
          ],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    // TOP_N is converted to AREA, so the discover URL no longer has display=top5
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?environment=prod&field=transaction&field=count%28%29&name=Errors&project=1&query=event.type%3Aerror&queryDataset=error-events&statsPeriod=14d&yAxis=count%28%29'
    );
  });

  it('allows Open in Explore when the widget contains custom measurements', async () => {
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.LINE,
          queries: [
            {
              ...multipleQueryWidget.queries[0]!,
              conditions: '',
              fields: [],
              columns: [],
              aggregates: ['p99(measurements.custom.measurement)'],
            },
          ],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?environment=prod&field=p99%28measurements.custom.measurement%29&name=Errors&project=1&query=&queryDataset=error-events&statsPeriod=14d&yAxis=p99%28measurements.custom.measurement%29'
    );
  });

  it('calls onDuplicate when Duplicate Widget is clicked', async () => {
    const mock = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={mock}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Duplicate Widget'}));
    expect(mock).toHaveBeenCalledTimes(1);
  });

  it('reports the selected context menu item and still runs its action', async () => {
    const onDuplicate = jest.fn();
    const onContextMenuAction = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={onDuplicate}
        onContextMenuAction={onContextMenuAction}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Duplicate Widget'}));
    expect(onContextMenuAction).toHaveBeenCalledWith('duplicate-widget');
    expect(onDuplicate).toHaveBeenCalledTimes(1);
  });

  it('does not add duplicate widgets if max widget is reached', async () => {
    const mock = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={mock}
        showContextMenu
        widgetLegendState={widgetLegendState}
        widgetLimitReached
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Duplicate Widget'}));
    expect(mock).toHaveBeenCalledTimes(0);
  });

  it('calls onEdit when Edit Widget is clicked', async () => {
    const mock = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={mock}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Edit Widget'}));
    expect(mock).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['Edit Widget', 'Widgets on Sentry Built dashboards cannot be edited.'],
    ['Duplicate Widget', 'Widgets on Sentry Built dashboards cannot be duplicated.'],
    ['Delete Widget', 'Widgets on Sentry Built dashboards cannot be deleted.'],
  ])('explains why %s is disabled on Sentry Built dashboards', async (name, message) => {
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        hasEditAccess={false}
        isPrebuiltDashboard
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    const action = screen.getByRole('menuitemradio', {name});
    expect(action).toHaveAttribute('aria-disabled', 'true');
    await userEvent.hover(action);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it('renders delete widget option', async () => {
    const mock = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.AREA,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={mock}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await userEvent.click(await screen.findByLabelText('Widget actions'));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Delete Widget'}));
    // Confirm Modal
    renderGlobalModal();
    await screen.findByRole('dialog');

    await userEvent.click(screen.getByTestId('confirm-button'));

    expect(mock).toHaveBeenCalled();
  });

  it('calls events with a limit of 20 items', async () => {
    const mock = jest.fn();

    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TABLE,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={mock}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        tableItemLimit={20}
        widgetLegendState={widgetLegendState}
      />
    );

    await waitFor(() => {
      expect(eventsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({query: expect.objectContaining({per_page: 20})})
      );
    });
  });

  it('calls events with a default limit of 5 items', async () => {
    const mock = jest.fn();
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TABLE,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={mock}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    await waitFor(() => {
      expect(eventsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({query: expect.objectContaining({per_page: 5})})
      );
    });
  });

  it('uses the selection prop when page filters differ', async () => {
    PageFiltersStore.onInitializeUrlState({
      projects: [2],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: false},
    });

    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TABLE,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );
    await userEvent.click(await screen.findByLabelText('Widget actions'));

    await waitFor(() => {
      expect(eventsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({statsPeriod: '14d', project: '1'}),
        })
      );
    });
    expect(eventsMock).not.toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({query: expect.objectContaining({project: '2'})})
    );
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?environment=prod&field=count%28%29&field=failure_count%28%29&name=Errors&project=1&query=event.type%3Aerror&queryDataset=error-events&statsPeriod=14d&yAxis=count%28%29&yAxis=failure_count%28%29'
    );
  });

  it('uses the page filter selection when no selection prop is passed', async () => {
    PageFiltersStore.onInitializeUrlState({
      projects: [2],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: false},
    });

    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TABLE,
          queries: [{...multipleQueryWidget.queries[0]!, fields: ['count()']}],
        }}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );
    await userEvent.click(await screen.findByLabelText('Widget actions'));

    await waitFor(() => {
      expect(eventsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({statsPeriod: '7d', project: '2'}),
        })
      );
    });
    expect(screen.getByRole('menuitemradio', {name: 'Open in Explore'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/errors/results/?field=count%28%29&field=failure_count%28%29&name=Errors&project=2&query=event.type%3Aerror&queryDataset=error-events&statsPeriod=7d&yAxis=count%28%29&yAxis=failure_count%28%29'
    );
  });

  it('has sticky table headers and scroll', async () => {
    const tableWidget: Widget = {
      title: 'Table Widget',
      interval: '5m',
      displayType: DisplayType.TABLE,
      widgetType: WidgetType.TRANSACTIONS,
      queries: [
        {
          conditions: '',
          fields: ['transaction', 'count()'],
          columns: ['transaction'],
          aggregates: ['count()'],
          name: 'Table',
          orderby: '',
        },
      ],
    };

    renderWithProviders(
      <WidgetCard
        widget={tableWidget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        tableItemLimit={20}
        widgetLegendState={widgetLegendState}
      />
    );

    await waitFor(() => expect(eventsMock).toHaveBeenCalled());

    await waitFor(() =>
      expect(TableWidgetVisualization).toHaveBeenCalledWith(
        expect.objectContaining({scrollable: true}),
        undefined
      )
    );
  });

  it('calls release queries', () => {
    const widget: Widget = {
      title: 'Release Widget',
      interval: '5m',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.RELEASE,
      queries: [
        {
          conditions: '',
          fields: ['count()'],
          columns: [],
          aggregates: ['count()'],
          name: '',
          orderby: '',
        },
      ],
    };
    renderWithProviders(
      <WidgetCard
        widget={widget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        tableItemLimit={20}
        widgetLegendState={widgetLegendState}
      />
    );

    expect(ReleaseWidgetQueries).toHaveBeenCalledTimes(1);
  });

  it.each([
    [DisplayType.LINE, 'event.type'],
    [DisplayType.TABLE, '-count()'],
  ] as const)('opens an unsaved %s widget', async (displayType, expectedSort) => {
    const widget: Widget = {
      title: 'Widget',
      interval: '5m',
      displayType,
      widgetType: WidgetType.ERRORS,
      queries: [
        {
          conditions: '',
          fields: ['count()'],
          columns: [],
          aggregates: ['count()'],
          name: '',
          orderby: '-count()',
        },
      ],
    };
    const dashboard = DashboardFixture([widget]);

    const {router} = render(
      <WidgetCard
        widget={widget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        index="10"
        isPreview
        widgetLegendState={widgetLegendState}
      />,
      {
        organization,
        initialRouterConfig: {
          route: '/organizations/:orgId/dashboard/:dashboardId/',
          location: {
            pathname: '/organizations/org-slug/dashboard/42/',
            query: {project: ['1', '2'], sort: 'event.type'},
            state: {dashboard},
          },
        },
      }
    );

    await userEvent.click(await screen.findByLabelText('Open Full-Screen View'));
    expect(router.location.pathname).toBe(
      '/organizations/org-slug/dashboard/42/widget/10/'
    );
    expect(router.location.query).toEqual({project: ['1', '2'], sort: expectedSort});
    expect(router.location.state).toBeNull();

    router.navigate(-1);
    expect(router.location.state).toEqual({dashboard});
  });

  it('removes only widget viewer params when the viewer modal closes without a dashboard', async () => {
    const openWidgetViewerModal = jest
      .spyOn(modal, 'openWidgetViewerModal')
      .mockResolvedValue();
    const onNuqsUrlUpdate = jest.fn();
    const {router} = render(
      <WidgetCard
        widget={multipleQueryWidget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />,
      {
        organization,
        onNuqsUrlUpdate,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboards/new/',
            query: {project: '1', sort: '-count()', cursor: '0:10:0', viewerStart: 'x'},
          },
        },
      }
    );

    await userEvent.click(await screen.findByLabelText('Open Full-Screen View'));
    act(() => openWidgetViewerModal.mock.calls[0]![0].onClose!());

    await waitFor(() => expect(router.location.query).toEqual({project: '1'}));
    expect(onNuqsUrlUpdate).toHaveBeenLastCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'replace'})})
    );
  });

  it('does not render description for text display type widgets', async () => {
    renderWithProviders(
      <WidgetCard
        widget={{
          ...multipleQueryWidget,
          displayType: DisplayType.TEXT,
          description: 'Valid widget description',
        }}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        widgetLegendState={widgetLegendState}
      />
    );

    // Wait for the widget to render by checking for the actions button
    await screen.findByLabelText('Widget actions');
    expect(screen.queryByLabelText('Widget description')).not.toBeInTheDocument();
  });

  it('displays the transaction deprecation warning and explore links for transaction widgets', async () => {
    renderWithProviders(
      <WidgetCard
        widget={transactionQueryWidget}
        selection={selection}
        onDelete={() => {}}
        onEdit={() => {}}
        onDuplicate={() => {}}
        showContextMenu
        widgetLimitReached={false}
        isPreview
        widgetLegendState={widgetLegendState}
      />,
      ['performance-transaction-deprecation-banner']
    );

    expect(await screen.findByLabelText('Widget warnings')).toBeInTheDocument();
  });

  describe('Open in Explore visibility', () => {
    const spansWidget: Widget = {
      title: 'Cache Miss Rate',
      description: '',
      interval: '5m',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          conditions: 'span.op:[cache.get,cache.get_item]',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          name: '',
          orderby: '',
        },
      ],
    };

    it('does not show Open in Explore for spans widget without visibility-explore-view', async () => {
      renderWithProviders(
        <WidgetCard
          widget={spansWidget}
          selection={selection}
          onDelete={() => {}}
          onEdit={() => {}}
          onDuplicate={() => {}}
          showContextMenu
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
        />
      );

      await userEvent.click(await screen.findByLabelText('Widget actions'));
      expect(screen.queryByText('Open in Explore')).not.toBeInTheDocument();
    });

    it('links multi-query metrics widgets to the metrics explorer', async () => {
      renderWithProviders(
        <WidgetCard
          widget={{
            ...spansWidget,
            widgetType: WidgetType.TRACEMETRICS,
            queries: ['http.status_code:200', 'http.status_code:500'].map(conditions => ({
              fields: [],
              aggregates: ['avg(value,duration,d,none)'],
              columns: [],
              conditions,
              name: '',
              orderby: '',
            })),
          }}
          selection={selection}
          onDelete={() => {}}
          onEdit={() => {}}
          onDuplicate={() => {}}
          showContextMenu
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
        />
      );

      await userEvent.click(await screen.findByLabelText('Widget actions'));
      const link = screen.getByRole('menuitemradio', {name: 'Open in Explore'});
      const url = new URL(link.getAttribute('href')!, 'https://example.com');
      expect(url.pathname).toBe('/organizations/org-slug/explore/metrics/');
      expect(
        url.searchParams.getAll('metric').map(metric => JSON.parse(metric).query)
      ).toEqual(['http.status_code:200', 'http.status_code:500']);
    });

    it.each([WidgetType.SPANS, WidgetType.LOGS])(
      'disables Open in Explore for multi-query %s widgets',
      async widgetType => {
        renderWithProviders(
          <WidgetCard
            widget={{
              ...spansWidget,
              widgetType,
              queries: [
                ...spansWidget.queries,
                {...spansWidget.queries[0]!, conditions: 'span.op:db'},
              ],
            }}
            selection={selection}
            onDelete={() => {}}
            onEdit={() => {}}
            onDuplicate={() => {}}
            showContextMenu
            widgetLimitReached={false}
            widgetLegendState={widgetLegendState}
          />,
          ['visibility-explore-view']
        );

        await userEvent.click(await screen.findByLabelText('Widget actions'));
        const action = screen.getByRole('menuitemradio', {name: 'Open in Explore'});
        expect(action).toHaveAttribute('aria-disabled', 'true');
        expect(action).not.toHaveAttribute('href');
        await userEvent.hover(action);
        expect(
          await screen.findByText(
            'Explore does not support multiple queries for this dataset'
          )
        ).toBeInTheDocument();
      }
    );

    it('shows Open in Explore for spans widget with visibility-explore-view', async () => {
      renderWithProviders(
        <WidgetCard
          widget={spansWidget}
          selection={selection}
          onDelete={() => {}}
          onEdit={() => {}}
          onDuplicate={() => {}}
          showContextMenu
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
        />,
        ['visibility-explore-view']
      );

      await userEvent.click(await screen.findByLabelText('Widget actions'));
      expect(screen.getByText('Open in Explore')).toBeInTheDocument();
    });

    it('keeps the dashboard query speed on the Open in Explore link', async () => {
      renderWithProviders(
        <SavedDashboardQueryPriorityProvider priority="faster">
          <WidgetCard
            widget={spansWidget}
            selection={selection}
            onDelete={() => {}}
            onEdit={() => {}}
            onDuplicate={() => {}}
            showContextMenu
            widgetLimitReached={false}
            widgetLegendState={widgetLegendState}
          />
        </SavedDashboardQueryPriorityProvider>,
        ['visibility-explore-view', 'low-priority-queries']
      );

      await userEvent.click(await screen.findByLabelText('Widget actions'));
      const link = screen.getByRole('menuitemradio', {name: 'Open in Explore'});
      const url = new URL(link.getAttribute('href')!, 'https://example.com');
      expect(url.pathname).toBe('/organizations/org-slug/explore/traces/');
      expect(url.searchParams.get('queryPriority')).toBe('faster');
    });
  });

  describe('conflicting filter warning', () => {
    const spanWidget: Widget = {
      title: 'Span Operations',
      description: '',
      interval: '5m',
      displayType: DisplayType.TABLE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          conditions: 'span.op:[http.client,db]',
          fields: ['span.op', 'count()'],
          aggregates: ['count()'],
          columns: ['span.op'],
          name: '',
          orderby: '',
        },
      ],
    };

    function renderWithDashboardFilters(
      dashboardFilters: DashboardFilters,
      widget: Widget = spanWidget
    ) {
      renderWithProviders(
        <WidgetCard
          widget={widget}
          selection={selection}
          onDelete={() => {}}
          onEdit={() => {}}
          onDuplicate={() => {}}
          showContextMenu
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
          dashboardFilters={dashboardFilters}
        />
      );
    }

    it('does not show conflict warning when global filter has empty value', async () => {
      renderWithDashboardFilters({
        [DashboardFilterKeys.GLOBAL_FILTER]: [
          {
            dataset: WidgetType.SPANS,
            tag: {key: 'span.op', name: 'span.op', kind: FieldKind.TAG},
            value: '',
          },
        ],
      });

      await screen.findByLabelText('Widget actions');
      expect(screen.queryByLabelText('Widget warnings')).not.toBeInTheDocument();
    });

    it('shows conflict warning when the global filter value cannot match the widget condition', async () => {
      renderWithDashboardFilters({
        [DashboardFilterKeys.GLOBAL_FILTER]: [
          {
            dataset: WidgetType.SPANS,
            tag: {key: 'span.op', name: 'span.op', kind: FieldKind.TAG},
            value: 'span.op:grpc.client',
          },
        ],
      });

      expect(await screen.findByLabelText('Widget warnings')).toBeInTheDocument();
    });

    it('does not show conflict warning when the global filter narrows the widget condition', async () => {
      // The widget allows http.client and db; the global filter picks one of
      // them, so the AND of both filters can still match.
      renderWithDashboardFilters({
        [DashboardFilterKeys.GLOBAL_FILTER]: [
          {
            dataset: WidgetType.SPANS,
            tag: {key: 'span.op', name: 'span.op', kind: FieldKind.TAG},
            value: 'span.op:http.client',
          },
        ],
      });

      await screen.findByLabelText('Widget actions');
      expect(screen.queryByLabelText('Widget warnings')).not.toBeInTheDocument();
    });

    it('does not show conflict warning for compatible ends-with filters', async () => {
      const endsWith = '\uF00DEndsWith\uF00D';
      const domainWidget: Widget = {
        ...spanWidget,
        queries: [
          {...spanWidget.queries[0]!, conditions: `app_domain:${endsWith}example.nl`},
        ],
      };
      renderWithDashboardFilters(
        {
          [DashboardFilterKeys.GLOBAL_FILTER]: [
            {
              dataset: WidgetType.SPANS,
              tag: {key: 'app_domain', name: 'app_domain', kind: FieldKind.TAG},
              value: `app_domain:${endsWith}.nl`,
            },
          ],
        },
        domainWidget
      );

      await screen.findByLabelText('Widget actions');
      expect(screen.queryByLabelText('Widget warnings')).not.toBeInTheDocument();
    });

    it('shows conflict warning when an exact widget value fails the global ends-with filter', async () => {
      const endsWith = '\uF00DEndsWith\uF00D';
      const domainWidget: Widget = {
        ...spanWidget,
        queries: [{...spanWidget.queries[0]!, conditions: 'app_domain:example.com'}],
      };
      renderWithDashboardFilters(
        {
          [DashboardFilterKeys.GLOBAL_FILTER]: [
            {
              dataset: WidgetType.SPANS,
              tag: {key: 'app_domain', name: 'app_domain', kind: FieldKind.TAG},
              value: `app_domain:${endsWith}.nl`,
            },
          ],
        },
        domainWidget
      );

      expect(await screen.findByLabelText('Widget warnings')).toBeInTheDocument();
    });

    it('does not show conflict warning when global filter key does not overlap widget conditions', async () => {
      renderWithDashboardFilters({
        [DashboardFilterKeys.GLOBAL_FILTER]: [
          {
            dataset: WidgetType.SPANS,
            tag: {key: 'os.name', name: 'os.name', kind: FieldKind.TAG},
            value: 'os.name:android',
          },
        ],
      });

      await screen.findByLabelText('Widget actions');
      expect(screen.queryByLabelText('Widget warnings')).not.toBeInTheDocument();
    });
  });

  describe('confidence footer', () => {
    it('shows the extrapolation confidence footer with data-browsing-time-series-confidence', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {
          timeSeries: [
            TimeSeriesFixture({
              yAxis: 'count()',
              values: [
                {
                  timestamp: 1729796400000,
                  value: 10,
                  sampleRate: 0.5,
                  confidence: 'high',
                },
                {timestamp: 1729798200000, value: 2, sampleRate: 0.01, confidence: 'low'},
              ],
            }),
          ],
        },
      });

      renderWithProviders(
        <WidgetCard
          widget={{
            title: 'Span Count',
            interval: '5m',
            displayType: DisplayType.LINE,
            widgetType: WidgetType.SPANS,
            queries: [
              {
                conditions: '',
                fields: ['count()'],
                aggregates: ['count()'],
                columns: [],
                name: '',
                orderby: '',
              },
            ],
          }}
          selection={selection}
          onDelete={() => {}}
          onEdit={() => {}}
          onDuplicate={() => {}}
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
          showConfidenceWarning
        />,
        ['data-browsing-time-series-confidence']
      );

      expect(await screen.findByText('Data is of low confidence.')).toBeInTheDocument();
    });
  });

  describe('chart layers', () => {
    const spansWidget: Widget = {
      title: 'Span Count',
      interval: '5m',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          conditions: '',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          name: '',
          orderby: '',
        },
      ],
    };
    it('offers only Releases in the Layers menu without the flag', async () => {
      renderWithProviders(
        <WidgetCard
          widget={spansWidget}
          selection={selection}
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
          widgetInterval="5m"
        />
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Chart layers'}));

      expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual([
        'Releases',
      ]);
    });

    it('offers only Releases in the Layers menu with the dropped data flag', async () => {
      const droppedDataRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-dropped/',
        body: {
          droppedEvents: [OutcomeRowFixture({count: 10})],
          acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 90})],
          meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
        },
      });

      renderWithProviders(
        <WidgetCard
          widget={spansWidget}
          selection={selection}
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
          widgetInterval="5m"
        />,
        ['explore-data-fidelity-annotations', 'dashboards-data-fidelity-annotations']
      );

      await waitFor(() => expect(droppedDataRequest).toHaveBeenCalled());
      await userEvent.click(await screen.findByRole('button', {name: 'Chart layers'}));

      expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual([
        'Releases',
      ]);
    });

    it('fetches annotations instead of offering the Releases layer', async () => {
      const annotationStatsRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/timeseries-annotations/stats/',
        body: [],
      });

      renderWithProviders(
        <WidgetCard
          widget={spansWidget}
          selection={selection}
          widgetLimitReached={false}
          widgetLegendState={widgetLegendState}
          widgetInterval="5m"
        />,
        ['timeseries-annotations']
      );

      await waitFor(() => expect(annotationStatsRequest).toHaveBeenCalled());
      expect(
        screen.queryByRole('button', {name: 'Chart layers'})
      ).not.toBeInTheDocument();
    });
  });
});
