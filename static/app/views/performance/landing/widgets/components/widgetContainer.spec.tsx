import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import type {InitializeDataSettings} from 'sentry-test/performance/initializePerformanceData';
import {initializeData as _initializeData} from 'sentry-test/performance/initializePerformanceData';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ConfigStore} from 'sentry/stores/configStore';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {MEPSettingProvider} from 'sentry/utils/performance/contexts/metricsEnhancedSetting';
import {PageAlert, PageAlertProvider} from 'sentry/utils/performance/contexts/pageAlert';
import {PerformanceDisplayContext} from 'sentry/utils/performance/contexts/performanceDisplayContext';
import {
  generateGenericPerformanceEventView,
  generateMobilePerformanceEventView,
} from 'sentry/views/performance/data';
import {QUERY_LIMIT_PARAM} from 'sentry/views/performance/landing/widgets/utils';
import {PerformanceWidgetSetting} from 'sentry/views/performance/landing/widgets/widgetDefinitions';
import {ProjectPerformanceType} from 'sentry/views/performance/utils';

import {WidgetContainer} from './widgetContainer';

const initializeData = (query = {}, rest: InitializeDataSettings = {}) => {
  const data = _initializeData({
    query: {statsPeriod: '7d', environment: ['prod'], project: [-42], ...query},
    ...rest,
  });

  data.eventView.additionalConditions.addFilterValues('transaction.op', ['pageload']);

  return data;
};

const DEFAULT_ALLOWED_CHARTS = [
  PerformanceWidgetSetting.TPM_AREA,
  PerformanceWidgetSetting.FAILURE_RATE_AREA,
  PerformanceWidgetSetting.APDEX_AREA,
];

function WrappedComponent({data, withStaticFilters = false, ...rest}: any) {
  // Ensure the defaultChartSetting is always in allowedCharts so the
  // interactive title dropdown can find it
  const allowedCharts = rest.allowedCharts ?? [
    ...new Set([...DEFAULT_ALLOWED_CHARTS, rest.defaultChartSetting].filter(Boolean)),
  ];

  return (
    <OrganizationContext value={data.organization}>
      <MEPSettingProvider forceTransactions>
        <PerformanceDisplayContext value={{performanceType: ProjectPerformanceType.ANY}}>
          <WidgetContainer
            chartHeight={100}
            allowedCharts={allowedCharts}
            rowChartSettings={[]}
            withStaticFilters={withStaticFilters}
            {...data}
            {...rest}
          />
        </PerformanceDisplayContext>
      </MEPSettingProvider>
    </OrganizationContext>
  );
}

const issuesPredicate = (url: string, options: any) =>
  url.includes('events') && options.query?.query.includes('error');

describe('Performance > Widgets > WidgetContainer', () => {
  let wrapper: ReturnType<typeof render> | undefined;

  let eventStatsMock: jest.Mock;
  let eventsMock: jest.Mock;

  let issuesListMock: jest.Mock;

  beforeEach(() => {
    localStorageWrapper.removeItem('landing-chart-container');
    ConfigStore.init();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sdk-updates/',
      body: [],
    });
    eventStatsMock = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events-stats/',
      body: [],
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events-timeseries/',
      body: {},
    });
    eventsMock = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events/',
      body: {data: [{}], meta: {}},
      match: [(...args) => !issuesPredicate(...args)],
    });
    issuesListMock = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'issue.id': 123,
            transaction: '/issue/:id/',
            title: 'Error: Something is broken.',
            'project.id': 1,
            count: 3100,
            issue: 'JAVASCRIPT-ABCD',
          },
        ],
      },
      match: [(...args) => issuesPredicate(...args)],
    });
  });

  afterEach(() => {
    if (wrapper) {
      wrapper.unmount();
      wrapper = undefined;
    }
  });

  it('Check requests when changing widget props', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.TPM_AREA}
      />
    );

    await waitFor(() => {
      expect(eventStatsMock).toHaveBeenCalledTimes(1);
    });

    // Change eventView reference
    data.eventView = data.eventView.clone();

    wrapper.rerender(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.TPM_AREA}
      />
    );

    await waitFor(() => {
      expect(eventStatsMock).toHaveBeenCalledTimes(1);
    });

    // Change eventView statsperiod
    const modifiedData = initializeData({statsPeriod: '14d'});

    wrapper.rerender(
      <WrappedComponent
        data={modifiedData}
        defaultChartSetting={PerformanceWidgetSetting.TPM_AREA}
      />
    );

    await waitFor(() => {
      expect(eventStatsMock).toHaveBeenCalledTimes(2);
    });

    expect(eventStatsMock).toHaveBeenNthCalledWith(
      2,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          interval: '1h',
          partial: '1',
          query: 'transaction.op:pageload',
          statsPeriod: '28d',
          yAxis: 'epm()',
        }),
      })
    );
  });

  it('should call PageError Provider when errors are present', async () => {
    const data = initializeData();

    eventStatsMock = MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events-stats/',
      statusCode: 400,
      body: {detail: 'Request did not work :('},
    });
    MockApiClient.addMockResponse({
      method: 'GET',
      url: '/organizations/org-slug/events-timeseries/',
      statusCode: 400,
      body: {detail: 'Request did not work :('},
    });

    wrapper = render(
      <PageAlertProvider>
        <PageAlert />
        <WrappedComponent
          data={data}
          defaultChartSetting={PerformanceWidgetSetting.TPM_AREA}
        />
      </PageAlertProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Transactions Per Minute'
    );

    expect(eventStatsMock).toHaveBeenCalledTimes(1);

    expect(await screen.findByTestId('page-error-alert')).toHaveTextContent(
      'Request did not work :('
    );
  });

  it('TPM Widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.TPM_AREA}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Transactions Per Minute'
    );
    expect(eventStatsMock).toHaveBeenCalledTimes(1);
    expect(eventStatsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          interval: '1h',
          partial: '1',
          query: 'transaction.op:pageload',
          statsPeriod: '14d',
          yAxis: 'epm()',
        }),
      })
    );
  });

  it('Failure Rate Widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.FAILURE_RATE_AREA}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Failure Rate'
    );
    expect(eventStatsMock).toHaveBeenCalledTimes(1);
    expect(eventStatsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          interval: '1h',
          partial: '1',
          query: 'transaction.op:pageload',
          statsPeriod: '14d',
          yAxis: 'failure_rate()',
        }),
      })
    );
  });

  it('Most related issues widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_RELATED_ISSUES}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Related Issues'
    );
    expect(issuesListMock).toHaveBeenCalledTimes(1);
    expect(issuesListMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          environment: ['prod'],
          field: ['issue', 'transaction', 'title', 'project.id', 'count()'],
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'event.type:error !tags[transaction]:"" count():>0',
          sort: '-count()',
          statsPeriod: '7d',
        }),
      })
    );
  });

  it('Switching from issues to slow HTTP ops widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_RELATED_ISSUES}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Related Issues'
    );
    expect(issuesListMock).toHaveBeenCalledTimes(1);
    // The issues chart only fetches once the issues list has resolved
    await waitFor(() => {
      expect(eventStatsMock).toHaveBeenCalledTimes(1);
    });

    wrapper.rerender(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.SLOW_HTTP_OPS}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Slow HTTP Ops'
    );
    expect(eventsMock).toHaveBeenCalledTimes(1);
    // Leftover issues list data must not trigger a chart request for slow HTTP ops
    expect(eventStatsMock).toHaveBeenCalledTimes(1);
  });

  it('Most time spent in db queries widget', async () => {
    const data = initializeData();

    wrapper = render(
      <MEPSettingProvider forceTransactions>
        <WrappedComponent
          data={data}
          defaultChartSetting={PerformanceWidgetSetting.MOST_TIME_SPENT_DB_QUERIES}
        />
      </MEPSettingProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Time-Consuming Queries'
    );
    expect(await screen.findByRole('button', {name: 'View All'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/insights/backend/database/'
    );
    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          environment: ['prod'],
          field: [
            'span.op',
            'span.group',
            'project.id',
            'sentry.normalized_description',
            'sum(span.self_time)',
            'avg(span.self_time)',
            'time_spent_percentage()',
          ],
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query:
            'has:sentry.normalized_description has:span.group span.category:db !span.op:[db.sql.room,db.redis] transaction.op:pageload',
          sort: '-time_spent_percentage()',
          statsPeriod: '7d',
        }),
      })
    );
  });

  it('Most time consuming domains widget', async () => {
    const data = initializeData();

    wrapper = render(
      <MEPSettingProvider forceTransactions>
        <WrappedComponent
          data={data}
          defaultChartSetting={PerformanceWidgetSetting.MOST_TIME_CONSUMING_DOMAINS}
        />
      </MEPSettingProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Time-Consuming Domains'
    );
    expect(await screen.findByRole('button', {name: 'View All'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/insights/backend/http/'
    );
    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          environment: ['prod'],
          field: [
            'project.id',
            'span.domain',
            'sum(span.self_time)',
            'avg(span.self_time)',
            'time_spent_percentage()',
          ],
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'span.category:http',
          sort: '-time_spent_percentage()',
          statsPeriod: '7d',
        }),
      })
    );
  });

  it('Most time consuming resources widget', async () => {
    const data = initializeData();

    wrapper = render(
      <MEPSettingProvider forceTransactions>
        <WrappedComponent
          data={data}
          defaultChartSetting={PerformanceWidgetSetting.MOST_TIME_CONSUMING_RESOURCES}
        />
      </MEPSettingProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Time-Consuming Assets'
    );
    expect(await screen.findByRole('button', {name: 'View All'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/insights/frontend/assets/'
    );
    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          environment: ['prod'],
          field: [
            'sentry.normalized_description',
            'span.op',
            'project.id',
            'span.group',
            'sum(span.self_time)',
            'avg(span.self_time)',
            'time_spent_percentage()',
          ],
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query:
            'has:sentry.normalized_description !sentry.normalized_description:browser-extension://* resource.render_blocking_status:blocking ( span.op:resource.script OR file_extension:css OR file_extension:[woff,woff2,ttf,otf,eot] OR file_extension:[jpg,jpeg,png,gif,svg,webp,apng,avif] OR span.op:resource.img ) transaction.op:pageload',
          sort: '-time_spent_percentage()',
          statsPeriod: '7d',
        }),
      })
    );
  });

  it('should not contain org in link with customer domain', async () => {
    const data = initializeData();
    ConfigStore.set('customerDomain', {
      subdomain: 'sentry',
      organizationUrl: 'https://sentry.sentry.io',
      sentryUrl: 'https://sentry.io',
    });

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_TIME_CONSUMING_RESOURCES}
      />
    );

    expect(await screen.findByRole('button', {name: 'View All'})).toHaveAttribute(
      'href',
      '/insights/frontend/assets/'
    );
  });

  it('Highest cache miss rate transactions widget', async () => {
    const data = initializeData();

    wrapper = render(
      <MEPSettingProvider forceTransactions>
        <WrappedComponent
          data={data}
          defaultChartSetting={
            PerformanceWidgetSetting.HIGHEST_CACHE_MISS_RATE_TRANSACTIONS
          }
        />
      </MEPSettingProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Highest Cache Miss Rates'
    );
    expect(await screen.findByRole('button', {name: 'View All'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/insights/backend/caches/'
    );
    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          cursor: '0:0:1',
          dataset: 'spans',
          environment: ['prod'],
          field: ['transaction', 'project.id', 'cache_miss_rate()'],
          noPagination: true,
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'span.op:[cache.get_item,cache.get]',
          statsPeriod: '7d',
          referrer:
            'api.insights.generic-widget-chart.highest-cache--miss-rate-transactions',
          sort: '-cache_miss_rate()',
        }),
      })
    );
  });

  it('Best Page Opportunities widget', async () => {
    const data = initializeData();

    wrapper = render(
      <MEPSettingProvider forceTransactions>
        <WrappedComponent
          data={data}
          defaultChartSetting={PerformanceWidgetSetting.HIGHEST_OPPORTUNITY_PAGES}
        />
      </MEPSettingProvider>
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Best Page Opportunities'
    );

    expect(eventsMock).toHaveBeenCalledTimes(2);
    expect(eventsMock).toHaveBeenNthCalledWith(
      2,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          field: [
            'project.id',
            'project',
            'transaction',
            'p75(browser.web_vital.lcp.value)',
            'p75(browser.web_vital.fcp.value)',
            'p75(browser.web_vital.cls.value)',
            'p75(browser.web_vital.ttfb.value)',
            'p75(browser.web_vital.inp.value)',
            'opportunity_score(measurements.score.total)',
            'performance_score(measurements.score.total)',
            'count()',
            'count_scores(measurements.score.lcp)',
            'count_scores(measurements.score.fcp)',
            'count_scores(measurements.score.cls)',
            'count_scores(measurements.score.inp)',
            'count_scores(measurements.score.ttfb)',
            'count_scores(measurements.score.total)',
          ],
          query:
            'span.op:[ui.interaction.click,ui.interaction.hover,ui.interaction.drag,ui.interaction.press,ui.webvital.cls,ui.webvital.lcp,pageload,""] avg(measurements.score.total):>=0',
        }),
      })
    );
  });

  it('Most slow frames widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_SLOW_FRAMES}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Slow Frames'
    );

    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          cursor: '0:0:1',
          environment: ['prod'],
          field: ['transaction', 'project.id', 'epm()', 'avg(measurements.frames_slow)'],
          noPagination: true,
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'transaction.op:pageload count():>1 avg(measurements.frames_slow):>0',
          sort: '-avg(measurements.frames_slow)',
          statsPeriod: '7d',
        }),
      })
    );

    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
  });

  it('Most slow frames widget - MEP', async () => {
    const data = initializeData({}, {features: ['dynamic-sampling']});

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_SLOW_FRAMES}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Slow Frames'
    );

    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          cursor: '0:0:1',
          environment: ['prod'],
          field: ['transaction', 'project.id', 'epm()', 'avg(measurements.frames_slow)'],
          noPagination: true,
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'transaction.op:pageload count():>1 avg(measurements.frames_slow):>0',
          sort: '-avg(measurements.frames_slow)',
          statsPeriod: '7d',
        }),
      })
    );

    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
  });

  it('Most frozen frames widget', async () => {
    const data = initializeData();

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.MOST_FROZEN_FRAMES}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Most Frozen Frames'
    );

    expect(eventsMock).toHaveBeenCalledTimes(1);
    expect(eventsMock).toHaveBeenNthCalledWith(
      1,
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          cursor: '0:0:1',
          environment: ['prod'],
          field: [
            'transaction',
            'project.id',
            'epm()',
            'avg(measurements.frames_frozen)',
          ],
          noPagination: true,
          per_page: QUERY_LIMIT_PARAM,
          project: ['-42'],
          query: 'transaction.op:pageload count():>1 avg(measurements.frames_frozen):>0',
          sort: '-avg(measurements.frames_frozen)',
          statsPeriod: '7d',
        }),
      })
    );

    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
  });

  it('loads the slow screens by TTID list when a primary release is selected', async () => {
    const data = initializeData({primaryRelease: '1.0.0'});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/',
      body: [{version: '1.0.0', dateCreated: '2024-01-01T00:00:00Z'}],
    });
    const listMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            transaction: 'MainActivity',
            'project.id': 1,
            'avg(measurements.time_to_initial_display)': 100,
            'count()': 10,
          },
        ],
        meta: {},
      },
      match: [
        MockApiClient.matchQuery({
          referrer: 'api.insights.generic-widget-chart.slow-screens-by-ttid',
        }),
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'1.0.0': {data: [[1704067200, [{count: 100}]]], order: 0}},
      match: [MockApiClient.matchQuery({referrer: 'performance-line-chart-widget'})],
    });

    render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.SLOW_SCREENS_BY_TTID}
      />,
      {initialRouterConfig: data.initialRouterConfig}
    );

    expect(await screen.findByText('MainActivity')).toBeInTheDocument();
    expect(listMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({query: expect.stringContaining('release:1.0.0')}),
      })
    );
  });

  it('loads the slow screens by TTID list when no primary release is selected', async () => {
    const data = initializeData();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/',
      body: [{version: '1.0.0', dateCreated: '2024-01-01T00:00:00Z'}],
    });
    const listMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            transaction: 'MainActivity',
            'project.id': 1,
            'avg(measurements.time_to_initial_display)': 100,
            'count()': 10,
          },
        ],
        meta: {},
      },
      match: [
        MockApiClient.matchQuery({
          referrer: 'api.insights.generic-widget-chart.slow-screens-by-ttid',
        }),
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'1.0.0': {data: [[1704067200, [{count: 100}]]], order: 0}},
      match: [MockApiClient.matchQuery({referrer: 'performance-line-chart-widget'})],
    });

    render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.SLOW_SCREENS_BY_TTID}
      />,
      {initialRouterConfig: data.initialRouterConfig}
    );

    expect(await screen.findByText('MainActivity')).toBeInTheDocument();
    expect(listMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({query: expect.not.stringContaining('release:')}),
      })
    );
  });

  it('queries slow screens by TTID spans without the transaction event type when the event view is for AM1', async () => {
    const data = initializeData();
    data.eventView = generateMobilePerformanceEventView(
      data.location,
      data.projects,
      generateGenericPerformanceEventView(data.location, false),
      false
    );
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/',
      body: [{version: '1.0.0', dateCreated: '2024-01-01T00:00:00Z'}],
    });
    const listMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            transaction: 'MainActivity',
            'project.id': 1,
            'avg(measurements.time_to_initial_display)': 100,
            'count()': 10,
          },
        ],
        meta: {},
      },
      match: [
        MockApiClient.matchQuery({
          referrer: 'api.insights.generic-widget-chart.slow-screens-by-ttid',
        }),
      ],
    });
    const chartMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'1.0.0': {data: [[1704067200, [{count: 100}]]], order: 0}},
      match: [MockApiClient.matchQuery({referrer: 'performance-line-chart-widget'})],
    });

    render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.SLOW_SCREENS_BY_TTID}
      />,
      {initialRouterConfig: data.initialRouterConfig}
    );

    expect(await screen.findByText('MainActivity')).toBeInTheDocument();
    await waitFor(() => expect(chartMock).toHaveBeenCalled());
    expect(listMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          query: 'span.op:ui.load is_transaction:true',
        }),
      })
    );
    expect(chartMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'spans',
          query: 'span.op:ui.load transaction:MainActivity is_transaction:true',
        }),
      })
    );
  });

  it('Able to change widget type from dropdown', async () => {
    const data = initializeData();

    const setRowChartSettings = jest.fn(() => {});

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.FAILURE_RATE_AREA}
        setRowChartSettings={setRowChartSettings}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Failure Rate'
    );

    expect(eventStatsMock).toHaveBeenCalledTimes(1);
    expect(setRowChartSettings).toHaveBeenCalledTimes(0);

    // Open the interactive title dropdown and select a different widget type
    await userEvent.click(await screen.findByRole('button', {name: 'Failure Rate'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Apdex'}));

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Apdex'
    );
    expect(eventStatsMock).toHaveBeenCalledTimes(2);
    expect(setRowChartSettings).toHaveBeenCalledTimes(1);
  });

  it('Chart settings passed from the row are disabled in the dropdown', async () => {
    const data = initializeData();

    const setRowChartSettings = jest.fn(() => {});

    wrapper = render(
      <WrappedComponent
        data={data}
        defaultChartSetting={PerformanceWidgetSetting.FAILURE_RATE_AREA}
        setRowChartSettings={setRowChartSettings}
        rowChartSettings={[
          PerformanceWidgetSetting.FAILURE_RATE_AREA,
          PerformanceWidgetSetting.APDEX_AREA,
        ]}
      />
    );

    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Failure Rate'
    );

    // Open the interactive title dropdown
    await userEvent.click(await screen.findByRole('button', {name: 'Failure Rate'}));

    // Check that the "Apdex" option is disabled by clicking on it,
    // expecting that the selected option doesn't change
    const apdexOption = await screen.findByRole('option', {name: 'Apdex'});
    await userEvent.click(apdexOption);
    expect(await screen.findByTestId('performance-widget-title')).toHaveTextContent(
      'Failure Rate'
    );
  });
});
