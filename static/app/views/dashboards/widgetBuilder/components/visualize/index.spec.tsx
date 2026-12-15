import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import type {TagCollection} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {FieldKind} from 'sentry/utils/fields';
import {decodeList} from 'sentry/utils/queryString';
import {useCustomMeasurements} from 'sentry/utils/useCustomMeasurements';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {Visualize} from 'sentry/views/dashboards/widgetBuilder/components/visualize';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {useTraceMetricsVisualizeModeState} from 'sentry/views/dashboards/widgetBuilder/hooks/useTraceMetricsVisualizeModeState';
import {
  useSpanItemAttributes,
  useTraceItemDatasetAttributes,
  useTraceMetricItemAttributes,
} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {MAX_METRICS_ALLOWED} from 'sentry/views/explore/metrics/multiMetricsQueryParams';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/utils/useCustomMeasurements');
jest.mock('sentry/views/explore/hooks/useTraceItemAttributes');

const DASHBOARD_WIDGET_BUILDER_PATHNAME =
  '/organizations/org-slug/dashboards/new/widget/new/';
const DASHBOARD_WIDGET_BUILDER_ROUTE = '/organizations/:orgId/dashboards/new/widget/new/';
const SERIES_FILTER_PLACEHOLDER = 'Filter spans for this series';

function TraceMetricsVisualize() {
  const traceMetricsVisualizeMode = useTraceMetricsVisualizeModeState();
  return <Visualize traceMetricsVisualizeMode={traceMetricsVisualizeMode} />;
}

describe('Visualize', () => {
  let organization!: ReturnType<typeof OrganizationFixture>;
  beforeEach(() => {
    organization = OrganizationFixture();

    jest.mocked(useCustomMeasurements).mockReturnValue({customMeasurements: {}});

    const mockAttributes = (_options: unknown, type?: string) => {
      if (type === 'number') {
        const tags: TagCollection = {
          'span.duration': {
            key: 'span.duration',
            name: 'span.duration',
            kind: FieldKind.MEASUREMENT,
            secondaryAliases: [],
          },
          'span.self_time': {
            key: 'span.self_time',
            name: 'span.self_time',
            kind: FieldKind.MEASUREMENT,
            secondaryAliases: [],
          },
        };
        return {attributes: tags, isLoading: false, secondaryAliases: {}};
      }

      if (type === 'boolean') {
        const tags: TagCollection = {
          'span.status': {
            key: 'span.status',
            name: 'span.status',
            kind: FieldKind.BOOLEAN,
          },
        };
        return {attributes: tags, isLoading: false, secondaryAliases: {}};
      }

      const tags: TagCollection = {
        'span.op': {key: 'span.op', name: 'span.op', kind: FieldKind.TAG},
        'span.description': {
          key: 'span.description',
          name: 'span.description',
          kind: FieldKind.TAG,
        },
      };

      return {attributes: tags, secondaryAliases: {}, isLoading: false};
    };

    jest
      .mocked(useTraceItemDatasetAttributes)
      .mockImplementation((_traceItemType, _options, type?) =>
        mockAttributes(_options, type)
      );
    jest
      .mocked(useSpanItemAttributes)
      .mockImplementation((_options, type?) => mockAttributes(_options, type));

    jest
      .mocked(useTraceMetricItemAttributes)
      .mockReturnValue({attributes: {}, isLoading: false, secondaryAliases: {}});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it.each([
    {dataset: WidgetType.SPANS, aggregate: 'avg(span.duration)'},
    {dataset: WidgetType.TRACEMETRICS, aggregate: 'sum(value,alpha_metric,counter,none)'},
  ])(
    'edits and persists transformations for $dataset series',
    async ({dataset, aggregate}) => {
      organization.features.push('explore-interpolation-and-smoothing');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        body: {data: []},
      });
      const {router} = render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset,
                displayType: DisplayType.LINE,
                yAxis: [aggregate, aggregate],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        (await screen.findAllByRole('button', {name: 'Add Transformation'}))[1]!
      );
      await userEvent.click(screen.getByRole('option', {name: 'Fill'}));
      await waitFor(() => {
        expect(router.location.query.transformations).toBe('[{"1":["fill(zero)"]}]');
      });
      expect(trackAnalytics).toHaveBeenCalledWith(
        'explore.visualize.transformation.added',
        expect.objectContaining({source: 'dashboards', transformation_index: 0})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Remove transformation'}));
      await waitFor(() => {
        expect(router.location.query.transformations).toBe('[{}]');
      });
    }
  );

  it.each([
    {
      name: 'disabled feature',
      enabled: false,
      dataset: WidgetType.SPANS,
      displayType: DisplayType.LINE,
    },
    {
      name: 'table',
      enabled: true,
      dataset: WidgetType.SPANS,
      displayType: DisplayType.TABLE,
    },
    {
      name: 'transactions',
      enabled: true,
      dataset: WidgetType.TRANSACTIONS,
      displayType: DisplayType.LINE,
    },
  ])('hides transformations for $name', async ({enabled, dataset, displayType}) => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization: OrganizationFixture({
          features: enabled ? ['explore-interpolation-and-smoothing'] : [],
        }),
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset,
              displayType,
              yAxis: ['avg(span.duration)'],
              field: ['avg(span.duration)'],
              transformations: '[{"0":["fill(zero)"]}]',
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Add Transformation'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('group', {name: 'Transformation 1'})
    ).not.toBeInTheDocument();
  });

  it('edits transformations for span equation series', async () => {
    organization.features.push('explore-interpolation-and-smoothing');
    const {router} = render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['count(span.duration)', 'equation|count(span.duration) * 2'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    const addButtons = await screen.findAllByRole('button', {name: 'Add Transformation'});
    expect(addButtons).toHaveLength(2);
    await userEvent.click(addButtons[1]!);
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));

    await waitFor(() => {
      expect(router.location.query.transformations).toBe('[{"1":["smooth(sma,3)"]}]');
    });
  });

  it('keeps separate transformations for metric series and equation modes', async () => {
    organization.features.push('explore-interpolation-and-smoothing');
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const {router} = render(
      <WidgetBuilderProvider>
        <TraceMetricsVisualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
              yAxis: ['sum(value,alpha_metric,counter,none)'],
              transformations: '[{"0":["fill(zero)"]}]',
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByRole('button', {name: 'Fill method'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('radio', {name: 'Equation'}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Add Transformation'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));
    await waitFor(() => {
      expect(router.location.query.transformations).toBe('[{"0":["smooth(sma,3)"]}]');
    });

    await userEvent.click(screen.getByRole('radio', {name: 'Series'}));
    expect(await screen.findByRole('button', {name: 'Fill method'})).toBeInTheDocument();
    await waitFor(() => {
      expect(router.location.query.transformations).toBe('[{"0":["fill(zero)"]}]');
    });

    await userEvent.click(screen.getByRole('radio', {name: 'Equation'}));
    expect(
      await screen.findByRole('button', {name: 'Smoothing method'})
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(router.location.query.transformations).toBe('[{"0":["smooth(sma,3)"]}]');
    });
  });

  it('restores per-filter transformations after switching through metric equation mode', async () => {
    organization.features.push('explore-interpolation-and-smoothing');
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const {router} = render(
      <WidgetBuilderProvider>
        <TraceMetricsVisualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
              yAxis: ['sum(value,alpha_metric,counter,none)'],
              query: ['environment:production', 'environment:development'],
              transformations: '[{"0":["fill(zero)"]},{"0":["smooth(sma,3)"]}]',
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );
    expect(await screen.findByRole('button', {name: 'Add Transformation'})).toBeEnabled();
    expect(screen.getByRole('button', {name: 'Fill method'})).toHaveTextContent('Zero');
    await userEvent.click(screen.getByRole('radio', {name: 'Equation'}));
    expect(
      await screen.findByRole('button', {name: 'Add Transformation'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('group', {name: 'Transformation 1'})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('radio', {name: 'Series'}));
    expect(await screen.findByRole('button', {name: 'Fill method'})).toHaveTextContent(
      'Zero'
    );
    await waitFor(() => {
      expect(router.location.query.transformations).toBe(
        '[{"0":["fill(zero)"]},{"0":["smooth(sma,3)"]}]'
      );
      expect(router.location.query.query).toEqual([
        'environment:production',
        'environment:development',
      ]);
    });
  });

  it('renders basic aggregates correctly from the URL params', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['p90(transaction.duration)', 'max(spans.db)'],
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByText('+ Add Series')).toBeInTheDocument();
    // https://github.com/typescript-eslint/typescript-eslint/issues/10722
    // eslint-disable-next-line @typescript-eslint/non-nullable-type-assertion-style
    const p90FieldRow = (await screen.findByText('p90')).closest(
      '[data-testid="field-bar"]'
    ) as HTMLElement;
    expect(p90FieldRow).toBeInTheDocument();
    expect(within(p90FieldRow).getByText('transaction.duration')).toBeInTheDocument();

    // https://github.com/typescript-eslint/typescript-eslint/issues/10722
    // eslint-disable-next-line @typescript-eslint/non-nullable-type-assertion-style
    const maxFieldRow = (await screen.findByText('max')).closest(
      '[data-testid="field-bar"]'
    ) as HTMLElement;
    expect(maxFieldRow).toBeInTheDocument();
    expect(within(maxFieldRow).getByText('spans.db')).toBeInTheDocument();
  });

  it('allows adding and deleting series', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['count()'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByRole('button', {name: 'Remove field'})).toBeDisabled();

    await userEvent.click(screen.getByRole('button', {name: 'Add Series'}));

    expect(screen.queryAllByRole('button', {name: 'Remove field'})[0]).toBeEnabled();
    await userEvent.click(screen.queryAllByRole('button', {name: 'Remove field'})[0]!);

    expect(screen.queryAllByRole('button', {name: 'Remove field'})[0]).toBeDisabled();
  });

  it('removes the column selection when the aggregate has no parameters', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['count_unique(user)'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(screen.getByRole('button', {name: 'Column Selection'})).toBeEnabled();
    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'count'}));

    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toBeEnabled();
  });

  it('adds the default value for the column selection when the aggregate has parameters', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['count(span.duration)'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p95'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toBeEnabled();
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.duration'
    );
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'p95'
    );
  });

  it('adds the correct default new series when a default is provided for series display type', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['count(resolved_issues)'],
              dataset: WidgetType.ISSUE,
              displayType: DisplayType.BAR,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(screen.queryByText('new_issues')).not.toBeInTheDocument();
    await userEvent.click(await screen.findByText('+ Add Series'));
    expect(screen.getByText('new_issues')).toBeInTheDocument();
  });

  it('maintains the selected aggregate when the column selection is changed and there are parameters', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['max(span.self_time)'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p95'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'p95'
    );
  });

  it('allows adding equations', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['count()'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Add Equation'}));

    expect(screen.getByLabelText('Equation')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Equation'));

    // Check the menu items
    const headers = screen.getAllByRole('banner');
    expect(headers[0]).toHaveTextContent('Fields');
    expect(headers[1]).toHaveTextContent('Operators');
    expect(screen.getByRole('listitem', {name: 'count()'})).toBeInTheDocument();

    // Make a selection and type in the equation
    await userEvent.click(screen.getByRole('listitem', {name: 'count()'}));
    await userEvent.type(screen.getByLabelText('Equation'), '* 2');

    expect(screen.getByLabelText('Equation')).toHaveValue('count() * 2');
  });

  it('renders a field without an aggregate in tables', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['transaction.duration'],
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('transaction.duration');
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'field'
    );
  });

  it('allows setting a field without an aggregate in tables', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['count()'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'field'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'app.in_foreground'
    );
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'field'
    );
  });

  it('automatically opens the column selection for aggregates', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['count(span.duration)'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p50'}));

    // Indicate that the column selection is open, and multiple options are available
    const option = await screen.findByRole('option', {name: 'span.duration'});
    expect(option).toBeInTheDocument();
    expect(screen.getAllByRole('option').length).toBeGreaterThan(1);
  });

  it('allows setting an equation in tables', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['count()'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Add Equation'}));
    await userEvent.click(screen.getByLabelText('Equation'));
    await userEvent.click(screen.getByRole('listitem', {name: 'count()'}));
    await userEvent.type(screen.getByLabelText('Equation'), '* 2');

    expect(screen.getByLabelText('Equation')).toHaveValue('count() * 2');
  });

  it('maintains the selected column when switching from field to aggregate', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['span.duration'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p95'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.duration'
    );
  });

  it('maintains the selected column when switching from aggregate to aggregate', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['max(span.self_time)'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p95'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
  });

  it('properly transitions between aggregates of higher to no parameter count', async () => {
    const {router} = render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['count_if(user,equals,testValue)'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'count'}));

    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'count'
    );
    await waitFor(() => {
      expect(router.location.query).toEqual(expect.objectContaining({field: 'count()'}));
    });
  });

  it('properly transitions between aggregates of higher to lower parameter count', async () => {
    const {router} = render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['count_if(user,equals,testValue)'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'count_unique'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'user'
    );
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'count_unique'
    );
    expect(screen.queryByText('is equal to')).not.toBeInTheDocument();
    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({field: 'count_unique(user)'})
      );
    });
  });

  it('adds the default values for an aggregate with 3 parameters', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              field: ['title'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'count_if'}));

    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'title'
    );
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'count_if'
    );
    expect(screen.getByText('is equal to')).toBeInTheDocument();
    expect(screen.getByDisplayValue('error')).toBeInTheDocument();
  });

  it('disables the aggregate selection for issue widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.ISSUE,
              field: ['issue.id'],
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeDisabled();
  });

  it('does not show the legend alias input for chart widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
              yAxis: ['p90(transaction.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('transaction.duration');
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('p90');
    expect(screen.queryByLabelText('Legend Alias')).not.toBeInTheDocument();
  });

  it('does not show the legend alias input for big number widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.BIG_NUMBER,
              field: ['count()'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('count');
    expect(screen.queryByLabelText('Legend Alias')).not.toBeInTheDocument();
  });

  it('does not allow for selecting individual fields in big number widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.BIG_NUMBER,
              field: ['count()'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));

    // Being unable to choose "field" in the aggregate selection means that the
    // individual field is not allowed, i.e. only aggregates appear.
    expect(screen.queryByRole('option', {name: 'field'})).not.toBeInTheDocument();
  });

  it('updates only the selected field', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.TABLE,
              field: ['p50(span.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByLabelText('Aggregate Selection')).toHaveTextContent('p50');
    expect(screen.getByLabelText('Column Selection')).toHaveTextContent('span.duration');

    // Add 3 fields
    await userEvent.click(screen.getByRole('button', {name: 'Add Column'}));
    await userEvent.click(screen.getByRole('button', {name: 'Add Column'}));
    await userEvent.click(screen.getByRole('button', {name: 'Add Column'}));

    // count() is the default aggregate when adding a field
    expect(screen.getAllByText('count')).toHaveLength(3);

    // Change the last field
    await userEvent.click(screen.getAllByText('count')[2]!);
    await userEvent.click(screen.getByRole('option', {name: 'epm'}));

    // The other fields should not be affected
    expect(screen.getByText('p50')).toBeInTheDocument();
    expect(screen.getAllByText('count')).toHaveLength(2);
    expect(screen.getAllByText('epm')).toHaveLength(1);
  });

  it('shows appropriate error messages for non-chart widget queries', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize
          error={{
            queries: [
              {
                fields: ['this field has an error'],
                aggregates: ['this aggregate has an error'],
              },
            ],
          }}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.BIG_NUMBER,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByText('this field has an error')).toBeInTheDocument();
    expect(screen.queryByText('this aggregate has an error')).not.toBeInTheDocument();
  });

  it('shows appropriate error messages for chart type widget queries', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize
          error={{
            queries: [
              {
                fields: ['this field has an error'],
                aggregates: ['this aggregate has an error'],
              },
            ],
          }}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.TRANSACTIONS, displayType: DisplayType.LINE},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByText('this aggregate has an error')).toBeInTheDocument();
    expect(screen.queryByText('this field has an error')).not.toBeInTheDocument();
  });

  it('does not throw when error.queries is a string instead of an array', async () => {
    // flattenErrors() flattens array-of-string API errors into a plain string,
    // so error.queries may arrive as a string. The component must not call .find()
    // on it.
    render(
      <WidgetBuilderProvider>
        <Visualize error={{queries: 'some validation error' as any}} />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.TRANSACTIONS, displayType: DisplayType.LINE},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    // The component should render without throwing a 'not a function' TypeError.
    // Verify no query-level error text is rendered from the string value.
    await waitFor(() => {
      expect(screen.queryByText('some validation error')).not.toBeInTheDocument();
    });
  });

  it('shows radio buttons for big number widgets when there are multiple aggregates', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.BIG_NUMBER,
              field: ['count_unique(user)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByLabelText('Aggregate Selection')).toHaveTextContent(
      'count_unique'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Add Field'}));

    // There are two radio buttons, one for each aggregate, and the last one is selected
    expect(screen.getAllByLabelText('aggregate-selector')).toHaveLength(2);
    expect(screen.getByRole('radio', {name: 'field1'})).toBeChecked();
  });

  it('shifts the selected aggregate up when it is the last one and removed', async () => {
    const {router} = render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.BIG_NUMBER,
              field: ['count_unique(1)', 'count_unique(2)', 'count_unique(3)'],
              selectedAggregate: '2',
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findByRole('radio', {name: 'field2'})).toBeChecked();
    await userEvent.click(screen.getAllByRole('button', {name: 'Remove field'})[2]!);

    // The second field is now selected, but the URL param for selectedAggregate
    // is cleared, so the last field is selected
    expect(await screen.findByRole('radio', {name: 'field1'})).toBeChecked();
    await waitFor(() => {
      expect(router.location.query).not.toHaveProperty('selectedAggregate');
    });
  });

  it('only shows the relevant options for the release dataset', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.RELEASE, field: ['crash_free_rate(session)']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('session');
    await userEvent.click(screen.getByRole('button', {name: 'Column Selection'}));
    const listbox = await screen.findAllByRole('option');
    expect(listbox).toHaveLength(2);
    expect(listbox[0]).toHaveTextContent('session');
    expect(listbox[1]).toHaveTextContent('user');
  });

  it('clears out the field when the selected aggregate has no parameters', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.ERRORS, field: ['message']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'count'}));

    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });

  it('uses the provided value for a value parameter field', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              field: ['count_if(transaction.duration,equals,300)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    // Simulate clearing and typing a new value from the user
    await userEvent.type(
      screen.getByDisplayValue('300'),
      '{backspace}{backspace}{backspace}400'
    );

    // Unfocus the field
    await userEvent.tab();

    expect(await screen.findByDisplayValue('400')).toBeInTheDocument();
  });

  it('restricts deleting the last aggregate in release health widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.RELEASE,
              field: ['crash_free_rate(session)', 'environment'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    const removeButtons = await screen.findAllByRole('button', {name: 'Remove field'});
    expect(removeButtons).toHaveLength(2);
    expect(removeButtons[0]).toBeDisabled();
    expect(removeButtons[1]).toBeEnabled();
  });

  it('shows a text box and removes the column selection for apdex', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.TRANSACTIONS, field: ['apdex(3000)']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('apdex');
    expect(screen.getByRole('textbox', {name: 'Numeric Input'})).toHaveValue('3000');
    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });

  it('does not allow for deleting the only field or aggregate when there is an equation', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              field: ['equation|count()+1', 'count()'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    const removeButtons = await screen.findAllByRole('button', {name: 'Remove field'});
    expect(removeButtons[0]).toBeEnabled();
    expect(removeButtons[1]).toBeDisabled();
  });

  it('shows draggable button when there is more than one field on non big number widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              field: ['transaction.duration', 'transaction.id'],
              displayType: DisplayType.TABLE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(await screen.findAllByRole('button', {name: 'Drag to reorder'})).toHaveLength(
      2
    );
  });

  it('moves transformations with their series when series are reordered', async () => {
    // dnd-kit's keyboard sensor needs distinct element positions to find a drop target
    const rectSpy = jest
      .spyOn(Element.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: Element) {
        const siblings = this.parentElement
          ? Array.from(this.parentElement.children)
          : [];
        const top = Math.max(siblings.indexOf(this), 0) * 50;
        return DOMRect.fromRect({x: 0, y: top, width: 300, height: 40});
      });
    const {router} = render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['avg(span.duration)', 'count(span.duration)'],
              transformations: '[{"0":["fill(zero)"]}]',
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    const [firstHandle] = await screen.findAllByRole('button', {name: 'Drag to reorder'});
    act(() => firstHandle!.focus());
    await userEvent.keyboard(' ');
    await userEvent.keyboard('{ArrowDown}{ArrowDown}');
    await userEvent.keyboard(' ');

    await waitFor(() => {
      expect(router.location.query.yAxis).toEqual([
        'count(span.duration)',
        'avg(span.duration)',
      ]);
    });
    expect(router.location.query.transformations).toBe('[{"1":["fill(zero)"]}]');
    rectSpy.mockRestore();
  });

  it('allows for selecting a column from the aggregate dropdown', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.ERRORS, field: ['count()']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'message'}));

    // Component automatically populates the selection as a column
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'field'
    );
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'message'
    );
  });

  it('shows the correct aggregate options for release dataset', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.RELEASE, field: ['crash_free_rate(session)']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    expect(screen.getByRole('option', {name: 'release'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'environment'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'project'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'session.status'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'user'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'session'})).not.toBeInTheDocument();
  });

  it('adds a separate field when only one function field is present on release tables', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {dataset: WidgetType.RELEASE, field: ['crash_free_rate(session)']},
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'release'}));

    expect(screen.getAllByRole('button', {name: 'Column Selection'})).toHaveLength(2);
    expect(
      screen.getAllByRole('button', {name: 'Column Selection'})[0]
    ).toHaveTextContent('release');
    expect(
      screen.getAllByRole('button', {name: 'Column Selection'})[1]
    ).toHaveTextContent('session');

    expect(
      screen.getAllByRole('button', {name: 'Aggregate Selection'})[1]
    ).toHaveTextContent('crash_free_rate');
  });

  it('shows all of the fields as columns but disables the ones that are not valid for the aggregate', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.TABLE,
              field: ['p50(span.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Column Selection'}));
    // Assert options that are strings, not typically valid for p50, are rendered but disabled
    expect(screen.getByRole('option', {name: 'span.op'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'span.op'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    const options = screen.getAllByText('string');
    expect(options.length).toBeGreaterThan(1);
    expect(
      new Set(options.map(option => option.closest('li')?.getAttribute('aria-disabled')))
    ).toEqual(new Set(['true']));
  });

  describe('spans', () => {
    beforeEach(() => {
      jest
        .mocked(useTraceItemDatasetAttributes)
        .mockImplementation((_traceItemType, _options, type?) => {
          if (type === 'number') {
            return {
              attributes: {
                'span.duration': {
                  key: 'span.duration',
                  name: 'span.duration',
                  kind: 'measurement',
                },
                'tags[anotherNumericTag,number]': {
                  key: 'anotherNumericTag',
                  name: 'anotherNumericTag',
                  kind: 'measurement',
                },
              } as TagCollection,
              secondaryAliases: {},
              isLoading: false,
            };
          }

          if (type === 'boolean') {
            return {attributes: {}, isLoading: false, secondaryAliases: {}};
          }

          return {
            attributes: {
              'span.description': {
                key: 'span.description',
                name: 'span.description',
                kind: 'tag',
              },
            } as TagCollection,
            secondaryAliases: {},
            isLoading: false,
          };
        });
    });

    it('shows numeric tags as primary options for chart widgets', async () => {
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.LINE,
                yAxis: ['p90(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Column Selection'})
      );

      const listbox = await screen.findByRole('listbox', {name: 'Column Selection'});
      expect(within(listbox).getByText('anotherNumericTag')).toBeInTheDocument();
      expect(
        within(listbox).getByRole('option', {name: 'span.description'})
      ).toHaveAttribute('aria-disabled', 'true');
    });

    it('shows the correct aggregate options', async () => {
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.LINE,
                yAxis: ['count(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Aggregate Selection'})
      );

      // count has two entries because it's already selected
      // and in the dropdown
      expect(screen.getAllByText('count')).toHaveLength(2);
      expect(screen.getByText('avg')).toBeInTheDocument();
      expect(screen.getByText('max')).toBeInTheDocument();
      expect(screen.getByText('min')).toBeInTheDocument();
      expect(screen.getByText('p50')).toBeInTheDocument();
      expect(screen.getByText('p75')).toBeInTheDocument();
      expect(screen.getByText('p90')).toBeInTheDocument();
      expect(screen.getByText('p95')).toBeInTheDocument();
      expect(screen.getByText('p99')).toBeInTheDocument();
      expect(screen.getByText('p100')).toBeInTheDocument();
      expect(screen.getByText('sum')).toBeInTheDocument();
    });

    it('shows the correct column options for the aggregate field type', async () => {
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                field: ['p90(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Column Selection'})
      );

      const listbox = await screen.findByRole('listbox', {name: 'Column Selection'});
      expect(within(listbox).getByText('span.duration')).toBeInTheDocument();
      expect(within(listbox).getByText('anotherNumericTag')).toBeInTheDocument();
    });

    it('shows the saved column in the trigger even when missing from attributes', async () => {
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                // The saved column argument is not returned by the attributes call
                field: ['p90(my.missing.field)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      // The column dropdown should reflect the saved state instead of "None"
      expect(
        await screen.findByRole('button', {name: 'Column Selection'})
      ).toHaveTextContent('my.missing.field');
    });

    it('shows the correct column options for the non-aggregate field type', async () => {
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                field: ['span.duration'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Column Selection'})
      );

      const listbox = await screen.findByRole('listbox', {name: 'Column Selection'});
      expect(within(listbox).getByText('span.duration')).toBeInTheDocument();
      expect(within(listbox).getByText('span.description')).toBeInTheDocument();
    });

    it('fetches additional attributes from the server while typing in the column dropdown', async () => {
      // Mock a search-aware attributes endpoint: the cold-start attribute is only
      // returned when the dropdown forwards a matching search term, mirroring the
      // capped initial `/attributes` response in production.
      jest
        .mocked(useTraceItemDatasetAttributes)
        .mockImplementation((_traceItemType, options, type?) => {
          if (type === 'number') {
            const searched =
              options?.enabled && options?.search?.includes('cold')
                ? {
                    'measurements.app_start_cold': {
                      key: 'measurements.app_start_cold',
                      name: 'measurements.app_start_cold',
                      kind: 'measurement',
                    },
                  }
                : {};
            return {
              attributes: {
                'span.duration': {
                  key: 'span.duration',
                  name: 'span.duration',
                  kind: 'measurement',
                },
                ...searched,
              } as TagCollection,
              secondaryAliases: {},
              isLoading: false,
            };
          }

          if (type === 'boolean') {
            return {attributes: {}, secondaryAliases: {}, isLoading: false};
          }

          return {
            attributes: {
              'span.description': {
                key: 'span.description',
                name: 'span.description',
                kind: 'tag',
              },
            } as TagCollection,
            secondaryAliases: {},
            isLoading: false,
          };
        });

      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization: OrganizationFixture({features: ['visibility-explore-view']}),
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                field: ['span.duration'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Column Selection'})
      );

      // The attribute is not part of the initial response.
      expect(screen.queryByText('measurements.app_start_cold')).not.toBeInTheDocument();

      // Typing forwards the search to the attributes endpoint and the newly
      // fetched attribute shows up as an option.
      await userEvent.type(screen.getByPlaceholderText('Search…'), 'cold');
      expect(await screen.findByText('measurements.app_start_cold')).toBeInTheDocument();

      // Closing and reopening resets the search, so the previously fetched
      // attribute should not linger in the options when there is no query.
      await userEvent.keyboard('{Escape}');
      await waitFor(() => {
        expect(
          screen.queryByRole('listbox', {name: 'Column Selection'})
        ).not.toBeInTheDocument();
      });
      await userEvent.click(screen.getByRole('button', {name: 'Column Selection'}));
      const reopenedListbox = await screen.findByRole('listbox', {
        name: 'Column Selection',
      });
      await waitFor(() => {
        expect(within(reopenedListbox).getByText('span.duration')).toBeInTheDocument();
      });
      expect(
        within(reopenedListbox).queryByText('measurements.app_start_cold')
      ).not.toBeInTheDocument();
    });

    it('matches searched attributes by key even when the display label differs', async () => {
      // The attribute's display label ("Cold Start") does not contain the
      // queried substring, but its key does. The dropdown filter must score on
      // the key so the server match is not dropped client-side.
      jest
        .mocked(useTraceItemDatasetAttributes)
        .mockImplementation((_traceItemType, options, type?) => {
          if (type === 'number') {
            const searched =
              options?.enabled && options?.search?.includes('app_start')
                ? {
                    'measurements.app_start_cold': {
                      key: 'measurements.app_start_cold',
                      name: 'Cold Start',
                      kind: 'measurement',
                    },
                  }
                : {};
            return {
              attributes: {
                'span.duration': {
                  key: 'span.duration',
                  name: 'span.duration',
                  kind: 'measurement',
                },
                ...searched,
              } as TagCollection,
              secondaryAliases: {},
              isLoading: false,
            };
          }

          if (type === 'boolean') {
            return {attributes: {}, secondaryAliases: {}, isLoading: false};
          }

          return {
            attributes: {
              'span.description': {
                key: 'span.description',
                name: 'span.description',
                kind: 'tag',
              },
            } as TagCollection,
            secondaryAliases: {},
            isLoading: false,
          };
        });

      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization: OrganizationFixture({features: ['visibility-explore-view']}),
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                field: ['span.duration'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Column Selection'})
      );

      // Searching by the key surfaces the attribute even though its label is
      // "Cold Start".
      await userEvent.type(screen.getByPlaceholderText('Search…'), 'app_start');
      expect(await screen.findByText('Cold Start')).toBeInTheDocument();
    });

    it('differentiates between function and column values in selection', async () => {
      jest
        .mocked(useTraceItemDatasetAttributes)
        .mockImplementation((_traceItemType, _options, type?) => {
          if (type === 'number') {
            return {
              attributes: {
                'tags[count,number]': {key: 'count', name: 'count', kind: 'measurement'},
              } as TagCollection,
              secondaryAliases: {},
              isLoading: false,
            };
          }

          if (type === 'boolean') {
            return {attributes: {}, secondaryAliases: {}, isLoading: false};
          }

          return {
            attributes: {
              count: {key: 'count', name: 'count', kind: 'tag'},
            } as TagCollection,
            secondaryAliases: {},
            isLoading: false,
          };
        });
      render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                field: ['count(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      // Only one count option should be shown as selected
      expect(
        await screen.findByRole('button', {name: 'Aggregate Selection'})
      ).toHaveTextContent(/^count$/);
    });

    it('adds equations', async () => {
      const {router} = render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                yAxis: ['count(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'Add Equation'}));

      expect(screen.getByLabelText('Enter an equation')).toBeInTheDocument();

      const input = screen.getByRole('combobox', {name: 'Add a term'});
      expect(input).toBeInTheDocument();

      await userEvent.click(input);
      await userEvent.type(input, 'avg(');

      expect(
        await screen.findByRole('row', {name: 'avg(span.duration)'})
      ).toBeInTheDocument();

      await waitFor(() => {
        expect(screen.getByLabelText('Select an attribute')).toHaveFocus();
      });
      await userEvent.type(input, '{ArrowDown}{Enter}');

      await waitFor(() => {
        expect(router.location.query).toEqual(
          expect.objectContaining({field: 'equation|( avg(span.duration)'})
        );
      });
    });

    it('adds equations line chart', async () => {
      const {router} = render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.SPANS,
                displayType: DisplayType.TABLE,
                yAxis: ['count(span.duration)'],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'Add Equation'}));

      expect(screen.getByLabelText('Enter an equation')).toBeInTheDocument();

      const input = screen.getByRole('combobox', {name: 'Add a term'});
      expect(input).toBeInTheDocument();

      await userEvent.click(input);
      await userEvent.type(input, 'avg(');

      expect(
        await screen.findByRole('row', {name: 'avg(span.duration)'})
      ).toBeInTheDocument();

      await waitFor(() => {
        expect(screen.getByLabelText('Select an attribute')).toHaveFocus();
      });
      await userEvent.type(input, '{ArrowDown}{Enter}');

      await waitFor(() => {
        expect(router.location.query).toEqual(
          expect.objectContaining({field: 'equation|( avg(span.duration)'})
        );
      });
    });
  });

  it('disables changing visualize fields for count', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['count(span.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();
    expect(await screen.findByRole('button', {name: 'Column Selection'})).toBeDisabled();
  });

  it('changes to count(span.duration) when using count', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['avg(span.self_time)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();

    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'avg'
    );
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'count'}));
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'count'
    );
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'spans'
    );
    expect(await screen.findByRole('button', {name: 'Column Selection'})).toBeDisabled();
  });

  it('disables changing visualize fields for epm', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['epm()'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();
    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });

  it('disables changing visualize fields for failure_rate', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['failure_rate()'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();
    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });

  it('changes to epm() when using epm', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['avg(span.self_time)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();

    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'avg'
    );
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'epm'}));
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'epm'
    );
    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });
  it('changes to failure_rate() when using failure_rate', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['avg(span.self_time)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();

    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'avg'
    );
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Aggregate Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'failure_rate'}));
    expect(screen.getByRole('button', {name: 'Aggregate Selection'})).toHaveTextContent(
      'failure_rate'
    );
    expect(
      screen.queryByRole('button', {name: 'Column Selection'})
    ).not.toBeInTheDocument();
  });

  it('shows a per-series filter search bar for spans aggregates', async () => {
    render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['avg(span.duration)'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    expect(
      await screen.findByPlaceholderText(SERIES_FILTER_PLACEHOLDER)
    ).toBeInTheDocument();
  });

  it('loads Explore-style _if aggregates into base dropdowns with a filter', async () => {
    render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['avg_if(`span.op:db`,span.self_time)'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('avg');
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.self_time'
    );
    expect(screen.getByText('span.op')).toBeInTheDocument();
  });

  it('applies visualize filters as _if aggregates', async () => {
    const {router} = render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['avg(span.duration)'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    const filterInput = await screen.findByPlaceholderText(SERIES_FILTER_PLACEHOLDER);
    await userEvent.click(filterInput);
    await userEvent.paste('span.op:db');
    await userEvent.keyboard('{Enter}');

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({yAxis: 'avg_if(`span.op:db`,span.duration)'})
      );
    });
  });

  it('preserves field aliases when applying a series filter', async () => {
    const {router} = render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.TABLE,
            field: ['{"field":"avg(span.duration)","alias":"Latency"}'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    const filterInput = await screen.findByPlaceholderText(SERIES_FILTER_PLACEHOLDER);
    await userEvent.click(filterInput);
    await userEvent.paste('span.op:db');
    await userEvent.keyboard('{Enter}');

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({
          field: '{"field":"avg_if(`span.op:db`,span.duration)","alias":"Latency"}',
        })
      );
    });
  });

  it('hides the filter search bar for no-argument spans aggregates', async () => {
    render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['failure_rate()'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('failure_rate');
    expect(
      screen.queryByPlaceholderText(SERIES_FILTER_PLACEHOLDER)
    ).not.toBeInTheDocument();
  });

  it('preserves the series filter when changing the column', async () => {
    const {router} = render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['avg_if(`span.op:db`,span.duration)'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Column Selection'}));
    await userEvent.click(screen.getByRole('option', {name: 'span.self_time'}));

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({yAxis: 'avg_if(`span.op:db`,span.self_time)'})
      );
    });
  });

  it('preserves the series filter when changing the aggregate', async () => {
    const {router} = render(<Visualize />, {
      additionalWrapper: WidgetBuilderProvider,
      organization,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            dataset: WidgetType.SPANS,
            displayType: DisplayType.LINE,
            yAxis: ['avg_if(`span.op:db`,span.duration)'],
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'p95'}));

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({yAxis: 'p95_if(`span.op:db`,span.duration)'})
      );
    });
  });

  it('defaults count_unique argument to span.op', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['count(span.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toBeEnabled();

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('count');
    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('spans');

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'count_unique'}));

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('count_unique');
    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('span.op');

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'avg'}));

    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('avg');
    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('span.duration');

    await userEvent.click(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'count_unique'}));
    expect(
      await screen.findByRole('button', {name: 'Aggregate Selection'})
    ).toHaveTextContent('count_unique');
    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('span.op');
  });

  it('disables visualize step when dataset is transactions', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
              yAxis: ['p95(transaction.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    // The dropdowns should be disabled
    const aggregateSelect = await screen.findByRole('button', {
      name: 'Aggregate Selection',
    });
    expect(aggregateSelect).toBeDisabled();

    const columnSelect = await screen.findByRole('button', {name: 'Column Selection'});
    expect(columnSelect).toBeDisabled();
  });

  it('enables visualize step for non-transaction datasets', async () => {
    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['p95(span.duration)'],
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    const aggregateSelect = await screen.findByRole('button', {
      name: 'Aggregate Selection',
    });
    expect(aggregateSelect).toBeEnabled();

    const columnSelect = await screen.findByRole('button', {name: 'Column Selection'});
    expect(columnSelect).toBeEnabled();
  });

  it('duplicates the last y-axis when adding a series for trace metrics timeseries chart', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'metric.name': 'alpha_metric',
            'metric.type': 'counter',
            'count(metric.name)': 1,
          },
        ],
      },
    });

    render(
      <WidgetBuilderProvider>
        <Visualize />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['sum(value,alpha_metric,counter,none)'],
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
            },
          },
          route: DASHBOARD_WIDGET_BUILDER_ROUTE,
        },
      }
    );

    // Wait for the initial aggregate selector to render
    const initialAggregateSelectors = await screen.findAllByRole('button', {
      name: 'Aggregate Selection',
    });
    expect(initialAggregateSelectors).toHaveLength(1);
    expect(initialAggregateSelectors[0]).toHaveTextContent('sum');

    // Click "Add Series"
    await userEvent.click(screen.getByRole('button', {name: 'Add Series'}));

    const metricSelectors = await screen.findAllByRole('button', {name: 'alpha_metric'});
    expect(metricSelectors).toHaveLength(2);
    expect(metricSelectors[0]).toHaveTextContent('alpha_metric');
    expect(metricSelectors[1]).toHaveTextContent('alpha_metric');

    // Should now have two aggregate selectors, both showing 'sum' (duplicated from last)
    const aggregateSelectors = await screen.findAllByRole('button', {
      name: 'Aggregate Selection',
    });
    expect(aggregateSelectors).toHaveLength(2);
    expect(aggregateSelectors[0]).toHaveTextContent('sum');
    expect(aggregateSelectors[1]).toHaveTextContent('sum');
  });

  it('uses the attribute selector for group-by columns in trace metrics tables', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'metric.name': 'alpha_metric',
            'metric.type': 'counter',
            'count(metric.name)': 1,
          },
        ],
      },
    });

    render(<Visualize />, {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            field: ['span.op', 'sum(value,alpha_metric,counter,none)'],
            dataset: WidgetType.TRACEMETRICS,
            displayType: DisplayType.TABLE,
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    expect(await screen.findByRole('button', {name: 'alpha_metric'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
      'span.op'
    );
  });

  it('explains why adding a column is disabled at the metric cap', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'metric.name': 'alpha_metric',
            'metric.type': 'counter',
            'count(metric.name)': 1,
          },
        ],
      },
    });

    render(<Visualize />, {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            field: Array.from(
              {length: MAX_METRICS_ALLOWED},
              () => 'sum(value,alpha_metric,counter,none)'
            ),
            dataset: WidgetType.TRACEMETRICS,
            displayType: DisplayType.TABLE,
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    const addColumn = await screen.findByRole('button', {name: 'Add Column'});
    // The tooltip keeps the button hoverable, so it is aria-disabled instead
    expect(addColumn).toHaveAttribute('aria-disabled', 'true');

    await userEvent.hover(addColumn);
    expect(
      await screen.findByText(
        `A widget can have up to ${MAX_METRICS_ALLOWED} metrics and equations.`
      )
    ).toBeInTheDocument();
  });

  it('lets users switch trace metrics table columns between aggregates and fields', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'metric.name': 'alpha_metric',
            'metric.type': 'counter',
            'count(metric.name)': 1,
          },
        ],
      },
    });

    const {router} = render(<Visualize />, {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
          query: {
            field: [
              'sum(value,alpha_metric,counter,none)',
              'sum(value,alpha_metric,counter,none)',
            ],
            dataset: WidgetType.TRACEMETRICS,
            displayType: DisplayType.TABLE,
          },
        },
        route: DASHBOARD_WIDGET_BUILDER_ROUTE,
      },
    });

    await userEvent.click(
      (await screen.findAllByRole('button', {name: 'alpha_metric'}))[0]!
    );
    await userEvent.click(await screen.findByRole('option', {name: 'field'}));

    expect(
      await screen.findByRole('button', {name: 'Column Selection'})
    ).toHaveTextContent('span.description');
    expect(await screen.findByRole('listbox')).toBeInTheDocument();
    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({
          field: ['span.description', 'sum(value,alpha_metric,counter,none)'],
        })
      );
    });

    await userEvent.click(screen.getByRole('button', {name: 'field'}));
    await userEvent.click(await screen.findByRole('option', {name: 'alpha_metric'}));

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({
          field: [
            'sum(value,alpha_metric,counter,none)',
            'sum(value,alpha_metric,counter,none)',
          ],
        })
      );
    });
  });

  describe('trace metrics unified list', () => {
    const SUM_ALPHA = 'sum(value,alpha_metric,counter,none)';
    const SUM_BETA = 'sum(value,beta_metric,counter,none)';
    let unifiedOrganization: Organization;

    beforeEach(() => {
      unifiedOrganization = OrganizationFixture({
        features: ['dashboards-trace-metrics-unified-visualize'],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        body: {
          data: [
            {
              'metric.name': 'alpha_metric',
              'metric.type': 'counter',
              'count(metric.name)': 1,
            },
            {
              'metric.name': 'beta_metric',
              'metric.type': 'counter',
              'count(metric.name)': 1,
            },
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-items/attributes/',
        body: [],
      });
    });

    function renderUnifiedQuery(query: Record<string, string | string[]>) {
      return render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization: unifiedOrganization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {dataset: WidgetType.TRACEMETRICS, ...query},
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );
    }

    function renderUnified(yAxis: string[]) {
      return renderUnifiedQuery({displayType: DisplayType.LINE, yAxis});
    }

    it('lists aggregates and equations together without the mode toggle', async () => {
      renderUnified([SUM_ALPHA, `equation|${SUM_ALPHA} / ${SUM_BETA}`]);

      expect(
        await screen.findByRole('button', {name: 'Hide series A'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('radio', {name: 'Equation'})).not.toBeInTheDocument();

      expect(screen.getByTestId('hidden-metric-row')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Show series B'})).toBeInTheDocument();
      expect(screen.getByLabelText('Row ƒ1')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Add Equation'})).toBeInTheDocument();
    });

    it('adds a metric row after an equation instead of copying the equation', async () => {
      const {router} = renderUnified([SUM_ALPHA, `equation|${SUM_ALPHA} * 2`]);

      await userEvent.click(await screen.findByRole('button', {name: 'Add Series'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_ALPHA,
          `equation|${SUM_ALPHA} * 2`,
          SUM_ALPHA,
        ]);
      });
    });

    it('does not default a new row to a hidden metric', async () => {
      const {router} = renderUnified([`equation|${SUM_ALPHA} * 2`]);
      expect(await screen.findByTestId('hidden-metric-row')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Add Series'}));

      // alpha_metric is first in the list but only lives in the equation
      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          `equation|${SUM_ALPHA} * 2`,
          SUM_BETA,
        ]);
      });
      expect(screen.getByTestId('hidden-metric-row')).toBeInTheDocument();
    });

    it('disables adding series and equations at the metric cap', async () => {
      const aggregates = Array.from({length: MAX_METRICS_ALLOWED - 1}, (_, i) =>
        i % 2 === 0 ? SUM_ALPHA : SUM_BETA
      );
      renderUnified([...aggregates, `equation|${SUM_ALPHA} * 2`]);

      // The tooltip keeps the buttons hoverable, so they are aria-disabled instead
      const addSeries = await screen.findByRole('button', {name: 'Add Series'});
      expect(addSeries).toHaveAttribute('aria-disabled', 'true');
      const addEquation = screen.getByRole('button', {name: 'Add Equation'});
      expect(addEquation).toHaveAttribute('aria-disabled', 'true');

      await userEvent.hover(addEquation);
      expect(
        await screen.findByText(
          `A widget can have up to ${MAX_METRICS_ALLOWED} metrics and equations.`
        )
      ).toBeInTheDocument();
    });

    it('disables showing a hidden series at the metric cap', async () => {
      const aggregates = Array.from({length: MAX_METRICS_ALLOWED - 1}, () => SUM_ALPHA);
      renderUnified([...aggregates, `equation|${SUM_BETA} * 2`]);

      const show = await screen.findByRole('button', {name: 'Show series J'});
      expect(show).toHaveAttribute('aria-disabled', 'true');

      await userEvent.hover(show);
      expect(
        await screen.findByText(
          `A widget can have up to ${MAX_METRICS_ALLOWED} metrics and equations.`
        )
      ).toBeInTheDocument();
    });

    it('adds an equation row', async () => {
      const {router} = renderUnified([SUM_ALPHA]);

      await userEvent.click(await screen.findByRole('button', {name: 'Add Equation'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([SUM_ALPHA, 'equation|']);
      });
      expect(screen.getByLabelText('Row ƒ1')).toBeInTheDocument();
    });

    it('hides a series an equation uses instead of deleting it', async () => {
      const {router} = renderUnified([SUM_ALPHA, SUM_BETA, `equation|${SUM_ALPHA} * 2`]);
      const hideToggle = await screen.findByRole('button', {name: 'Hide series A'});
      expect(screen.getByLabelText('Row B')).toBeInTheDocument();

      const removeButtons = screen.getAllByRole('button', {name: 'Remove field'});
      expect(removeButtons[0]).toBeDisabled();
      expect(removeButtons[1]).toBeEnabled();

      await userEvent.click(hideToggle);

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_BETA,
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
      expect(await screen.findByTestId('hidden-metric-row')).toBeInTheDocument();
    });

    it('keeps the row labels in place when hiding a series', async () => {
      const {router} = renderUnified([
        SUM_ALPHA,
        SUM_BETA,
        `equation|${SUM_ALPHA} + ${SUM_BETA}`,
      ]);

      await userEvent.click(await screen.findByRole('button', {name: 'Hide series A'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_BETA,
          `equation|${SUM_ALPHA} + ${SUM_BETA}`,
        ]);
      });
      expect(trackAnalytics).toHaveBeenCalledWith(
        'dashboards_views.widget_builder.change',
        expect.objectContaining({field: 'visualize.toggleRowVisibility', value: 'hide'})
      );
      expect(
        await screen.findByRole('button', {name: 'Show series A'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Hide series B'})).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Show series A'}));
      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_ALPHA,
          SUM_BETA,
          `equation|${SUM_ALPHA} + ${SUM_BETA}`,
        ]);
      });
      expect(trackAnalytics).toHaveBeenCalledWith(
        'dashboards_views.widget_builder.change',
        expect.objectContaining({field: 'visualize.toggleRowVisibility', value: 'show'})
      );
    });

    it('explains why a hidden series cannot be deleted', async () => {
      renderUnified([`equation|${SUM_BETA} * 2`]);

      const hiddenRow = await screen.findByTestId('hidden-metric-row');
      const removeButton = within(hiddenRow).getByRole('button', {name: 'Remove field'});
      expect(removeButton).toHaveAttribute('aria-disabled', 'true');

      await userEvent.hover(removeButton);
      expect(
        await screen.findByText(
          'This series is used in an equation. Remove it from the equation to delete it.'
        )
      ).toBeInTheDocument();
    });

    it('follows a row in the equation when its metric changes', async () => {
      const {router} = renderUnified([
        SUM_ALPHA,
        SUM_ALPHA,
        `equation|${SUM_ALPHA} + ${SUM_ALPHA}`,
      ]);
      await screen.findByRole('button', {name: 'Hide series A'});

      // The equation reads A + A, so it follows A to beta_metric.
      await userEvent.click(screen.getAllByRole('button', {name: 'alpha_metric'})[0]!);
      await userEvent.click(await screen.findByRole('option', {name: 'beta_metric'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_BETA,
          SUM_ALPHA,
          `equation|${SUM_BETA} + ${SUM_BETA}`,
        ]);
      });
    });

    it('lets a row used by an equation switch to a rate aggregate', async () => {
      const PER_SECOND_ALPHA = 'per_second(value,alpha_metric,counter,none)';
      const {router} = renderUnified([
        SUM_ALPHA,
        SUM_BETA,
        `equation|${SUM_ALPHA} / ${SUM_BETA}`,
      ]);
      await screen.findByRole('button', {name: 'Hide series A'});

      await userEvent.click(
        screen.getAllByRole('button', {name: 'Aggregate Selection'})[0]!
      );
      await userEvent.click(await screen.findByRole('option', {name: 'per_second'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          PER_SECOND_ALPHA,
          SUM_BETA,
          `equation|${PER_SECOND_ALPHA} / ${SUM_BETA}`,
        ]);
      });
    });

    it('keeps labels with their rows when series are reordered', async () => {
      // dnd-kit's keyboard sensor needs distinct element positions to find a drop target
      jest.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
        this: Element
      ) {
        const siblings = this.parentElement
          ? Array.from(this.parentElement.children)
          : [];
        const top = Math.max(siblings.indexOf(this), 0) * 50;
        return DOMRect.fromRect({x: 0, y: top, width: 300, height: 40});
      });
      const {router} = renderUnified([
        SUM_ALPHA,
        SUM_BETA,
        `equation|${SUM_ALPHA} - ${SUM_BETA}`,
      ]);

      const [firstHandle] = await screen.findAllByRole('button', {
        name: 'Drag to reorder',
      });
      act(() => firstHandle!.focus());
      await userEvent.keyboard(' ');
      await userEvent.keyboard('{ArrowDown}{ArrowDown}');
      await userEvent.keyboard(' ');

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_BETA,
          SUM_ALPHA,
          `equation|${SUM_ALPHA} - ${SUM_BETA}`,
        ]);
      });
      const hideButtons = screen.getAllByRole('button', {name: /Hide series/});
      expect(hideButtons.map(button => button.getAttribute('aria-label'))).toEqual([
        'Hide series B',
        'Hide series A',
      ]);
    });

    it('loads an equation saved before the rows it uses without hidden rows', async () => {
      renderUnified([`equation|${SUM_ALPHA} + ${SUM_BETA}`, SUM_ALPHA, SUM_BETA]);

      expect(await screen.findByLabelText('Row ƒ1')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Hide series A'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Hide series B'})).toBeInTheDocument();
      expect(screen.queryByTestId('hidden-metric-row')).not.toBeInTheDocument();
    });

    it('keeps a hidden row after the equation when the last row is hidden', async () => {
      const {router} = renderUnified([`equation|${SUM_ALPHA} * 2`, SUM_ALPHA]);

      await userEvent.click(await screen.findByRole('button', {name: 'Hide series A'}));
      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
      expect(screen.getByTestId('hidden-metric-row')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Show series A'}));
      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          `equation|${SUM_ALPHA} * 2`,
          SUM_ALPHA,
        ]);
      });
    });

    it('keeps a hidden row and its label through a reorder', async () => {
      // dnd-kit's keyboard sensor needs distinct element positions to find a drop target
      jest.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
        this: Element
      ) {
        const siblings = this.parentElement
          ? Array.from(this.parentElement.children)
          : [];
        const top = Math.max(siblings.indexOf(this), 0) * 50;
        return DOMRect.fromRect({x: 0, y: top, width: 300, height: 40});
      });
      const {router} = renderUnified([
        SUM_ALPHA,
        SUM_BETA,
        `equation|${SUM_ALPHA} + ${SUM_BETA}`,
      ]);

      await userEvent.click(await screen.findByRole('button', {name: 'Hide series B'}));
      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_ALPHA,
          `equation|${SUM_ALPHA} + ${SUM_BETA}`,
        ]);
      });

      // Hidden rows have no drag handle, so the second handle is the equation's.
      const handles = screen.getAllByRole('button', {name: 'Drag to reorder'});
      expect(handles).toHaveLength(2);
      act(() => handles[1]!.focus());
      await userEvent.keyboard(' ');
      await userEvent.keyboard('{ArrowUp}{ArrowUp}');
      await userEvent.keyboard(' ');

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          `equation|${SUM_ALPHA} + ${SUM_BETA}`,
          SUM_ALPHA,
        ]);
      });
      expect(screen.getByRole('button', {name: 'Hide series A'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Show series B'})).toBeInTheDocument();
    });

    it('rewrites the equation when a hidden row changes metric', async () => {
      const {router} = renderUnified([SUM_ALPHA, `equation|${SUM_BETA} * 2`]);

      const hiddenRow = await screen.findByTestId('hidden-metric-row');
      await userEvent.click(within(hiddenRow).getByRole('button', {name: 'beta_metric'}));
      await userEvent.click(await screen.findByRole('option', {name: 'alpha_metric'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_ALPHA,
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
      expect(screen.getByRole('button', {name: 'Show series B'})).toBeInTheDocument();
    });

    it('drops a hidden row when the only equation using it is deleted', async () => {
      const {router} = renderUnified([SUM_ALPHA, `equation|${SUM_BETA} * 2`]);
      await screen.findByTestId('hidden-metric-row');

      // Remove buttons: row A, hidden row B (disabled), equation.
      const removeButtons = screen.getAllByRole('button', {name: 'Remove field'});
      expect(removeButtons).toHaveLength(3);
      await userEvent.click(removeButtons[2]!);

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([SUM_ALPHA]);
      });
      expect(screen.queryByTestId('hidden-metric-row')).not.toBeInTheDocument();
    });

    it('keeps a hidden row another equation still uses', async () => {
      const {router} = renderUnified([
        SUM_ALPHA,
        `equation|${SUM_BETA} * 2`,
        `equation|${SUM_BETA} + ${SUM_ALPHA}`,
      ]);
      expect(await screen.findAllByTestId('hidden-metric-row')).toHaveLength(1);

      // Remove buttons: row A, hidden row B, equation 1, equation 2.
      await userEvent.click(screen.getAllByRole('button', {name: 'Remove field'})[2]!);

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_ALPHA,
          `equation|${SUM_BETA} + ${SUM_ALPHA}`,
        ]);
      });
      expect(screen.getByTestId('hidden-metric-row')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Show series B'})).toBeInTheDocument();
    });

    it('labels only aggregates and equations in a table with a group by column', async () => {
      const {router} = render(
        <WidgetBuilderProvider>
          <Visualize />
        </WidgetBuilderProvider>,
        {
          organization: unifiedOrganization,
          initialRouterConfig: {
            location: {
              pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
              query: {
                dataset: WidgetType.TRACEMETRICS,
                displayType: DisplayType.TABLE,
                field: ['transaction', SUM_ALPHA, `equation|${SUM_ALPHA} * 2`],
              },
            },
            route: DASHBOARD_WIDGET_BUILDER_ROUTE,
          },
        }
      );

      expect(
        await screen.findByRole('button', {name: 'Hide series A'})
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Row ƒ1')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Column Selection'})).toHaveTextContent(
        'transaction'
      );
      expect(screen.queryByLabelText('Row B')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Hide series A'}));
      await waitFor(() => {
        expect(decodeList(router.location.query.field)).toEqual([
          'transaction',
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
    });

    it('keeps the big number selection on the same row when a hidden row is shown', async () => {
      const {router} = renderUnifiedQuery({
        displayType: DisplayType.BIG_NUMBER,
        field: [SUM_BETA, `equation|${SUM_ALPHA} * 2`],
        selectedAggregate: '1',
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Show series B'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.field)).toEqual([
          SUM_BETA,
          SUM_ALPHA,
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
      expect(router.location.query.selectedAggregate).toBe('2');
    });

    it('does not offer hide where only the selected series shows', async () => {
      renderUnifiedQuery({
        displayType: DisplayType.BIG_NUMBER,
        field: [SUM_ALPHA, `equation|${SUM_ALPHA} * 2`],
      });

      expect(await screen.findByLabelText('Row A')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Hide series A'})
      ).not.toBeInTheDocument();

      // The delete button still explains why it is disabled
      await userEvent.hover(screen.getAllByRole('button', {name: 'Remove field'})[0]!);
      expect(
        await screen.findByText('This series is used in an equation.')
      ).toBeInTheDocument();
    });

    it('keeps the categorical bar sort on the displayed series when a hidden row is shown', async () => {
      const {router} = renderUnifiedQuery({
        displayType: DisplayType.CATEGORICAL_BAR,
        field: ['metric.name', SUM_BETA, `equation|${SUM_ALPHA} * 2`],
        selectedAggregate: '1',
        sort: ['-equation[0]'],
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Show series B'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.field)).toEqual([
          'metric.name',
          SUM_BETA,
          SUM_ALPHA,
          `equation|${SUM_ALPHA} * 2`,
        ]);
      });
      expect(router.location.query.selectedAggregate).toBe('2');
      expect(decodeList(router.location.query.sort)).toEqual(['-equation[0]']);
    });

    it('shows a disabled transformation button on hidden rows', async () => {
      unifiedOrganization.features.push('explore-interpolation-and-smoothing');
      renderUnified([SUM_ALPHA, `equation|${SUM_BETA} * 2`]);

      const hiddenRow = await screen.findByTestId('hidden-metric-row');
      expect(
        within(hiddenRow).getByRole('button', {name: 'Add Transformation'})
      ).toHaveAttribute('aria-disabled', 'true');

      const buttons = screen.getAllByRole('button', {name: 'Add Transformation'});
      expect(buttons.some(button => !hiddenRow.contains(button))).toBe(true);
      expect(buttons.find(button => !hiddenRow.contains(button))).toHaveAttribute(
        'aria-disabled',
        'false'
      );
    });

    it('does not offer the field option on hidden rows', async () => {
      renderUnifiedQuery({
        displayType: DisplayType.TABLE,
        field: [SUM_ALPHA, `equation|${SUM_BETA} * 2`],
      });

      const hiddenRow = await screen.findByTestId('hidden-metric-row');
      await userEvent.click(within(hiddenRow).getByRole('button', {name: 'beta_metric'}));
      expect(
        await screen.findByRole('option', {name: 'beta_metric'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'field'})).not.toBeInTheDocument();
      await userEvent.click(document.body);

      // Visible columns keep it
      await userEvent.click(await screen.findByRole('button', {name: 'alpha_metric'}));
      expect(await screen.findByRole('option', {name: 'field'})).toBeInTheDocument();
    });

    it('shows a hidden series again', async () => {
      const {router} = renderUnified([`equation|${SUM_BETA} * 2`]);

      await userEvent.click(await screen.findByRole('button', {name: 'Show series A'}));

      await waitFor(() => {
        expect(decodeList(router.location.query.yAxis)).toEqual([
          SUM_BETA,
          `equation|${SUM_BETA} * 2`,
        ]);
      });
      expect(screen.queryByTestId('hidden-metric-row')).not.toBeInTheDocument();
    });
  });
});
