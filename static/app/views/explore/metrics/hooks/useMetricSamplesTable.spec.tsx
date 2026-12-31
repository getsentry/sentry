import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {SAMPLING_MODE} from 'sentry/views/explore/hooks/useProgressiveQuery';

import {MockMetricQueryParamsContext} from './testUtils';
import {useMetricSamplesTable} from './useMetricSamplesTable';

describe('useMetricSamplesTable', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({
        projects: [1, 2],
        datetime: {start: null, end: null, period: '24h', utc: null},
        environments: ['prod'],
      })
    );
    jest.clearAllMocks();
  });

  it('triggers the high accuracy request when there is no data and a partial scan', async () => {
    const mockNormalRequestUrl = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [], meta: {dataScanned: 'partial', fields: {}}},
      method: 'GET',
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.query.sampling === SAMPLING_MODE.NORMAL;
        },
      ],
    });
    const mockHighAccuracyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.query.sampling === SAMPLING_MODE.HIGH_ACCURACY;
        },
      ],
      method: 'GET',
      body: {data: [{id: '1'}], meta: {fields: {}}},
    });
    renderHookWithProviders(useMetricSamplesTable, {
      additionalWrapper: MockMetricQueryParamsContext,
      initialProps: {
        traceMetric: {name: 'test metric', type: 'counter'},
        fields: [],
        limit: 100,
        ingestionDelaySeconds: 0,
      },
    });

    expect(mockNormalRequestUrl).toHaveBeenCalledTimes(1);
    expect(mockNormalRequestUrl).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({sampling: SAMPLING_MODE.NORMAL}),
      })
    );

    await waitFor(() => {
      expect(mockHighAccuracyRequest).toHaveBeenCalledTimes(1);
    });
    expect(mockHighAccuracyRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({sampling: SAMPLING_MODE.HIGH_ACCURACY}),
      })
    );
  });

  it('simple usage', async () => {
    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{id: '1'}], meta: {fields: {}}},
      method: 'GET',
    });

    renderHookWithProviders(useMetricSamplesTable, {
      additionalWrapper: MockMetricQueryParamsContext,
      initialProps: {
        traceMetric: {name: 'test.metric', type: 'counter'},
        fields: ['trace', 'timestamp'],
        limit: 50,
        ingestionDelaySeconds: 0,
      },
    });

    await waitFor(() => {
      expect(mockRequest).toHaveBeenCalledTimes(1);
    });

    expect(mockRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({
          query:
            'metric.name:test.metric metric.type:[counter,exemplar] ( has:sentry.span_id OR !origin:auto.otlp.metrics )',
          dataset: 'tracemetrics',
          environment: ['prod'],
          field: [
            'id',
            'project.id',
            'trace',
            'span_id',
            'sentry.span_id',
            'metric.type',
            'metric.name',
            'timestamp',
            'origin',
          ],
          orderby: ['-timestamp'],
          per_page: 50,
          project: ['1', '2'],
          referrer: 'api.explore.metric-samples-table',
          sampling: SAMPLING_MODE.NORMAL,
          sort: '-timestamp',
        }),
      })
    );
  });

  it('queries the stored metric and the attribute of a virtual metric', async () => {
    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [], meta: {fields: {}}},
      method: 'GET',
    });

    renderHookWithProviders(useMetricSamplesTable, {
      additionalWrapper: MockMetricQueryParamsContext,
      initialProps: {
        traceMetric: {
          name: 'browser.web_vital.lcp.score',
          type: 'distribution',
          unit: 'ratio',
        },
        fields: ['trace', 'timestamp'],
        limit: 50,
        ingestionDelaySeconds: 0,
      },
    });

    await waitFor(() => {
      expect(mockRequest).toHaveBeenCalledTimes(1);
    });

    expect(mockRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({
          query:
            'metric.name:browser.web_vital.lcp metric.type:distribution metric.unit:millisecond',
          field: expect.arrayContaining(['tags[score.ratio.lcp,percentage]']),
        }),
      })
    );
  });

  it('uses relative delayed periods for ingestion delay windows', async () => {
    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{id: '1'}], meta: {fields: {}}},
      method: 'GET',
    });

    renderHookWithProviders(useMetricSamplesTable, {
      additionalWrapper: MockMetricQueryParamsContext,
      initialProps: {
        traceMetric: {name: 'test.metric', type: 'counter'},
        fields: ['trace'],
        limit: 50,
        ingestionDelaySeconds: 120,
      },
    });

    await waitFor(() => {
      expect(mockRequest).toHaveBeenCalledTimes(1);
    });

    expect(mockRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({statsPeriodStart: '24h', statsPeriodEnd: '120s'}),
      })
    );
  });
});
