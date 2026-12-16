import type {ReactNode} from 'react';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {initializeTraceMetricsTest} from 'sentry-fixture/tracemetrics';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {MetricsQueryParamsProvider} from 'sentry/views/explore/metrics/metricsQueryParams';
import {MultiMetricsQueryParamsProvider} from 'sentry/views/explore/metrics/multiMetricsQueryParams';
import {webVitalScoreMetric} from 'sentry/views/explore/metrics/virtualMetrics';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {ReadableQueryParams} from 'sentry/views/explore/queryParams/readableQueryParams';
import {VisualizeFunction} from 'sentry/views/explore/queryParams/visualize';

import {MetricsSamplesExportModalButton} from './metricsSamplesExportModalButton';

const mockDownloadFromHref = jest.fn();
jest.mock('sentry/utils/downloadFromHref', () => ({
  downloadFromHref: (...args: unknown[]) => mockDownloadFromHref(...args),
}));

const TRACE_METRIC: TraceMetric = {name: 'llm.token_usage', type: 'distribution'};
const SUM_AGGREGATE = 'sum(value,llm.token_usage,distribution,-)';

const fields = ['timestamp', 'value'];

const tableData = [
  {id: '1', timestamp: '2026-08-07T00:00:00Z', value: 17},
  {id: '2', timestamp: '2026-08-07T00:01:00Z', value: 13},
];

describe('MetricsSamplesExportModalButton', () => {
  const {organization} = initializeTraceMetricsTest();

  function renderButton({
    isError = false,
    isLoading = false,
    rows = tableData,
    sortBys = [{field: 'timestamp', kind: 'desc'}],
    traceMetric = TRACE_METRIC,
  }: {
    isError?: boolean;
    isLoading?: boolean;
    rows?: Array<Record<string, unknown>>;
    sortBys?: Array<{field: string; kind: 'asc' | 'desc'}>;
    traceMetric?: TraceMetric;
  } = {}) {
    const queryParams = new ReadableQueryParams({
      extrapolate: true,
      mode: Mode.SAMPLES,
      query: 'model:gpt-5',
      cursor: '',
      fields,
      sortBys,
      aggregateCursor: '',
      aggregateFields: [new VisualizeFunction(SUM_AGGREGATE)],
      aggregateSortBys: [{field: SUM_AGGREGATE, kind: 'desc'}],
    });

    function Wrapper({children}: {children: ReactNode}) {
      return (
        <MultiMetricsQueryParamsProvider>
          <MetricsQueryParamsProvider
            traceMetric={traceMetric}
            queryParams={queryParams}
            setQueryParams={() => {}}
            setTraceMetric={() => {}}
            removeMetric={() => {}}
          >
            {children}
          </MetricsQueryParamsProvider>
        </MultiMetricsQueryParamsProvider>
      );
    }

    render(
      <Wrapper>
        <MetricsSamplesExportModalButton
          fields={fields}
          isError={isError}
          isLoading={isLoading}
          tableData={rows}
          traceMetric={traceMetric}
        />
      </Wrapper>,
      {organization}
    );
    renderGlobalModal();
  }

  /** Renders, exports, and resolves with the `query_info` the server export received. */
  async function submitExport(options?: Parameters<typeof renderButton>[0]) {
    const exportRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-export/`,
      method: 'POST',
      body: {},
    });

    renderButton(options);
    await userEvent.click(screen.getByRole('button', {name: 'Export'}));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {name: 'Export'})
    );

    await waitFor(() => {
      expect(exportRequest).toHaveBeenCalled();
    });

    return exportRequest.mock.calls[0][1].data.query_info;
  }

  let eventsRequest: jest.Mock;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({datetime: {start: null, end: null, period: '24h', utc: null}})
    );
    eventsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {data: []},
    });
  });

  it('asks the server export for the accuracy the table escalates to', async () => {
    const queryInfo = await submitExport();

    expect(queryInfo.sampling).toBe('HIGHEST_ACCURACY');
  });

  it('counts rows with the export query when the user has narrowed the search', async () => {
    renderButton();

    await waitFor(() => {
      expect(eventsRequest).toHaveBeenCalled();
    });
    const countQueries = eventsRequest.mock.calls.map(
      ([, options]) => options.query.query
    );

    expect(countQueries).toContain(
      'model:gpt-5 metric.name:llm.token_usage metric.type:distribution'
    );
  });

  it('counts rows over the ingestion-delayed window the table shows', async () => {
    renderButton();

    await waitFor(() => {
      expect(eventsRequest).toHaveBeenCalled();
    });
    const countQueries = eventsRequest.mock.calls.map(([, options]) => options.query);

    expect(countQueries).toEqual(
      countQueries.map(() =>
        expect.objectContaining({statsPeriodStart: '24h', statsPeriodEnd: '120s'})
      )
    );
  });

  it('narrows the server export to the panel metric when exporting more rows than are loaded', async () => {
    const queryInfo = await submitExport();

    expect(queryInfo).toEqual(
      expect.objectContaining({
        dataset: 'tracemetrics',
        query: 'model:gpt-5 metric.name:llm.token_usage metric.type:distribution',
        sort: ['-timestamp'],
      })
    );
  });

  it('exports the ingestion-delayed window the table shows', async () => {
    const queryInfo = await submitExport();

    expect(queryInfo).toEqual(
      expect.objectContaining({
        statsPeriodStart: '24h',
        statsPeriodEnd: '120s',
        statsPeriod: undefined,
      })
    );
  });

  it('exports the fields the samples table always queries when only some are selected', async () => {
    const queryInfo = await submitExport();

    expect(queryInfo.field).toEqual(expect.arrayContaining(fields));
  });

  it('exports and sorts by the score for a web vital score metric', async () => {
    const scoreMetric = webVitalScoreMetric('lcp');
    const queryInfo = await submitExport({
      sortBys: [{field: 'value', kind: 'desc'}],
      traceMetric: scoreMetric,
    });

    expect(queryInfo.field).toContain(scoreMetric.attribute);
    expect(queryInfo.field).not.toContain('value');
    expect(queryInfo.sort).toEqual([`-${scoreMetric.attribute}`]);
  });

  it('disables the button when the table has no rows', () => {
    renderButton({rows: []});

    expect(screen.getByRole('button', {name: 'Export'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('disables the button when the table errored', () => {
    renderButton({isError: true});

    expect(screen.getByRole('button', {name: 'Export'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
