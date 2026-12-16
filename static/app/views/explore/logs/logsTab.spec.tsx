import {initializeLogsTest} from 'sentry-fixture/log';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {
  render,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import * as modal from 'sentry/actionCreators/modal';
import type {DatePageFilterProps} from 'sentry/components/pageFilters/date/datePageFilter';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {AiQueryProvider} from 'sentry/components/searchQueryBuilder/askSeerCombobox/aiQueryContext';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import {mockElementSize} from 'sentry/utils/fixtures/virtualization';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {LOGS_AUTO_REFRESH_KEY} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';
import {LogsPageDataProvider} from 'sentry/views/explore/contexts/logs/logsPageData';
import {
  LOGS_FIELDS_KEY,
  LOGS_QUERY_KEY,
} from 'sentry/views/explore/contexts/logs/logsPageParams';
import {
  LOGS_AGGREGATE_SORT_BYS_KEY,
  LOGS_SORT_BYS_KEY,
} from 'sentry/views/explore/contexts/logs/sortBys';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import * as QueryParamsContext from 'sentry/views/explore/queryParams/context';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';
import type {LLMContextSnapshot} from 'sentry/views/seerExplorer/contexts/llmContextTypes';
import {usePageContextCapture} from 'sentry/views/seerExplorer/hooks/usePageContextCapture';

import {AlwaysPresentLogFields} from './constants';
import {LOGS_AGGREGATE_FIELD_KEY} from './logsQueryParams';
import {LogsQueryParamsProvider} from './logsQueryParamsProvider';
import {LogsTabContent} from './logsTab';
import {OurLogKnownFieldKey} from './types';

function LogsTabContentHarness({
  datePageFilterProps,
}: {
  datePageFilterProps: DatePageFilterProps;
}) {
  return <LogsTabContent datePageFilterProps={datePageFilterProps} />;
}

const datePageFilterProps: DatePageFilterProps = {
  defaultPeriod: '7d' as const,
  maxPickableDays: 7,
  relativeOptions: ({arbitraryOptions}) => ({
    ...arbitraryOptions,
    '1h': 'Last hour',
    '24h': 'Last 24 hours',
    '7d': 'Last 7 days',
  }),
};

beforeEach(() => {
  mockElementSize();
});

describe('LogsTabContent', () => {
  const {organization, project, setupPageFilters} = initializeLogsTest();

  let eventTableMock: jest.Mock;
  let eventsTimeSeriesMock: jest.Mock;

  function ProviderWrapper({children}: {children: React.ReactNode}) {
    return (
      <LogsQueryParamsProvider
        analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
        source="location"
      >
        <AiQueryProvider strategy="Logs">
          <LogsPageDataProvider>{children}</LogsPageDataProvider>
        </AiQueryProvider>
      </LogsQueryParamsProvider>
    );
  }

  function PageContextWrapper({children}: {children: React.ReactNode}) {
    return (
      <ProviderWrapper>
        <LogsTabContent datePageFilterProps={datePageFilterProps} />
        {children}
      </ProviderWrapper>
    );
  }

  const initialRouterConfig = {
    location: {
      pathname: `/organizations/${organization.slug}/explore/logs/`,
      query: {
        start: '2025-04-10T14%3A37%3A55',
        end: '2025-04-10T20%3A04%3A51',
        project: project.id,
        [LOGS_FIELDS_KEY]: ['message', 'sentry.message.parameters.0'],
        [LOGS_SORT_BYS_KEY]: ['sentry.message.parameters.0'],
        [LOGS_QUERY_KEY]: 'severity:error',
        [LOGS_AUTO_REFRESH_KEY]: '',
      },
    },
    route: '/organizations/:orgId/explore/logs/',
  };

  const eventTableResponseBody = {
    data: [
      {
        [OurLogKnownFieldKey.ID]: '019621262d117e03bce898cb8f4f6ff7',
        [OurLogKnownFieldKey.PROJECT_ID]: 1,
        [OurLogKnownFieldKey.TRACE_ID]: '17cc0bae407042eaa4bf6d798c37d026',
        [OurLogKnownFieldKey.SEVERITY_NUMBER]: 9,
        [OurLogKnownFieldKey.SEVERITY]: 'info',
        [OurLogKnownFieldKey.TIMESTAMP]: '2025-04-10T19:21:12+00:00',
        [OurLogKnownFieldKey.MESSAGE]: 'some log message1',
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: 1.7443128722090732e18,
      },
      {
        [OurLogKnownFieldKey.ID]: '0196212624a17144aa392d01420256a2',
        [OurLogKnownFieldKey.PROJECT_ID]: 1,
        [OurLogKnownFieldKey.TRACE_ID]: 'c331c2df93d846f5a2134203416d40bb',
        [OurLogKnownFieldKey.SEVERITY_NUMBER]: 9,
        [OurLogKnownFieldKey.SEVERITY]: 'info',
        [OurLogKnownFieldKey.TIMESTAMP]: '2025-04-10T19:21:10+00:00',
        [OurLogKnownFieldKey.MESSAGE]: 'some log message2',
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: 1.744312870049196e18,
      },
    ],
    meta: {
      fields: {
        [OurLogKnownFieldKey.ID]: 'string',
        [OurLogKnownFieldKey.PROJECT_ID]: 'string',
        [OurLogKnownFieldKey.TRACE_ID]: 'string',
        [OurLogKnownFieldKey.SEVERITY_NUMBER]: 'integer',
        [OurLogKnownFieldKey.SEVERITY]: 'string',
        [OurLogKnownFieldKey.TIMESTAMP]: 'string',
        [OurLogKnownFieldKey.MESSAGE]: 'string',
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: 'number',
      },
      units: {
        [OurLogKnownFieldKey.ID]: null,
        [OurLogKnownFieldKey.PROJECT_ID]: null,
        [OurLogKnownFieldKey.TRACE_ID]: null,
        [OurLogKnownFieldKey.SEVERITY_NUMBER]: null,
        [OurLogKnownFieldKey.SEVERITY]: null,
        [OurLogKnownFieldKey.TIMESTAMP]: null,
        [OurLogKnownFieldKey.MESSAGE]: null,
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: null,
      },
      isMetricsData: false,
      isMetricsExtractedData: false,
      tips: {},
      datasetReason: 'unchanged',
      dataset: 'ourlogs',
      dataScanned: 'full',
      accuracy: {confidence: [{}, {}]},
    },
    confidence: [{}, {}],
  };

  beforeEach(() => {
    setupPageFilters();
    MockApiClient.clearMockResponses();

    // Default API mocks
    eventTableMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: eventTableResponseBody,
    });

    eventsTimeSeriesMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-timeseries/`,
      method: 'GET',
      body: {timeSeries: [TimeSeriesFixture()]},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/stats/`,
      method: 'GET',
      body: {},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'GET',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'GET',
      body: {},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: {
        dataset: [],
        environment: [],
        field: [],
        orderby: [],
        projects: [],
        query: {error: null, fields: [], valid: true},
        valid: true,
      },
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/stats_v2/`,
      method: 'GET',
      body: {},
    });
  });

  it('applies sample-mode log suggestions with distinct indexed transformations', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 1},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/1/',
      body: {
        session: {
          status: 'completed',
          final_response: {
            responses: [
              {
                query: 'severity:error',
                sort: '',
                group_by: [],
                stats_period: '24h',
                start: null,
                end: null,
                mode: 'samples',
                visualization: [
                  {
                    chart_type: 0,
                    y_axes: ['count(message)'],
                    interval: '1h',
                    transformations: ['fill(locf)', 'smooth(sma,5)'],
                  },
                  {
                    chart_type: 0,
                    y_axes: ['count(message)'],
                    interval: '1h',
                    transformations: ['smooth(ema,3)'],
                  },
                ],
              },
            ],
            unsupported_reason: null,
          },
        },
      },
    });
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      organization: {
        ...organization,
        hideAiFeatures: false,
        features: [
          ...organization.features,
          'explore-interpolation-and-smoothing',
          'seer-assisted-query-codemode',
        ],
      },
      initialRouterConfig,
      additionalWrapper: ProviderWrapper,
    });
    const search = screen.getByTestId('query-builder-input');
    await waitFor(() => expect(search).toBeEnabled());
    await userEvent.click(search);
    await userEvent.click(await screen.findByText(/Ask AI to build your query/));
    await userEvent.type(
      screen.getByRole('combobox', {name: 'Ask Seer with Natural Language'}),
      'smooth logs{Enter}'
    );
    const option = await screen.findByRole('option', {
      name: /count\(message\) with fill\(locf\), then smooth\(sma,5\).*count\(message\) with smooth\(ema,3\)/,
    });
    expect(option).toHaveTextContent(
      'count(message) with fill(locf), then smooth(sma,5)'
    );
    await userEvent.click(option);
    await waitFor(() =>
      expect(eventsTimeSeriesMock).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({
            interval: '1h',
            yAxis: ['count(message)', 'count(message)', 'count(message)'],
            'transformations[0]': ['fill(locf)', 'smooth(sma,5)'],
            'transformations[1]': ['smooth(ema,3)'],
          }),
        })
      )
    );
  });

  it('captures per-axis transformations and the default chart interval', async () => {
    const visualizes = [
      {yAxes: ['count(message)'], transformations: ['fill(zero)', 'smooth(sma,5)']},
      {yAxes: ['count(message)'], transformations: ['fill(locf)']},
      {yAxes: ['count(message)']},
    ];
    const {result} = renderHookWithProviders(usePageContextCapture, {
      organization,
      additionalWrapper: PageContextWrapper,
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {
          ...initialRouterConfig.location,
          query: {
            ...initialRouterConfig.location.query,
            aggregateField: [
              JSON.stringify({groupBy: 'severity'}),
              ...visualizes.map(visualize => JSON.stringify(visualize)),
            ],
          },
        },
      },
    });

    await waitFor(() => {
      const captured = result.current({route: '/explore/logs/', allowStructured: true});
      expect(captured.isStructured).toBe(true);
      const snapshot: LLMContextSnapshot = JSON.parse(captured.screenshot!);
      expect(
        snapshot.nodes.find(node => node.nodeType === 'logs-explorer')?.data
      ).toEqual(
        expect.objectContaining({
          visualizes,
          interval: '1h',
          searchQuery: 'severity:error',
          groupBys: ['severity'],
          fields: ['message', 'sentry.message.parameters.0'],
          projectIds: [project.id],
          projectSlugs: [project.slug],
          projectSelectionMode: 'explicit',
          currentSelectedDateRange: {period: '14d', start: null, end: null, utc: null},
        })
      );
    });
  });

  it('edits per-series transformations beneath the charts through the log URL', async () => {
    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {
        initialRouterConfig: {
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              aggregateField: [
                {groupBy: 'severity'},
                {yAxes: ['count(message)'], transformations: ['fill(zero)']},
                {yAxes: ['avg(severity_number)'], transformations: ['smooth(asap,10)']},
              ].map(field => JSON.stringify(field)),
            },
          },
        },
        organization: OrganizationFixture({
          ...organization,
          features: [...organization.features, 'explore-interpolation-and-smoothing'],
        }),
        additionalWrapper: ProviderWrapper,
      }
    );

    expect(await screen.findByText('some log message1')).toBeInTheDocument();
    expect(screen.getAllByRole('button', {name: 'Add Transformation'})).toHaveLength(2);
    await userEvent.click(screen.getByRole('button', {name: 'Max Window Size'}));
    await userEvent.click(screen.getByRole('option', {name: '3'}));
    await waitFor(() =>
      expect(router.location.query.aggregateField).toEqual([
        JSON.stringify({groupBy: 'severity'}),
        JSON.stringify({yAxes: ['count(message)'], transformations: ['fill(zero)']}),
        JSON.stringify({
          yAxes: ['avg(severity_number)'],
          transformations: ['smooth(asap,3)'],
        }),
      ])
    );

    await userEvent.click(screen.getAllByRole('button', {name: 'Collapse chart'})[1]!);
    expect(
      screen.queryByRole('button', {name: 'Max Window Size'})
    ).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', {name: 'Add Transformation'})).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', {name: 'Expand chart'}));
    expect(screen.getByRole('button', {name: 'Max Window Size'})).toHaveTextContent('3');

    const rows = screen.getAllByRole('group', {name: 'Transformation 1'});
    await userEvent.click(
      within(rows[1]!).getByRole('button', {name: 'Remove transformation'})
    );
    await userEvent.click(
      screen.getAllByRole('button', {name: 'Add Transformation'})[1]!
    );
    await userEvent.click(screen.getByRole('option', {name: 'Smooth'}));
    await waitFor(() =>
      expect(router.location.query.aggregateField).toEqual([
        JSON.stringify({groupBy: 'severity'}),
        JSON.stringify({yAxes: ['count(message)'], transformations: ['fill(zero)']}),
        JSON.stringify({
          yAxes: ['avg(severity_number)'],
          transformations: ['smooth(sma,3)'],
        }),
      ])
    );
  });

  it('allows query saves when a hidden log series has transformations', async () => {
    renderGlobalModal({organization, additionalWrapper: ProviderWrapper});
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: {
        location: {
          ...initialRouterConfig.location,
          query: {
            ...initialRouterConfig.location.query,
            aggregateField: [
              JSON.stringify({yAxes: ['count(message)']}),
              JSON.stringify({
                yAxes: ['avg(severity_number)'],
                visible: false,
                transformations: ['fill(locf)'],
              }),
            ],
          },
        },
      },
      organization,
      additionalWrapper: ProviderWrapper,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save as'}));
    expect(screen.getByRole('menuitemradio', {name: 'New Query'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('menuitem', {name: 'Dashboard widget'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('menuitemradio', {name: 'Monitor for'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'New Query'}));
    expect(
      await screen.findByPlaceholderText('Enter a name for your new query')
    ).toBeVisible();
    expect(await screen.findByText('some log message1')).toBeInTheDocument();
  });

  it('saves a transformed log chart as a widget while keeping its monitor disabled', async () => {
    const openAddToDashboard = jest
      .spyOn(modal, 'openAddToDashboardModal')
      .mockResolvedValue(undefined);

    try {
      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig: {
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              aggregateField: [
                JSON.stringify({
                  yAxes: ['count(message)'],
                  transformations: ['fill(locf)', 'smooth(sma,5)'],
                }),
              ],
            },
          },
        },
        organization: OrganizationFixture({
          ...organization,
          features: [...organization.features],
        }),
        additionalWrapper: ProviderWrapper,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Chart actions'}));
      expect(
        screen.getByRole('menuitemradio', {name: 'Create a Monitor'})
      ).toHaveAttribute('aria-disabled', 'true');
      await userEvent.click(
        screen.getByRole('menuitemradio', {name: 'Add to Dashboard'})
      );

      expect(openAddToDashboard).toHaveBeenCalledWith(
        expect.objectContaining({
          widgets: [
            expect.objectContaining({
              queries: [
                expect.objectContaining({
                  aggregates: ['count(message)'],
                  transformations: {0: ['fill(locf)', 'smooth(sma,5)']},
                }),
              ],
            }),
          ],
        })
      );
    } finally {
      openAddToDashboard.mockRestore();
    }
  });

  it('should call APIs as expected', async () => {
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(eventTableMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events/`,
      expect.objectContaining({
        query: expect.objectContaining({
          environment: [],
          statsPeriod: '14d',
          dataset: 'ourlogs',
          field: [...AlwaysPresentLogFields, 'message', 'sentry.message.parameters.0'],
          sort: 'sentry.message.parameters.0',
          query: 'severity:error',
        }),
      })
    );

    expect(eventsTimeSeriesMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events-timeseries/`,
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'ourlogs',
          disableAggregateExtrapolation: '0',
          environment: [],
          excludeOther: 0,
          groupBy: [],
          interval: '1h',
          partial: 1,
          project: [2],
          query: 'severity:error',
          referrer: 'api.explore.ourlogs-timeseries',
          sampling: 'NORMAL',
          sort: '-count_message',
          statsPeriod: '14d',
          yAxis: ['count(message)'],
        }),
      })
    );

    const table = screen.getByTestId('logs-table');
    await screen.findByText('some log message1');
    expect(table).toHaveTextContent(/some log message1/);
    expect(table).toHaveTextContent(/some log message2/);
  });

  it('restores saved sorts when the selected columns are already in the URL', async () => {
    localStorageWrapper.setItem(
      'logs-params-v2',
      JSON.stringify({
        fields: ['timestamp', 'message'],
        sortBys: [{field: 'timestamp', kind: 'asc'}],
      })
    );
    const {[LOGS_SORT_BYS_KEY]: _sortBys, ...query} = initialRouterConfig.location.query;
    const savedColumnsRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {...query, [LOGS_FIELDS_KEY]: ['timestamp', 'message']},
      },
    };

    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {
        initialRouterConfig: savedColumnsRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      }
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_SORT_BYS_KEY]).toBe('timestamp');
    });
    expect(eventTableMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events/`,
      expect.objectContaining({query: expect.objectContaining({sort: 'timestamp'})})
    );
  });

  it('removes invalid selected columns after validation', async () => {
    const validationBody: EventValidationData = {
      dataset: [],
      environment: [],
      field: [
        {attrType: 'number', error: null, name: 'custom.duration', valid: true},
        {attrType: 'boolean', error: null, name: 'custom.enabled', valid: true},
        {
          attrType: null,
          error: 'unknown attribute',
          name: 'invalid.attribute',
          valid: false,
        },
      ],
      orderby: [],
      projects: [],
      query: {error: null, fields: [], valid: true},
      valid: false,
    };
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: validationBody,
    });

    const customColumnsRouterConfig = structuredClone(initialRouterConfig);
    customColumnsRouterConfig.location.query[LOGS_FIELDS_KEY] = [
      'custom.duration',
      'custom.enabled',
      'invalid.attribute',
    ];
    customColumnsRouterConfig.location.query[LOGS_SORT_BYS_KEY] = ['invalid.attribute'];
    localStorageWrapper.setItem(
      'logs-params-v2',
      JSON.stringify({
        fields: customColumnsRouterConfig.location.query[LOGS_FIELDS_KEY],
        sortBys: [{field: 'invalid.attribute', kind: 'asc'}],
      })
    );

    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {
        initialRouterConfig: customColumnsRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      }
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_FIELDS_KEY]).toEqual([
        'custom.duration',
        'custom.enabled',
      ]);
      expect(router.location.query[LOGS_SORT_BYS_KEY]).toBeUndefined();
    });
    expect(JSON.parse(localStorageWrapper.getItem('logs-params-v2')!)).toMatchObject({
      fields: ['custom.duration', 'custom.enabled'],
      sortBys: [],
    });

    await waitFor(() => {
      expect(eventTableMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/events/`,
        expect.objectContaining({
          query: expect.objectContaining({
            field: expect.not.arrayContaining(['invalid.attribute']),
            sort: expect.not.stringContaining('invalid.attribute'),
          }),
        })
      );
    });
  });

  it('retries invalid column cleanup when fields remain stale after refetch', async () => {
    const setQueryParams = jest.fn();
    const setQueryParamsSpy = jest
      .spyOn(QueryParamsContext, 'useSetQueryParams')
      .mockReturnValue(setQueryParams);
    const validationBody: EventValidationData = {
      dataset: [],
      environment: [],
      field: [
        {attrType: 'number', error: null, name: 'custom.duration', valid: true},
        {
          attrType: null,
          error: 'unknown attribute',
          name: 'invalid.attribute',
          valid: false,
        },
        {
          attrType: null,
          error: 'unknown attribute',
          name: 'other.invalid.attribute',
          valid: false,
        },
      ],
      orderby: [],
      projects: [],
      query: {error: null, fields: [], valid: true},
      valid: false,
    };
    const validationMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: validationBody,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'POST',
      body: {},
    });
    const customColumnsRouterConfig = structuredClone(initialRouterConfig);
    customColumnsRouterConfig.location.query[LOGS_FIELDS_KEY] = [
      'custom.duration',
      'invalid.attribute',
    ];

    try {
      const {router} = render(
        <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
        {
          initialRouterConfig: customColumnsRouterConfig,
          organization,
          additionalWrapper: ProviderWrapper,
        }
      );

      await waitFor(() => {
        expect(setQueryParams).toHaveBeenCalledTimes(1);
      });

      const nextSearch = new URLSearchParams();
      nextSearch.append(LOGS_FIELDS_KEY, 'custom.duration');
      nextSearch.append(LOGS_FIELDS_KEY, 'other.invalid.attribute');
      nextSearch.set(LOGS_QUERY_KEY, 'severity:warning');
      router.navigate(
        `/organizations/${organization.slug}/explore/logs/?${nextSearch.toString()}`
      );

      await waitFor(() => {
        expect(validationMock).toHaveBeenCalledTimes(2);
      });
      await waitFor(() => {
        expect(setQueryParams).toHaveBeenCalledTimes(2);
      });
    } finally {
      setQueryParamsSpy.mockRestore();
    }
  });

  it('removes invalid sample and aggregate columns together after validation', async () => {
    const validationBody: EventValidationData = {
      dataset: [],
      environment: [],
      field: [
        {attrType: 'number', error: null, name: 'custom.duration', valid: true},
        {
          attrType: null,
          error: 'unknown attribute',
          name: 'invalid.attribute',
          valid: false,
        },
      ],
      orderby: [],
      projects: [],
      query: {error: null, fields: [], valid: true},
      valid: false,
    };
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: validationBody,
    });
    const aggregateRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {
          ...initialRouterConfig.location.query,
          mode: Mode.AGGREGATE,
          [LOGS_FIELDS_KEY]: ['custom.duration', 'invalid.attribute'],
          [LOGS_SORT_BYS_KEY]: ['invalid.attribute'],
          [LOGS_AGGREGATE_FIELD_KEY]: [
            JSON.stringify({groupBy: 'invalid.attribute'}),
            JSON.stringify({groupBy: 'severity'}),
            JSON.stringify({yAxes: ['count(message)']}),
          ],
          [LOGS_AGGREGATE_SORT_BYS_KEY]: ['invalid.attribute'],
        },
      },
    };

    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {
        initialRouterConfig: aggregateRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      }
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_FIELDS_KEY]).toBe('custom.duration');
      expect(router.location.query[LOGS_SORT_BYS_KEY]).toBeUndefined();
      expect(router.location.query[LOGS_AGGREGATE_FIELD_KEY]).toEqual([
        JSON.stringify({groupBy: 'severity'}),
        JSON.stringify({yAxes: ['count(message)']}),
      ]);
      expect(router.location.query[LOGS_AGGREGATE_SORT_BYS_KEY]).toBeUndefined();
    });
  });

  it('should switch between modes', async () => {
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(screen.getByRole('tab', {name: 'Logs'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('tab', {name: 'Aggregates'})).toHaveAttribute(
      'aria-selected',
      'false'
    );

    expect(screen.queryByTestId('logs-toolbar')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Aggregates'}));

    expect(screen.getByRole('tab', {name: 'Logs'})).toHaveAttribute(
      'aria-selected',
      'false'
    );
    expect(screen.getByRole('tab', {name: 'Aggregates'})).toHaveAttribute(
      'aria-selected',
      'true'
    );

    expect(screen.getByTestId('logs-toolbar')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', {name: 'Logs'}));

    expect(screen.getByRole('tab', {name: 'Logs'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('tab', {name: 'Aggregates'})).toHaveAttribute(
      'aria-selected',
      'false'
    );
  });

  it('leaves the aggregate fields alone when switching to aggregates while ungrouped', async () => {
    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {initialRouterConfig, organization, additionalWrapper: ProviderWrapper}
    );

    await userEvent.click(screen.getByRole('tab', {name: 'Aggregates'}));

    await waitFor(() => {
      expect(router.location.query.mode).toBe(Mode.AGGREGATE);
    });
    expect(router.location.query[LOGS_AGGREGATE_FIELD_KEY]).toBeUndefined();
  });

  it('keeps the sample columns as group bys when switching to aggregates', async () => {
    const samplesRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {
          ...initialRouterConfig.location.query,
          mode: Mode.SAMPLES,
          [LOGS_FIELDS_KEY]: [
            'timestamp',
            'message',
            'tags[ds_proj_id,number]',
            'tags[relative_deviation,number]',
          ],
          [LOGS_SORT_BYS_KEY]: ['-timestamp'],
          [LOGS_AGGREGATE_FIELD_KEY]: [
            JSON.stringify({groupBy: 'message'}),
            JSON.stringify({yAxes: ['avg(tags[relative_deviation,number])']}),
          ],
        },
      },
    };

    const {router} = render(
      <LogsTabContentHarness datePageFilterProps={datePageFilterProps} />,
      {
        initialRouterConfig: samplesRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.click(screen.getByRole('tab', {name: 'Aggregates'}));

    await waitFor(() => {
      expect(router.location.query[LOGS_AGGREGATE_FIELD_KEY]).toEqual([
        JSON.stringify({groupBy: 'message'}),
        JSON.stringify({groupBy: 'tags[ds_proj_id,number]'}),
        JSON.stringify({yAxes: ['avg(tags[relative_deviation,number])']}),
      ]);
    });
    expect(router.location.query.mode).toBe(Mode.AGGREGATE);
    expect(router.location.query[LOGS_FIELDS_KEY]).toEqual([
      'timestamp',
      'message',
      'tags[ds_proj_id,number]',
      'tags[relative_deviation,number]',
    ]);
  });

  it('should pass caseInsensitive to the query', async () => {
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(eventTableMock).toHaveBeenCalled();

    const caseInsensitiveBtn = await screen.findByRole('button', {name: 'Ignore case'});
    await userEvent.click(caseInsensitiveBtn);

    expect(eventTableMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events/`,
      expect.objectContaining({
        query: expect.objectContaining({
          environment: [],
          statsPeriod: '14d',
          dataset: 'ourlogs',
          field: [...AlwaysPresentLogFields, 'message', 'sentry.message.parameters.0'],
          sort: 'sentry.message.parameters.0',
          query: 'severity:error',
          caseInsensitive: '1',
        }),
      })
    );

    expect(eventsTimeSeriesMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events-timeseries/`,
      expect.objectContaining({
        query: expect.objectContaining({
          caseInsensitive: 1,
          dataset: 'ourlogs',
          disableAggregateExtrapolation: '0',
          environment: [],
          excludeOther: 0,
          groupBy: [],
          interval: '1h',
          partial: 1,
          project: [2],
          query: 'severity:error',
          referrer: 'api.explore.ourlogs-timeseries',
          sampling: 'NORMAL',
          sort: '-count_message',
          statsPeriod: '14d',
          yAxis: ['count(message)'],
        }),
      })
    );
  });

  it('should add a timestamp_precise filter when autorefresh is enabled', async () => {
    const autorefreshEnabledRouterConfig = structuredClone(initialRouterConfig);
    autorefreshEnabledRouterConfig.location.query[LOGS_AUTO_REFRESH_KEY] = 'enabled';
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: autorefreshEnabledRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    await waitFor(() => {
      expect(eventsTimeSeriesMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/events-timeseries/`,
        expect.objectContaining({
          query: expect.objectContaining({
            query: 'severity:error timestamp_precise:<=1508208040000000000',
          }),
        })
      );
    });
  });

  it('should disable manual refresh button when autorefresh is enabled', async () => {
    const autorefreshEnabledRouterConfig = structuredClone(initialRouterConfig);
    autorefreshEnabledRouterConfig.location.query[LOGS_AUTO_REFRESH_KEY] = 'enabled';
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: autorefreshEnabledRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });
    const refreshButton = await screen.findByRole('button', {name: 'Refresh'});
    expect(refreshButton).toBeDisabled();
  });

  it('refetches the chart and its dropped data annotations when the refresh button is clicked', async () => {
    PageFiltersStore.updateDateTime({period: '1h', start: null, end: null, utc: null});
    const droppedDataMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-dropped/`,
      method: 'GET',
      body: {
        meta: {dataset: 'logs', start: 0, end: 0, interval: 0},
        droppedEvents: [],
        acceptedEvents: [],
      },
      match: [
        MockApiClient.matchQuery({referrer: 'api.explore.dropped-data-annotations'}),
      ],
    });
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization: {
        ...organization,
        features: [...organization.features, 'explore-data-fidelity-annotations'],
      },
      additionalWrapper: ProviderWrapper,
    });
    await waitFor(() => {
      expect(eventsTimeSeriesMock).toHaveBeenCalled();
      expect(droppedDataMock).toHaveBeenCalled();
    });
    eventsTimeSeriesMock.mockClear();
    droppedDataMock.mockClear();

    await userEvent.click(await screen.findByRole('button', {name: 'Refresh'}));

    await waitFor(() => {
      expect(eventsTimeSeriesMock).toHaveBeenCalledTimes(1);
      expect(droppedDataMock).toHaveBeenCalledTimes(1);
    });
  });

  it('refetches both tables when the refresh button is clicked in aggregate mode', async () => {
    PageFiltersStore.updateDateTime({period: '1h', start: null, end: null, utc: null});
    const logsTableMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: eventTableResponseBody,
      match: [MockApiClient.matchQuery({referrer: 'api.explore.logs-table'})],
    });
    const aggregatesTableMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {data: [], meta: {fields: {}, units: {}}},
      match: [MockApiClient.matchQuery({referrer: 'api.explore.logs-table-aggregates'})],
    });
    const aggregateRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {
          ...initialRouterConfig.location.query,
          mode: Mode.AGGREGATE,
          [LOGS_AGGREGATE_FIELD_KEY]: [
            JSON.stringify({groupBy: 'severity'}),
            JSON.stringify({yAxes: ['count(message)']}),
          ],
        },
      },
    };
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: aggregateRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });
    await waitFor(() => {
      expect(logsTableMock).toHaveBeenCalled();
      expect(aggregatesTableMock).toHaveBeenCalled();
      expect(eventsTimeSeriesMock).toHaveBeenCalled();
    });
    logsTableMock.mockClear();
    aggregatesTableMock.mockClear();
    eventsTimeSeriesMock.mockClear();

    await userEvent.click(await screen.findByRole('button', {name: 'Refresh'}));

    await waitFor(() => {
      expect(logsTableMock).toHaveBeenCalledTimes(1);
      expect(aggregatesTableMock).toHaveBeenCalledTimes(1);
      expect(eventsTimeSeriesMock).toHaveBeenCalledTimes(1);
    });
  });

  it('enables the refresh button in aggregate mode when autorefresh is enabled', async () => {
    PageFiltersStore.updateDateTime({period: '1h', start: null, end: null, utc: null});
    const aggregateRouterConfig = {
      ...initialRouterConfig,
      location: {
        ...initialRouterConfig.location,
        query: {
          ...initialRouterConfig.location.query,
          mode: Mode.AGGREGATE,
          [LOGS_AUTO_REFRESH_KEY]: 'enabled',
        },
      },
    };
    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: aggregateRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(await screen.findByRole('button', {name: 'Refresh'})).toBeEnabled();
  });

  it('warns that results may be incomplete when no logs are found and the sort is not timestamp descending', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {data: [], meta: {fields: {}, units: {}, dataScanned: 'partial'}},
    });

    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(
      await screen.findByText(
        /we only scan your full log volume when sorting by timestamp in descending order/
      )
    ).toBeInTheDocument();
  });

  it('does not warn that results may be incomplete when sorting by timestamp descending', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {data: [], meta: {fields: {}, units: {}, dataScanned: 'partial'}},
    });
    const timestampSortRouterConfig = structuredClone(initialRouterConfig);
    timestampSortRouterConfig.location.query[LOGS_FIELDS_KEY] = ['timestamp', 'message'];
    timestampSortRouterConfig.location.query[LOGS_SORT_BYS_KEY] = ['-timestamp'];

    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: timestampSortRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });
    await screen.findByText('No logs found');

    expect(
      screen.queryByText(
        /we only scan your full log volume when sorting by timestamp in descending order/
      )
    ).not.toBeInTheDocument();
  });

  it('warns that results may be incomplete when the scan is partial and the sort is not timestamp descending', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {
        ...eventTableResponseBody,
        meta: {...eventTableResponseBody.meta, dataScanned: 'partial'},
      },
    });

    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(
      await screen.findByText(
        /we only scan your full log volume when sorting by timestamp in descending order/
      )
    ).toBeInTheDocument();
  });

  it('warns that results may be incomplete while auto-refresh is enabled', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {
        ...eventTableResponseBody,
        meta: {...eventTableResponseBody.meta, dataScanned: 'partial'},
      },
    });
    const autorefreshEnabledRouterConfig = structuredClone(initialRouterConfig);
    autorefreshEnabledRouterConfig.location.query[LOGS_FIELDS_KEY] = [
      'timestamp',
      'message',
    ];
    autorefreshEnabledRouterConfig.location.query[LOGS_SORT_BYS_KEY] = ['-timestamp'];
    autorefreshEnabledRouterConfig.location.query[LOGS_AUTO_REFRESH_KEY] = 'enabled';

    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: autorefreshEnabledRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });

    expect(
      await screen.findByText(
        /we don't scan your full log volume while auto-refresh is on/
      )
    ).toBeInTheDocument();
  });

  it('does not warn that results may be incomplete when auto-refresh finds no logs in a full scan', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {data: [], meta: {fields: {}, units: {}, dataScanned: 'full'}},
    });
    const autorefreshEnabledRouterConfig = structuredClone(initialRouterConfig);
    autorefreshEnabledRouterConfig.location.query[LOGS_FIELDS_KEY] = [
      'timestamp',
      'message',
    ];
    autorefreshEnabledRouterConfig.location.query[LOGS_SORT_BYS_KEY] = ['-timestamp'];
    autorefreshEnabledRouterConfig.location.query[LOGS_AUTO_REFRESH_KEY] = 'enabled';

    render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
      initialRouterConfig: autorefreshEnabledRouterConfig,
      organization,
      additionalWrapper: ProviderWrapper,
    });
    await screen.findByText('No logs found');

    expect(screen.queryByText(/may be incomplete/)).not.toBeInTheDocument();
  });

  describe('search key intersection', () => {
    function mockAttributes() {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace-items/attributes/`,
        method: 'GET',
        body: [
          {
            attributeType: 'string',
            key: 'http.method',
            name: 'http.method',
            attributeSource: {source_type: 'user'},
          },
        ],
      });
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace-items/attributes/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({query: 'severity:error'})],
        body: [
          {
            attributeType: 'string',
            key: 'db.system',
            name: 'db.system',
            attributeSource: {source_type: 'user'},
          },
        ],
      });
    }

    it('only suggests keys on logs matching the search query', async () => {
      mockAttributes();

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization: {
          ...organization,
          features: [...organization.features, 'explore-search-attribute-intersection'],
        },
        additionalWrapper: ProviderWrapper,
      });

      await userEvent.click(screen.getByTestId('query-builder-input'));

      expect(await screen.findByRole('option', {name: 'db.system'})).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'http.method'})).not.toBeInTheDocument();
    });

    it('suggests every key when the search query is invalid', async () => {
      mockAttributes();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/validate/`,
        method: 'GET',
        body: {
          dataset: [],
          environment: [],
          field: [],
          orderby: [],
          projects: [],
          query: {error: 'Invalid query', fields: [], valid: false},
          valid: false,
        },
      });

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization: {
          ...organization,
          features: [...organization.features, 'explore-search-attribute-intersection'],
        },
        additionalWrapper: ProviderWrapper,
      });

      await userEvent.click(screen.getByTestId('query-builder-input'));

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'db.system'})).not.toBeInTheDocument();
    });

    it('suggests every key without the feature flag', async () => {
      const matchingAttributesMock = mockAttributes();

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      });

      await userEvent.click(screen.getByTestId('query-builder-input'));

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(matchingAttributesMock).not.toHaveBeenCalled();
    });

    it('suggests every key while the search query is validating', async () => {
      const matchingAttributesMock = mockAttributes();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/validate/`,
        method: 'GET',
        body: {},
        asyncDelay: new Promise(() => {}),
      });

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization: {
          ...organization,
          features: [...organization.features, 'explore-search-attribute-intersection'],
        },
        additionalWrapper: ProviderWrapper,
      });

      await userEvent.click(screen.getByTestId('query-builder-input'));

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(matchingAttributesMock).not.toHaveBeenCalled();
    });
  });

  describe('dropped data', () => {
    function mockDroppedData() {
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-dropped/`,
        method: 'GET',
        match: [
          MockApiClient.matchQuery({referrer: 'api.explore.dropped-data-annotations'}),
        ],
        body: {
          meta: {dataset: 'logs', start: 0, end: 0, interval: 0},
          droppedEvents: [OutcomeRowFixture()],
          acceptedEvents: [],
        },
      });
    }

    it('requests dropped logs with the feature flag', async () => {
      const droppedDataMock = mockDroppedData();

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization: {
          ...organization,
          features: [...organization.features, 'explore-data-fidelity-annotations'],
        },
        additionalWrapper: ProviderWrapper,
      });

      await waitFor(() =>
        expect(droppedDataMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/events-dropped/`,
          expect.objectContaining({
            query: expect.objectContaining({
              dataset: 'ourlogs',
              referrer: 'api.explore.dropped-data-annotations',
            }),
          })
        )
      );
    });

    it('requests no dropped data without the feature flag', async () => {
      const droppedDataMock = mockDroppedData();

      render(<LogsTabContentHarness datePageFilterProps={datePageFilterProps} />, {
        initialRouterConfig,
        organization,
        additionalWrapper: ProviderWrapper,
      });

      await screen.findByText('some log message1');
      expect(droppedDataMock).not.toHaveBeenCalled();
    });
  });
});
