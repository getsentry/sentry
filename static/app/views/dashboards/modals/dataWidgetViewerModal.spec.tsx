import ReactEchartsCore from 'echarts-for-react/lib/core';
import {HeatMapSeriesFixture} from 'sentry-fixture/heatMapSeries';
import {MetricsTotalCountByReleaseIn24h} from 'sentry-fixture/metrics';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {ProjectFixture} from 'sentry-fixture/project';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';
import {WidgetFixture} from 'sentry-fixture/widget';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';
import {resetMockDate, setMockDate} from 'sentry-test/utils';

import {makeClosableHeader, type ModalRenderProps} from '@sentry/scraps/modal';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {
  DashboardFilters,
  DashboardQueryPriority,
  Widget,
  WidgetQuery,
} from 'sentry/views/dashboards/types';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {LOW_CONFIDENCE_CELLS_NAME} from 'sentry/views/dashboards/widgets/heatMapWidget/settings';

import {DataWidgetViewerModal} from './dataWidgetViewerModal';

jest.mock('echarts-for-react/lib/core', () => {
  return jest.fn(({style}) => {
    return <div style={{...style, background: 'green'}}>echarts mock</div>;
  });
});

const stubEl = (props: {children?: React.ReactNode}) => <div>{props.children}</div>;

type LocationConfig = NonNullable<RouterConfig['location']>;
type InitialData = {
  initialRouterConfig: RouterConfig & {location: LocationConfig};
  organization: ReturnType<typeof OrganizationFixture>;
  projects: Array<ReturnType<typeof ProjectFixture>>;
};

const defaultInitialRouterConfig: RouterConfig & {location: LocationConfig} = {
  location: {pathname: '/mock-pathname/', query: {}},
};

const modalProps = {
  Header: makeClosableHeader(jest.fn()),
  Footer: stubEl as ModalRenderProps['Footer'],
  Body: stubEl as ModalRenderProps['Body'],
  closeModal: () => {},
};

async function renderModal({
  initialData: {organization, initialRouterConfig},
  widget,
  dashboardFilters,
  queryPriority,
}: {
  initialData: InitialData;
  widget: any;
  dashboardFilters?: DashboardFilters;
  queryPriority?: DashboardQueryPriority;
}) {
  const routerLocation = initialRouterConfig.location;
  const routerConfig: RouterConfig = {...initialRouterConfig, location: routerLocation};
  const rendered = render(
    <DataWidgetViewerModal
      {...modalProps}
      organization={organization}
      widget={widget}
      onEdit={() => {}}
      dashboardFilters={dashboardFilters}
      queryPriority={queryPriority}
    />,
    {organization, initialRouterConfig: routerConfig}
  );
  if (widget.displayType === DisplayType.TABLE) {
    await act(tick);
  } else {
    await screen.findByText(/^(echarts mock|No data to plot\.)$/);
  }
  return rendered;
}

function zoomChart(start: string, end: string) {
  const startValue = Date.parse(`${start}Z`);
  const endValue = Date.parse(`${end}Z`);
  act(() => {
    jest.mocked(ReactEchartsCore).mock.lastCall![0].onEvents!.datazoom!(undefined, {
      getModel: () => ({_payload: {batch: [{startValue, endValue}]}}),
    });
  });
}

describe('Modals -> DataWidgetViewerModal', () => {
  let initialData: InitialData;
  let initialDataWithFlag: InitialData;
  beforeEach(() => {
    ProjectsStore.reset();
    const projects = [ProjectFixture()];
    const organization = OrganizationFixture({features: ['discover-query']});

    initialData = {
      organization,
      projects,
      initialRouterConfig: {
        ...defaultInitialRouterConfig,
        location: {...defaultInitialRouterConfig.location},
      },
    };

    initialDataWithFlag = {
      organization: OrganizationFixture({features: [...organization.features]}),
      projects,
      initialRouterConfig: {
        ...defaultInitialRouterConfig,
        location: {...defaultInitialRouterConfig.location},
      },
    };

    MockApiClient.addMockResponse({url: '/organizations/org-slug/projects/', body: []});

    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/stats/',
      body: [],
    });

    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [1, 2],
      environments: ['prod', 'dev'],
      datetime: {start: null, end: null, period: '24h', utc: null},
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
    MockApiClient.clearMockResponses();
  });

  it('applies the dashboard agent filter to the fullscreen traces request', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const {organization} = initialData;
    const widget = WidgetFixture({
      displayType: DisplayType.AGENTS_TRACES_TABLE,
      widgetType: WidgetType.SPANS,
    });

    render(
      <DataWidgetViewerModal
        {...modalProps}
        organization={organization}
        widget={widget}
        dashboardFilters={{
          globalFilter: [
            {
              dataset: WidgetType.SPANS,
              tag: {key: 'gen_ai.agent.name', name: 'gen_ai.agent.name'},
              value: 'gen_ai.agent.name:support-bot',
            },
          ],
        }}
      />,
      {organization}
    );

    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            field: expect.arrayContaining(['trace']),
            query: expect.stringContaining('gen_ai.agent.name:support-bot'),
          }),
        })
      );
    });
  });

  it('uses a saved faster priority when the url does not set one', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const lowPriorityMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'count()',
            values: [
              {timestamp: 1646100000000, value: 1},
              {timestamp: 1646120000000, value: 1},
            ],
          }),
        ],
      },
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.query?.sampling === 'LOW_PRIORITY';
        },
      ],
    });
    const widget = WidgetFixture({
      title: 'Spans Widget',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          name: '',
          conditions: '',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          orderby: '',
        },
      ],
    });

    await renderModal({
      initialData: {
        ...initialData,
        organization: OrganizationFixture({
          features: ['discover-query', 'low-priority-queries'],
        }),
      },
      widget,
      queryPriority: 'faster',
    });

    await waitFor(() => {
      expect(lowPriorityMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({sampling: 'LOW_PRIORITY'}),
        })
      );
    });
  });

  it('toggles Releases from the Layers menu', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'count()',
            values: [
              {timestamp: 1646100000000, value: 1},
              {timestamp: 1646120000000, value: 1},
            ],
          }),
        ],
      },
    });
    const widget = WidgetFixture({
      title: 'Spans Widget',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          name: '',
          conditions: '',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          orderby: '',
        },
      ],
    });

    await renderModal({initialData, widget});

    await userEvent.click(await screen.findByRole('button', {name: 'Chart layers'}));
    await userEvent.click(screen.getByRole('option', {name: 'Releases'}));

    expect(screen.getByRole('option', {name: 'Releases'})).toHaveAttribute(
      'aria-selected',
      'false'
    );
  });

  it('toggles the low confidence markers of a heat map from the Layers menu', async () => {
    // The heat map picks its buckets from its rendered size
    jest.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800);
    jest.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(300);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-heatmap/',
      body: HeatMapSeriesFixture({
        values: [{xAxis: 0, yAxis: 0, zAxis: 1, confidence: 'low'}],
      }),
    });
    const aggregate = 'count(value,latency,distribution,none)';

    await renderModal({
      initialData: {
        ...initialData,
        organization: OrganizationFixture({
          features: ['discover-query', 'data-browsing-time-series-confidence'],
        }),
      },
      widget: WidgetFixture({
        displayType: DisplayType.HEATMAP,
        widgetType: WidgetType.TRACEMETRICS,
        queries: [
          {
            name: '',
            conditions: '',
            fields: [aggregate],
            aggregates: [aggregate],
            columns: [],
            orderby: '',
          },
        ],
      }),
    });

    function hasLowConfidenceCells() {
      const {series} = jest.mocked(ReactEchartsCore).mock.lastCall![0].option;
      return series.some(({id}: {id?: string}) => id === LOW_CONFIDENCE_CELLS_NAME);
    }
    expect(hasLowConfidenceCells()).toBe(true);

    await userEvent.click(screen.getByRole('button', {name: 'Chart layers'}));
    await userEvent.click(screen.getByRole('option', {name: 'Confidence'}));

    expect(hasLowConfidenceCells()).toBe(false);
  });

  it('notes that dropped data ignores the filters and environment', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: [TimeSeriesFixture({yAxis: 'count()'})]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-dropped/',
      body: {
        droppedEvents: [OutcomeRowFixture({count: 10})],
        acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 90})],
        meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
      },
    });
    const widget = WidgetFixture({
      title: 'Spans Widget',
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      queries: [
        {
          name: '',
          conditions: 'span.op:db',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          orderby: '',
        },
      ],
    });

    await renderModal({
      initialData: {
        ...initialData,
        organization: OrganizationFixture({
          features: [
            'discover-query',
            'explore-data-fidelity-annotations',
            'dashboards-data-fidelity-annotations',
          ],
        }),
      },
      widget,
    });

    expect(
      await screen.findByText('Dropped spans ignore filters and environment')
    ).toBeInTheDocument();
  });

  describe('Errors Widgets', () => {
    describe('Area Chart Widget', () => {
      let mockQuery: WidgetQuery;
      let additionalMockQuery: WidgetQuery;
      let mockWidget: Widget;
      let timeseriesMock: jest.Mock;

      function mockEvents() {
        return MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          body: {
            data: [{title: '/organizations/:orgId/dashboards/', id: '1', count: 1}],
            meta: {
              fields: {title: 'string', id: 'string', count: 1},
              isMetricsData: false,
            },
          },
        });
      }

      beforeEach(() => {
        mockQuery = {
          conditions: 'title:/organizations/:orgId/insights/summary/',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          name: 'Query Name',
          orderby: '',
        };
        additionalMockQuery = {
          conditions: '',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          name: 'Another Query Name',
          orderby: '',
        };
        mockWidget = {
          id: '1',
          title: 'Test Widget',
          displayType: DisplayType.AREA,
          interval: '5m',
          queries: [mockQuery, additionalMockQuery],
          widgetType: WidgetType.ERRORS,
        };
        jest.mocked(ReactEchartsCore).mockClear();
        timeseriesMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-timeseries/',
          body: {
            timeSeries: [
              TimeSeriesFixture({
                yAxis: 'count()',
                values: [
                  {timestamp: 1646100000000, value: 1},
                  {timestamp: 1646120000000, value: 1},
                ],
              }),
            ],
          },
        });
      });

      it('renders Edit and Open buttons', async () => {
        mockEvents();
        await renderModal({
          initialData,
          widget: {...mockWidget, widgetType: WidgetType.ERRORS},
        });
        expect(await screen.findByText('Edit Widget')).toBeInTheDocument();
        expect(screen.getByText('Open in Explore')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Open in Explore'})).toBeEnabled();
      });

      it('renders updated table columns and orderby', async () => {
        const eventsMock = mockEvents();
        await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByText('title')).toBeInTheDocument();
        expect(
          await screen.findByText('/organizations/:orgId/dashboards/')
        ).toBeInTheDocument();
        expect(eventsMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events/',
          expect.objectContaining({query: expect.objectContaining({sort: ['-count()']})})
        );
      });

      it('applies the dashboard filters to the widget query when provided', async () => {
        const eventsMock = mockEvents();
        const {router} = await renderModal({
          initialData,
          widget: mockWidget,
          dashboardFilters: {release: ['project-release@1.2.0']},
        });
        expect(await screen.findByText('title')).toBeInTheDocument();
        expect(
          await screen.findByText('/organizations/:orgId/dashboards/')
        ).toBeInTheDocument();
        expect(eventsMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events/',
          expect.objectContaining({
            query: expect.objectContaining({
              query:
                // The release was injected into the discover query
                '(title:/organizations/:orgId/insights/summary/) release:"project-release@1.2.0" ',
            }),
          })
        );
        const explore = await screen.findByRole<HTMLAnchorElement>('button', {
          name: 'Open in Explore',
        });
        const query = () => new URL(explore.href).searchParams.get('query');
        router.navigate('?release=unsaved');
        expect(query()).toContain('release:"unsaved"');
        await waitFor(() =>
          expect(eventsMock).toHaveBeenCalledWith(
            '/organizations/org-slug/events/',
            expect.objectContaining({
              query: expect.objectContaining({
                query: expect.stringContaining('release:"unsaved"'),
              }),
            })
          )
        );
        router.navigate(-1);
        expect(query()).toContain('release:"project-release@1.2.0"');
      });

      it('renders area chart', async () => {
        mockEvents();
        await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByText('echarts mock')).toBeInTheDocument();
      });

      it('renders description', async () => {
        mockEvents();
        await renderModal({
          initialData,
          widget: {...mockWidget, description: 'This is a description'},
        });
        expect(await screen.findByText('This is a description')).toBeInTheDocument();
      });

      it('redirects user to Explore when clicking Open in Explore', async () => {
        mockEvents();
        await renderModal({
          initialData,
          widget: {...mockWidget, widgetType: WidgetType.ERRORS},
        });
        expect(screen.getByRole('button', {name: 'Open in Explore'})).toHaveAttribute(
          'href',
          '/organizations/org-slug/explore/errors/results/?environment=prod&environment=dev&field=count%28%29&name=Test%20Widget&project=1&project=2&query=title%3A%2Forganizations%2F%3AorgId%2Finsights%2Fsummary%2F&queryDataset=error-events&statsPeriod=24h&yAxis=count%28%29'
        );
      });

      it('uses the zoom range from the URL on initial load', async () => {
        mockEvents();
        const {organization} = initialData;
        render(
          <DataWidgetViewerModal
            {...modalProps}
            organization={organization}
            widget={mockWidget}
          />,
          {
            organization,
            initialRouterConfig: {
              location: {
                pathname: '/mock-pathname/',
                query: {
                  viewerStart: '2022-03-01T02:00:00',
                  viewerEnd: '2022-03-01T07:33:20',
                },
              },
            },
          }
        );

        expect(
          await screen.findByRole('button', {name: 'Open in Explore'})
        ).toHaveAttribute('href', expect.stringContaining('start=2022-03-01'));
      });

      it.each([
        {
          action: 'push',
          nextQuery: {
            viewerStart: '2022-03-01T02:00:00',
            viewerEnd: '2022-03-01T07:33:20',
          },
          range: {statsPeriod: '7d'},
        },
        {
          action: 'replace',
          query: {viewerStart: '2022-03-01T02:00:00', viewerEnd: '2022-03-01T07:33:20'},
          range: {
            start: expect.stringContaining('2022-03-01T02:00:00'),
            end: expect.stringContaining('2022-03-01T07:33:20'),
          },
        },
      ])(
        'uses current page filters after a $action while preserving any zoom',
        async ({action, query, nextQuery, range}) => {
          mockEvents();
          const {organization} = initialData;
          const {router} = render(
            <DataWidgetViewerModal
              {...modalProps}
              organization={organization}
              widget={mockWidget}
            />,
            {
              organization,
              initialRouterConfig: {location: {pathname: '/mock-pathname/', query}},
            }
          );
          const explore = await screen.findByRole<HTMLAnchorElement>('button', {
            name: 'Open in Explore',
          });

          const search = new URLSearchParams({
            ...nextQuery,
            project: '3',
            environment: 'staging',
            statsPeriod: '7d',
          });
          router.navigate({search: search.toString()}, {replace: action === 'replace'});
          act(() => {
            PageFiltersStore.onInitializeUrlState({
              projects: [3],
              environments: ['staging'],
              datetime: {start: null, end: null, period: '7d', utc: null},
            });
          });

          const params = new URL(explore.href).searchParams;
          expect(params.getAll('project')).toEqual(['3']);
          expect(params.getAll('environment')).toEqual(['staging']);
          expect(Object.fromEntries(params)).toMatchObject(range);
          await waitFor(() =>
            expect(timeseriesMock).toHaveBeenCalledWith(
              '/organizations/org-slug/events-timeseries/',
              expect.objectContaining({
                query: expect.objectContaining({
                  project: [3],
                  environment: ['staging'],
                  ...range,
                }),
              })
            )
          );
        }
      );

      it('restores the chart range on Back and Forward after zooming', async () => {
        mockEvents();
        const {router} = await renderModal({initialData, widget: mockWidget});
        const explore = screen.getByRole<HTMLAnchorElement>('button', {
          name: 'Open in Explore',
        });
        const start = '2022-03-01T02:00:00';
        const end = '2022-03-01T07:33:20';

        zoomChart(start, end);
        expect(router.location.query).toMatchObject({viewerStart: start, viewerEnd: end});
        const zoomedHref = explore.href;
        expect(Object.fromEntries(new URL(zoomedHref).searchParams)).toMatchObject({
          start: expect.stringContaining(start),
          end: expect.stringContaining(end),
        });

        router.navigate(-1);
        expect(explore).toHaveAttribute(
          'href',
          expect.stringContaining('statsPeriod=24h')
        );

        router.navigate(1);
        expect(explore.href).toBe(zoomedHref);
      });

      it('renders multiquery label and selector', async () => {
        mockEvents();
        await renderModal({initialData, widget: mockWidget});
        expect(
          await screen.findByText(
            'This widget was built with multiple queries. Table data can only be displayed for one query at a time. To edit any of the queries, edit the widget.'
          )
        ).toBeInTheDocument();
        expect(screen.getByText('Query Name')).toBeInTheDocument();
      });

      it('clears pagination and keeps repeated filters when changing the query', async () => {
        mockEvents();
        initialData.initialRouterConfig.location.query = {
          page: '2',
          cursor: '0:20:0',
          project: ['1', '2'],
          width: ['125', '150'],
        };
        const {router} = await renderModal({initialData, widget: mockWidget});
        await userEvent.click(await screen.findByText('Query Name'));
        await userEvent.click(screen.getByText('Another Query Name'));
        await waitFor(() =>
          expect(router.location.query).toEqual({
            query: '1',
            project: ['1', '2'],
            width: ['125', '150'],
          })
        );
        expect(await screen.findByText('Another Query Name')).toBeInTheDocument();
      });

      it('shows the column names of the selected query', async () => {
        mockEvents();
        const firstQuery = {...mockQuery, orderby: '-timestamp'};
        const secondQuery = {
          ...additionalMockQuery,
          columns: ['title'],
          fields: ['title', 'count()'],
          fieldAliases: ['Error title', 'Occurrences'],
        };
        await renderModal({
          initialData,
          widget: {...mockWidget, queries: [firstQuery, secondQuery]},
        });

        await userEvent.click(screen.getByText('Query Name'));
        await userEvent.click(screen.getByText('Another Query Name'));

        expect(
          await screen.findByRole('columnheader', {name: 'Occurrences'})
        ).toBeInTheDocument();
      });

      it('renders the first query if the query index is invalid', async () => {
        mockEvents();
        const initialRouterConfig = {
          ...initialData.initialRouterConfig,
          location: {
            pathname: initialData.initialRouterConfig.location.pathname,
            query: {query: ['7']},
          },
        };

        await renderModal({
          initialData: {...initialData, initialRouterConfig},
          widget: {...mockWidget, widgetType: WidgetType.ERRORS},
        });
        expect(screen.getByRole('button', {name: 'Open in Explore'})).toHaveAttribute(
          'href',
          '/organizations/org-slug/explore/errors/results/?environment=prod&environment=dev&field=count%28%29&name=Test%20Widget&project=1&project=2&query=title%3A%2Forganizations%2F%3AorgId%2Finsights%2Fsummary%2F&queryDataset=error-events&statsPeriod=24h&yAxis=count%28%29'
        );
      });

      it('renders the correct discover query link when there are multiple queries in a widget', async () => {
        mockEvents();
        const initialRouterConfig = {
          ...initialData.initialRouterConfig,
          location: {
            pathname: initialData.initialRouterConfig.location.pathname,
            query: {query: ['1']},
          },
        };
        await renderModal({
          initialData: {...initialData, initialRouterConfig},
          widget: {...mockWidget, widgetType: WidgetType.ERRORS},
        });
        expect(screen.getByRole('button', {name: 'Open in Explore'})).toHaveAttribute(
          'href',
          '/organizations/org-slug/explore/errors/results/?environment=prod&environment=dev&field=count%28%29&name=Test%20Widget&project=1&project=2&query=&queryDataset=error-events&statsPeriod=24h&yAxis=count%28%29'
        );
      });

      it('renders highlighted query text and multiple queries in select dropdown', async () => {
        mockEvents();
        await renderModal({
          initialData,
          widget: {
            ...mockWidget,
            queries: [{...mockQuery, name: ''}, additionalMockQuery],
          },
        });
        await userEvent.click(
          await screen.findByText('/organizations/:orgId/insights/summary/')
        );
      });

      it('includes group by in widget viewer table', async () => {
        mockEvents();
        mockWidget.queries = [
          {
            conditions: 'title:/organizations/:orgId/insights/summary/',
            fields: ['count()'],
            aggregates: ['count()'],
            columns: ['transaction'],
            name: 'Query Name',
            orderby: '-count()',
          },
        ];
        await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByText('transaction')).toBeInTheDocument();
      });

      it.each([undefined, '-count()'])(
        'includes the saved sort field in the table when the URL sort is %s',
        async sort => {
          mockEvents();
          mockWidget.queries = [
            {
              conditions: 'title:/organizations/:orgId/insights/summary/',
              fields: ['count()'],
              aggregates: ['count()'],
              columns: ['transaction'],
              name: 'Query Name',
              orderby: 'count_unique(user)',
            },
          ];
          await renderModal({
            initialData: {
              ...initialData,
              initialRouterConfig: {
                location: {pathname: '/mock-pathname/', query: sort ? {sort} : {}},
              },
            },
            widget: mockWidget,
          });
          expect(await screen.findByText('count_unique(user)')).toBeInTheDocument();
        }
      );

      it('includes a custom equation order by in widget viewer table if not explicitly selected', async () => {
        mockEvents();
        mockWidget.queries = [
          {
            conditions: 'title:/organizations/:orgId/insights/summary/',
            fields: ['count()'],
            aggregates: ['count()'],
            columns: ['transaction'],
            name: 'Query Name',
            orderby: '-equation|count_unique(user) + 1',
          },
        ];
        await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByText('count_unique(user) + 1')).toBeInTheDocument();
      });

      it('renders transaction summary link', async () => {
        ProjectsStore.loadInitialData(initialData.projects);
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          body: {
            data: [
              {
                title: '/organizations/:orgId/dashboards/',
                transaction: '/discover/homepage/',
                project: 'project-slug',
                id: '1',
              },
            ],
            meta: {
              fields: {
                title: 'string',
                transaction: 'string',
                project: 'string',
                id: 'string',
              },
              isMetricsData: true,
            },
          },
        });
        mockWidget.queries = [
          {
            conditions: 'title:/organizations/:orgId/insights/summary/',
            fields: [''],
            aggregates: [''],
            columns: ['transaction'],
            name: 'Query Name',
            orderby: '',
          },
        ];
        await renderModal({initialData: initialDataWithFlag, widget: mockWidget});

        const link = await screen.findByRole('link', {name: '/discover/homepage/'});
        expect(link).toHaveAttribute(
          'href',
          expect.stringMatching(
            new RegExp(
              '/organizations/org-slug/insights/summary/?.*project=2&referrer=performance-transaction-summary.*transaction=%2.*'
            )
          )
        );
      });
    });

    describe('TopN Chart Widget', () => {
      let mockQuery!: Widget['queries'][number];
      let mockWidget!: Widget;

      function mockEventsStats() {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-timeseries/',
          body: {timeSeries: []},
        });
        return MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-stats/',
          body: {
            data: [
              [[1646100000], [{count: 1}]],
              [[1646120000], [{count: 1}]],
            ],
            start: 1646100000,
            end: 1646120000,
            isMetricsData: false,
          },
        });
      }

      const eventsMockData = [
        {'error.type': ['Test Error 1a', 'Test Error 1b', 'Test Error 1c'], count: 10},
        {'error.type': ['Test Error 2'], count: 6},
        {'error.type': ['Test Error 3'], count: 5},
        {'error.type': ['Test Error 4'], count: 4},
        {'error.type': ['Test Error 5'], count: 3},
        {'error.type': ['Test Error 6'], count: 2},
      ];

      function mockEvents() {
        return MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          match: [MockApiClient.matchQuery({cursor: undefined})],
          headers: {
            Link:
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
          },
          body: {
            data: eventsMockData,
            meta: {fields: {'error.type': 'array', count: 'integer'}},
          },
        });
      }

      beforeEach(() => {
        mockQuery = {
          conditions: 'title:/organizations/:orgId/insights/summary/',
          fields: ['error.type', 'count()'],
          aggregates: ['count()'],
          columns: ['error.type'],
          name: 'Query Name',
          orderby: '',
        };
        mockWidget = {
          title: 'Test Widget',
          displayType: DisplayType.TOP_N,
          interval: '5m',
          queries: [mockQuery],
          widgetType: WidgetType.ERRORS,
        };

        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          match: [MockApiClient.matchQuery({cursor: '0:10:0'})],
          headers: {
            Link:
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:20:0>; rel="next"; results="true"; cursor="0:20:0"',
          },
          body: {
            data: [{'error.type': ['Next Page Test Error'], count: 1}],
            meta: {fields: {'error.type': 'array', count: 'integer'}},
          },
        });
      });

      it('renders pagination buttons', async () => {
        mockEventsStats();
        mockEvents();
        await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByRole('button', {name: 'Previous'})).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Next'})).toBeInTheDocument();
      });

      it('does not render pagination buttons', async () => {
        mockEventsStats();
        mockEvents();
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          headers: {
            Link:
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
              '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:20:0>; rel="next"; results="false"; cursor="0:20:0"',
          },
          body: {
            data: [{'error.type': ['No Pagination'], count: 1}],
            meta: {'error.type': 'array', count: 'integer'},
          },
        });
        await renderModal({initialData, widget: mockWidget});
        expect(screen.queryByRole('button', {name: 'Previous'})).not.toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'Next'})).not.toBeInTheDocument();
      });

      it('paginates to the next page', async () => {
        mockEventsStats();
        mockEvents();
        const {router} = await renderModal({initialData, widget: mockWidget});
        expect(await screen.findByText('Test Error 1c')).toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', {name: 'Next'}));
        await waitFor(() =>
          expect(router.location.query).toEqual(
            expect.objectContaining({cursor: '0:10:0', page: '1'})
          )
        );
        expect(await screen.findByText('Next Page Test Error')).toBeInTheDocument();
      });

      it('appends the orderby to the query if it is not already selected as an aggregate', async () => {
        const eventsStatsMock = mockEventsStats();
        mockEvents();

        const widget = WidgetFixture({
          widgetType: WidgetType.TRANSACTIONS,
          queries: [
            {
              orderby: '-epm()',
              aggregates: ['count()'],
              columns: ['country'],
              conditions: '',
              name: '',
            },
          ],
        });

        await renderModal({initialData, widget});
        await waitFor(() => {
          expect(eventsStatsMock).toHaveBeenCalledWith(
            '/organizations/org-slug/events-stats/',
            expect.objectContaining({
              query: expect.objectContaining({field: ['country', 'count()', 'epm()']}),
            })
          );
        });

        expect(await screen.findByText('epm()')).toBeInTheDocument();
      });
    });

    describe('Table Widget', () => {
      const mockQuery = {
        conditions: 'title:/organizations/:orgId/insights/summary/',
        fields: ['title', 'count()'],
        aggregates: ['count()'],
        columns: ['title'],
        id: '1',
        name: 'Query Name',
        orderby: '',
      };
      const mockWidget = {
        title: 'Test Widget',
        displayType: DisplayType.TABLE,
        interval: '5m',
        queries: [mockQuery],
        widgetType: WidgetType.ERRORS,
      };
      function mockEvents() {
        return MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          body: {
            data: [{title: '/organizations/:orgId/dashboards/', id: '1', count: 1}],
            meta: {
              fields: {title: 'string', id: 'string', count: 1},
              isMetricsData: false,
            },
          },
        });
      }
      it('makes events requests when table is paginated', async () => {
        const eventsMock = mockEvents();
        await renderModal({initialData, widget: mockWidget});
        await waitFor(() => {
          expect(eventsMock).toHaveBeenCalled();
        });
      });
    });
  });

  describe('Issue Table Widget', () => {
    let issuesMock!: jest.Mock;
    const mockQuery = {
      conditions: 'is:unresolved',
      fields: ['events', 'status', 'title'],
      columns: ['events', 'status', 'title'],
      aggregates: [],
      id: '1',
      name: 'Query Name',
      orderby: '',
    };
    const mockWidget = {
      id: '1',
      title: 'Issue Widget',
      displayType: DisplayType.TABLE,
      interval: '5m',
      queries: [mockQuery],
      widgetType: WidgetType.ISSUE,
    };
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'GET',
        match: [MockApiClient.matchData({cursor: '0:10:0'})],
        headers: {
          Link:
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:20:0>; rel="next"; results="true"; cursor="0:20:0"',
        },
        body: [
          {
            id: '2',
            title: 'Another Error: Failed',
            project: {id: '3'},
            status: 'unresolved',
            lifetime: {count: 5},
            count: 3,
            userCount: 1,
          },
        ],
      });
      issuesMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'GET',
        match: [MockApiClient.matchData({cursor: undefined})],
        headers: {
          Link:
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
        },
        body: [
          {
            id: '1',
            title: 'Error: Failed',
            project: {id: '3'},
            status: 'unresolved',
            lifetime: {count: 10},
            count: 6,
            userCount: 3,
          },
        ],
      });
    });

    it('renders widget title', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Issue Widget')).toBeInTheDocument();
    });

    it('renders Edit and Open buttons', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Edit Widget')).toBeInTheDocument();
      expect(screen.getByText('Open in Issues')).toBeInTheDocument();
    });

    it('renders events, status, async and title table columns', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Error: Failed')).toBeInTheDocument();
      expect(screen.getByText('title')).toBeInTheDocument();
      expect(screen.getByText('events')).toBeInTheDocument();
      expect(screen.getByText('6')).toBeInTheDocument();
      expect(screen.getByText('status')).toBeInTheDocument();
      expect(screen.getByText('unresolved')).toBeInTheDocument();
    });

    it('renders Issue table widget viewer', async () => {
      await renderModal({initialData, widget: mockWidget});
      await screen.findByText('Error: Failed');
    });

    it('redirects user to Issues when clicking Open in Issues', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(screen.getByRole('button', {name: 'Open in Issues'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/issues/?environment=prod&environment=dev&project=1&project=2&query=is%3Aunresolved&sort=&statsPeriod=24h'
      );
    });

    it('sorts table when a sortable column header is clicked', async () => {
      await renderModal({initialData, widget: mockWidget});
      await userEvent.click(screen.getByText('events'));
      await waitFor(() =>
        expect(issuesMock).toHaveBeenCalledWith(
          '/organizations/org-slug/issues/',
          expect.objectContaining({
            data: {
              cursor: undefined,
              environment: ['prod', 'dev'],
              expand: ['owners'],
              limit: 20,
              project: [1, 2],
              query: 'is:unresolved',
              sort: 'date',
              statsPeriod: '24h',
            },
          })
        )
      );
    });

    it('renders pagination buttons', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByRole('button', {name: 'Previous'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Next'})).toBeInTheDocument();
    });

    it('paginates to the next page', async () => {
      const {router} = await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Error: Failed')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(issuesMock).toHaveBeenCalledTimes(1);
      await waitFor(() =>
        expect(router.location.query).toEqual(
          expect.objectContaining({cursor: '0:10:0', page: '1'})
        )
      );
      expect(await screen.findByText('Another Error: Failed')).toBeInTheDocument();
    });

    it('displays with correct table column widths', async () => {
      const initialRouterConfig = {
        ...initialData.initialRouterConfig,
        location: {
          pathname: initialData.initialRouterConfig.location.pathname,
          query: {width: ['-1', '-1', '575']},
        },
      };
      await renderModal({
        initialData: {...initialData, initialRouterConfig},
        widget: mockWidget,
      });
      expect(await screen.findByTestId('grid-editable')).toHaveStyle({
        'grid-template-columns':
          ' minmax(90px, auto) minmax(90px, auto) minmax(575px, auto)',
      });
    });

    it('makes issues requests on render', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(issuesMock).toHaveBeenCalled();
    });

    it('renders the total issue count', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'GET',
        match: [MockApiClient.matchData({cursor: undefined})],
        headers: {'X-Hits': '15'},
        body: [],
      });
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Total Issues:')).toBeInTheDocument();
      expect(screen.getByText('15')).toBeInTheDocument();
    });

    it('keeps the total issue count while the next page loads', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'GET',
        match: [MockApiClient.matchData({cursor: undefined})],
        headers: {
          'X-Hits': '15',
          Link:
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
            '<http://localhost/api/0/organizations/org-slug/issues/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
        },
        body: [],
      });
      let resolveNextPage!: () => void;
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'GET',
        match: [MockApiClient.matchData({cursor: '0:10:0'})],
        headers: {'X-Hits': '15'},
        body: [],
        asyncDelay: new Promise<void>(resolve => {
          resolveNextPage = resolve;
        }),
      });

      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Total Issues:')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(screen.getByText('Total Issues:')).toBeInTheDocument();
      expect(screen.getByText('15')).toBeInTheDocument();

      resolveNextPage();
    });
  });

  describe('Release Health Widgets', () => {
    let metricsMock!: jest.Mock;
    let mockQuery: WidgetQuery;
    let mockWidget: Widget;
    beforeEach(() => {
      mockQuery = {
        conditions: '',
        fields: ['sum(session)'],
        columns: [],
        aggregates: ['sum(session)'],
        name: 'Query Name',
        orderby: '',
      };
      mockWidget = {
        id: '1',
        title: 'Release Widget',
        displayType: DisplayType.LINE,
        interval: '5m',
        queries: [mockQuery],
        widgetType: WidgetType.RELEASE,
      };
      setMockDate(new Date('2022-08-02'));
      metricsMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/metrics/data/',
        body: MetricsTotalCountByReleaseIn24h(),
        headers: {
          Link:
            '<http://localhost/api/0/organizations/org-slug/metrics/data/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
            '<http://localhost/api/0/organizations/org-slug/metrics/data/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
        },
      });
    });
    afterEach(() => {
      resetMockDate();
    });

    it('does a sessions query', async () => {
      await renderModal({initialData, widget: mockWidget});
      await waitFor(() => {
        expect(metricsMock).toHaveBeenCalled();
      });
    });

    it('renders widget title', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Release Widget')).toBeInTheDocument();
    });

    it('renders Edit and Open in Releases buttons', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Edit Widget')).toBeInTheDocument();
      expect(screen.getByText('Open in Releases')).toBeInTheDocument();
    });

    it('Open in Releases button redirects browser', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(screen.getByRole('button', {name: 'Open in Releases'})).toHaveAttribute(
        'href',
        '/organizations/org-slug/releases/?environment=prod&environment=dev&project=1&project=2&query=&statsPeriod=24h'
      );
    });

    it('keeps the UTC zoom in Open in Releases when switching queries', async () => {
      const range = {start: '2022-08-01T00:00:00', end: '2022-08-02T00:00:00'};
      PageFiltersStore.updateDateTime({...range, period: null, utc: true});
      const {router} = await renderModal({
        initialData: {
          ...initialData,
          initialRouterConfig: {
            location: {pathname: '/mock-pathname/', query: {...range, utc: 'true'}},
          },
        },
        widget: {
          ...mockWidget,
          queries: [
            mockQuery,
            {...mockQuery, name: 'Production', conditions: 'environment:prod'},
          ],
        },
      });
      const releases = screen.getByRole<HTMLAnchorElement>('button', {
        name: 'Open in Releases',
      });
      const zoom = {
        start: '2022-08-01T12:00:00',
        end: '2022-08-01T16:00:00',
        utc: 'true',
      };

      zoomChart(zoom.start, zoom.end);
      expect(Object.fromEntries(new URL(releases.href).searchParams)).toMatchObject(zoom);

      await userEvent.click(await screen.findByText('Query Name'));
      await userEvent.click(screen.getByText('Production'));
      expect(router.location.query.query).toBe('1');
      expect(Object.fromEntries(new URL(releases.href).searchParams)).toMatchObject(zoom);
    });

    it('renders table header and body', async () => {
      await renderModal({initialData, widget: mockWidget});
      await waitFor(() => {
        expect(metricsMock).toHaveBeenCalled();
      });
      expect(await screen.findByText('release')).toBeInTheDocument();
      expect(await screen.findByText('e102abb2c46e')).toBeInTheDocument();
      expect(screen.getByText('sum(session)')).toBeInTheDocument();
      expect(screen.getByText('6.3K')).toBeInTheDocument();
    });

    it('renders Release widget viewer', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('e102abb2c46e')).toBeInTheDocument();
    });

    it('renders pagination buttons', async () => {
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByRole('button', {name: 'Previous'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Next'})).toBeInTheDocument();
    });

    it('does not render pagination buttons when sorting by release', async () => {
      await renderModal({
        initialData,
        widget: {...mockWidget, queries: [{...mockQuery, orderby: 'release'}]},
      });
      expect(screen.queryByRole('button', {name: 'Previous'})).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Next'})).not.toBeInTheDocument();
    });

    it('makes a new sessions request after sorting by a table column', async () => {
      const {router} = await renderModal({initialData, widget: mockWidget});
      await waitFor(() => expect(metricsMock).toHaveBeenCalledTimes(2));
      await userEvent.click(await screen.findByText('sum(session)'), {delay: null});
      await waitFor(() => expect(metricsMock).toHaveBeenCalledTimes(3));
      expect(router.location.query).toEqual(
        expect.objectContaining({sort: '-sum(session)'})
      );
    });

    it('should add release column and call metrics API with groupBy release', async () => {
      mockQuery = {
        conditions: '',
        fields: ['sum(session)'],
        columns: [],
        aggregates: ['sum(session)'],
        name: 'Query Name',
        orderby: '',
      };
      mockWidget = {
        id: '1',
        title: 'Release Widget',
        displayType: DisplayType.LINE,
        interval: '5m',
        queries: [mockQuery],
        widgetType: WidgetType.RELEASE,
      };
      await renderModal({initialData, widget: mockWidget});
      await waitFor(() => {
        expect(metricsMock).toHaveBeenCalledWith(
          '/organizations/org-slug/metrics/data/',
          expect.objectContaining({
            query: expect.objectContaining({groupBy: ['release']}),
          })
        );
      });
      expect(await screen.findByText('release')).toBeInTheDocument();
    });

    it('does not add a release grouping to the table if a group by is set', async () => {
      mockQuery = {
        conditions: '',
        fields: [],
        columns: ['environment'],
        aggregates: ['sum(session)'],
        name: 'Query Name',
        orderby: '',
      };
      mockWidget = {
        id: '1',
        title: 'Release Widget',
        displayType: DisplayType.LINE,
        interval: '5m',
        queries: [mockQuery],
        widgetType: WidgetType.RELEASE,
      };
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('environment')).toBeInTheDocument();
      expect(metricsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/metrics/data/',
        expect.objectContaining({
          query: expect.objectContaining({groupBy: ['environment']}),
        })
      );
    });
  });

  describe('Span Widgets', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({url: '/organizations/org-slug/events/', body: {}});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      const projects = [ProjectFixture()];
      initialData = {
        organization: OrganizationFixture(),
        projects,
        initialRouterConfig: {
          ...defaultInitialRouterConfig,
          location: {...defaultInitialRouterConfig.location},
        },
      };
      initialDataWithFlag = {
        organization: OrganizationFixture({features: ['visibility-explore-view']}),
        projects,
        initialRouterConfig: {
          ...defaultInitialRouterConfig,
          location: {...defaultInitialRouterConfig.location},
        },
      };
    });

    it('displays table data with units correctly', async () => {
      const eventsMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({cursor: undefined})],
        headers: {
          Link:
            '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:0:1",' +
            '<http://localhost/api/0/organizations/org-slug/events/?cursor=0:10:0>; rel="next"; results="true"; cursor="0:10:0"',
        },
        body: {
          data: [
            {
              'p75(measurements.custom.minute)': 94.87035966318831,
              'p95(measurements.custom.ratio)': 0.9881980140455187,
              'p75(measurements.custom.kibibyte)': 217.87035966318834,
            },
          ],
          meta: {
            fields: {
              'p75(measurements.custom.minute)': 'duration',
              'p95(measurements.custom.ratio)': 'percentage',
              'p75(measurements.custom.kibibyte)': 'size',
            },
            units: {
              'p75(measurements.custom.minute)': 'minute',
              'p95(measurements.custom.ratio)': null,
              'p75(measurements.custom.kibibyte)': 'kibibyte',
            },
            isMetricsData: true,
            tips: {},
          },
        },
      });
      await renderModal({
        initialData: initialDataWithFlag,
        widget: {
          title: 'Custom Widget',
          displayType: 'table',
          queries: [
            {
              fields: [
                'p75(measurements.custom.kibibyte)',
                'p75(measurements.custom.minute)',
                'p95(measurements.custom.ratio)',
              ],
              aggregates: [
                'p75(measurements.custom.kibibyte)',
                'p75(measurements.custom.minute)',
                'p95(measurements.custom.ratio)',
              ],
              columns: [],
              orderby: '-p75(measurements.custom.kibibyte)',
            },
          ],
          widgetType: 'spans',
        },
      });
      await waitFor(() => {
        expect(eventsMock).toHaveBeenCalled();
      });
      expect(screen.getByText('217.9 KiB')).toBeInTheDocument();
      expect(screen.getByText('1.58hr')).toBeInTheDocument();
      expect(screen.getByText('98.82%')).toBeInTheDocument();
    });

    it('renders the Open in Explore button', async () => {
      const mockWidget = WidgetFixture({
        widgetType: WidgetType.SPANS,
        queries: [
          {
            fields: ['span.description', 'avg(span.duration)'],
            aggregates: ['avg(span.duration)'],
            columns: ['span.description'],
            conditions: '',
            orderby: '',
            name: '',
          },
        ],
      });
      await renderModal({initialData, widget: mockWidget});
      expect(await screen.findByText('Open in Explore')).toBeInTheDocument();
    });

    it.each([
      {widgetType: WidgetType.SPANS, aggregate: 'count(span.duration)'},
      {widgetType: WidgetType.LOGS, aggregate: 'count(message)'},
    ])(
      'disables Open in Explore for multi-query $widgetType widgets',
      async ({widgetType, aggregate}) => {
        const widget = WidgetFixture({
          widgetType,
          queries: ['http.status_code:200', 'http.status_code:500'].map(conditions => ({
            fields: [],
            aggregates: [aggregate],
            columns: [],
            conditions,
            orderby: '',
            name: '',
          })),
        });
        await renderModal({initialData, widget});

        const action = screen.getByRole('button', {name: 'Open in Explore'});
        expect(action).toBeDisabled();
        expect(action).not.toHaveAttribute('href');
        await userEvent.hover(action);
        expect(
          await screen.findByText(
            'Explore does not support multiple queries for this dataset'
          )
        ).toBeInTheDocument();
      }
    );

    it('links multi-query metrics widgets to the metrics explorer', async () => {
      const widget = WidgetFixture({
        widgetType: WidgetType.TRACEMETRICS,
        queries: ['http.status_code:200', 'http.status_code:500'].map(conditions => ({
          fields: [],
          aggregates: ['avg(value,duration,d,none)'],
          columns: [],
          conditions,
          orderby: '',
          name: '',
        })),
      });
      await renderModal({initialData, widget});

      const action = screen.getByRole('button', {name: 'Open in Explore'});
      const url = new URL(action.getAttribute('href')!, 'https://example.com');
      expect(url.pathname).toBe('/organizations/org-slug/explore/metrics/');
      expect(
        url.searchParams.getAll('metric').map(metric => JSON.parse(metric).query)
      ).toEqual(['http.status_code:200', 'http.status_code:500']);
    });

    it('keeps the dashboard query speed on the metrics Open in Explore link', async () => {
      const widget = WidgetFixture({
        widgetType: WidgetType.TRACEMETRICS,
        queries: [
          {
            fields: [],
            aggregates: ['avg(value,duration,d,none)'],
            columns: [],
            conditions: 'http.status_code:200',
            orderby: '',
            name: '',
          },
        ],
      });
      await renderModal({
        initialData: {
          ...initialData,
          organization: OrganizationFixture({
            features: ['discover-query', 'low-priority-queries'],
          }),
        },
        widget,
        queryPriority: 'faster',
      });

      const action = screen.getByRole('button', {name: 'Open in Explore'});
      const url = new URL(action.getAttribute('href')!, 'https://example.com');
      expect(url.pathname).toBe('/organizations/org-slug/explore/metrics/');
      expect(url.searchParams.get('queryPriority')).toBe('faster');
    });

    it('does not make an events-timeseries request with an arbitrary table sort as a y-axis', async () => {
      const eventsTimeseriesMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      const mockWidget = WidgetFixture({
        widgetType: WidgetType.SPANS,
        queries: [
          {
            fields: [],
            aggregates: ['p90(span.duration)'],
            columns: ['span.description'],
            conditions: '',
            orderby: '-count(span.duration)',
            name: '',
          },
        ],
      });
      await renderModal({initialData, widget: mockWidget});
      expect(eventsTimeseriesMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({
            sort: '-count(span.duration)',

            // The orderby should not appear as a yAxis
            yAxis: ['p90(span.duration)'],

            // The orderby should appear in the field array
            field: ['span.description', 'p90(span.duration)', 'count(span.duration)'],
          }),
        })
      );
    });

    it('links to the spans page when "View span samples" is clicked in the context menu', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        body: {
          data: [{transaction: 'test-transaction', 'count()': 10}],
          meta: {fields: {transaction: 'string', 'count()': 'integer'}},
        },
      });
      const mockSpanWidget = WidgetFixture({
        widgetType: WidgetType.SPANS,
        title: 'Span Transactions Widget',
        displayType: DisplayType.TABLE,
        queries: [
          {
            fields: ['transaction', 'count()'],
            aggregates: ['count()'],
            columns: ['transaction'],
            name: '',
            conditions: '',
            orderby: '',
          },
        ],
      });

      const {router} = await renderModal({
        initialData: initialDataWithFlag,
        widget: mockSpanWidget,
      });

      const transactionCell = await screen.findByRole('cell', {name: /test-transaction/});
      await userEvent.click(
        within(transactionCell).getByRole('button', {name: 'Actions'})
      );

      const menuOption = await screen.findByRole('menuitemradio', {
        name: 'View span samples',
      });

      await userEvent.click(menuOption);

      await waitFor(() =>
        expect(router.location.pathname).toContain(
          '/organizations/org-slug/explore/traces/'
        )
      );
    });

    it('does not show "View span samples" without visibility-explore-view', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        body: {
          data: [{transaction: 'test-transaction', 'count()': 10}],
          meta: {fields: {transaction: 'string', 'count()': 'integer'}},
        },
      });
      const mockSpanWidget = WidgetFixture({
        widgetType: WidgetType.SPANS,
        title: 'Span Transactions Widget',
        displayType: DisplayType.TABLE,
        queries: [
          {
            fields: ['transaction', 'count()'],
            aggregates: ['count()'],
            columns: ['transaction'],
            name: '',
            conditions: '',
            orderby: '',
          },
        ],
      });

      await renderModal({initialData, widget: mockSpanWidget});

      const transactionCell = await screen.findByRole('cell', {name: /test-transaction/});
      await userEvent.click(
        within(transactionCell).getByRole('button', {name: 'Actions'})
      );

      expect(screen.getByRole('menu')).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'View span samples'})
      ).not.toBeInTheDocument();
    });
  });
});
