import type {ReactNode} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {VisualizeFunction} from 'sentry/views/explore/queryParams/visualize';
import {SpansQueryParamsProvider} from 'sentry/views/explore/spans/spansQueryParamsProvider';

import {shouldTriggerHighAccuracy, useExploreTimeseries} from './useExploreTimeseries';
import {SAMPLING_MODE} from './useProgressiveQuery';

function Wrapper({children}: {children: ReactNode}) {
  return <SpansQueryParamsProvider>{children}</SpansQueryParamsProvider>;
}

describe('useExploreTimeseries', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    jest.clearAllMocks();
  });

  it('keeps transformations aligned after sorting and deduplicating axes', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });
    renderHookWithProviders(() => useExploreTimeseries({query: '', enabled: true}), {
      organization: OrganizationFixture({
        features: ['explore-interpolation-and-smoothing'],
      }),
      additionalWrapper: Wrapper,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/explore/traces/',
          query: {
            aggregateField: [
              {yAxes: ['count(span.duration)'], transformations: ['smooth(sma,5)']},
              {yAxes: ['avg(span.duration)'], transformations: ['fill(zero)']},
              {yAxes: ['count(span.duration)'], transformations: ['smooth(sma,5)']},
            ].map(field => JSON.stringify(field)),
          },
        },
      },
    });

    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    expect(request.mock.lastCall![1].query).toEqual(
      expect.objectContaining({
        yAxis: ['avg(span.duration)', 'count(span.duration)', 'count(span.duration)'],
        'transformations[0]': ['fill(zero)'],
        'transformations[1]': ['smooth(sma,5)'],
      })
    );
    expect(request.mock.lastCall![1].query).not.toHaveProperty('transformations[2]');
  });

  it('keeps the same data across rerenders with equal query extras', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: [{...TimeSeriesFixture(), yAxis: 'count(span.duration)'}]},
    });
    const {result, rerender} = renderHookWithProviders(
      ({caseInsensitive}: {caseInsensitive: boolean}) =>
        useExploreTimeseries({query: '', enabled: true, queryExtras: {caseInsensitive}}),
      {additionalWrapper: Wrapper, initialProps: {caseInsensitive: false}}
    );

    await waitFor(() => expect(result.current.result.isPending).toBe(false));
    const {data} = result.current.result;
    expect(data).toHaveProperty(['count(span.duration)']);

    rerender({caseInsensitive: false});

    expect(result.current.result.data).toBe(data);
  });

  it('triggers the high accuracy request when there is no data and a partial scan', async () => {
    const mockTimeSeries = TimeSeriesFixture();

    const mockNormalRequestUrl = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {
        timeSeries: [
          {
            ...mockTimeSeries,
            yAxis: 'count(span.duration)',
            values: [{...mockTimeSeries.values[0]!, value: 0}],
            meta: {...mockTimeSeries.meta, dataScanned: 'partial'},
          },
        ],
      },
      method: 'GET',
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.query.sampling === SAMPLING_MODE.NORMAL;
        },
      ],
    });
    const mockHighAccuracyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      match: [
        function (_url: string, options: Record<string, any>) {
          return options.query.sampling === SAMPLING_MODE.HIGH_ACCURACY;
        },
      ],
      method: 'GET',
    });
    renderHookWithProviders(
      () => useExploreTimeseries({query: 'test value', enabled: true}),
      {additionalWrapper: Wrapper}
    );

    expect(mockNormalRequestUrl).toHaveBeenCalledTimes(1);
    expect(mockNormalRequestUrl).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({
        query: expect.objectContaining({
          sampling: SAMPLING_MODE.NORMAL,
          query: 'test value',
        }),
      })
    );

    await waitFor(() => {
      expect(mockHighAccuracyRequest).toHaveBeenCalledTimes(1);
    });
    expect(mockHighAccuracyRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({
        query: expect.objectContaining({
          sampling: SAMPLING_MODE.HIGH_ACCURACY,
          query: 'test value',
        }),
      })
    );
  });

  it('disables extrapolation', async () => {
    const mockNonExtrapolatedRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      match: [
        function (_url: string, options: Record<string, any>) {
          return (
            options.query.sampling === SAMPLING_MODE.HIGH_ACCURACY &&
            options.query.disableAggregateExtrapolation === '1'
          );
        },
      ],
      method: 'GET',
    });

    renderHookWithProviders(
      () => useExploreTimeseries({query: 'test value', enabled: true}),
      {
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {extrapolate: '0'},
          },
        },
      }
    );

    await waitFor(() => expect(mockNonExtrapolatedRequest).toHaveBeenCalledTimes(1));
    expect(mockNonExtrapolatedRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({
        query: expect.objectContaining({
          disableAggregateExtrapolation: '1',
          sampling: SAMPLING_MODE.HIGH_ACCURACY,
          query: 'test value',
        }),
      })
    );
  });

  it('forwards a bracketed list with whitespace between items unchanged', async () => {
    // The grammar allows `key:[a, b]`, but re-serializing through the legacy
    // token splitter used to break the list on the space and quote each half,
    // so the chart queried for something the table never filtered on.
    const query =
      'span.op:pageload sentry.segment.name:["/issues/", "/issues/:groupId/"]';

    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      method: 'GET',
    });

    renderHookWithProviders(() => useExploreTimeseries({query, enabled: true}), {
      additionalWrapper: Wrapper,
    });

    await waitFor(() => expect(mockRequest).toHaveBeenCalled());
    expect(mockRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({query: expect.objectContaining({query})})
    );
  });

  it('orders the top groups by every aggregate sort when several are given', async () => {
    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      method: 'GET',
    });

    renderHookWithProviders(() => useExploreTimeseries({query: '', enabled: true}), {
      additionalWrapper: Wrapper,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/explore/traces/',
          query: {
            mode: 'aggregate',
            aggregateField: [
              JSON.stringify({groupBy: 'span.op'}),
              JSON.stringify({yAxes: ['count(span.duration)']}),
              JSON.stringify({yAxes: ['max(span.duration)']}),
            ],
            aggregateSort: ['-count(span.duration)', '-max(span.duration)'],
          },
        },
      },
    });

    await waitFor(() => expect(mockRequest).toHaveBeenCalled());
    expect(mockRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({
        query: expect.objectContaining({
          sort: ['-count_span_duration', '-max_span_duration'],
        }),
      })
    );
  });

  it('does not query when the only series has an invalid conditional filter', () => {
    const mockRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      method: 'GET',
    });

    renderHookWithProviders(
      () => useExploreTimeseries({query: 'test value', enabled: true}),
      {
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {
              aggregateField: [
                JSON.stringify({groupBy: ''}),
                JSON.stringify({
                  yAxes: ['count_if(`p95(span.duration):>100`,span.duration)'],
                }),
              ],
            },
          },
        },
      }
    );

    expect(mockRequest).not.toHaveBeenCalled();
  });
});

describe('shouldTriggerHighAccuracy', () => {
  beforeEach(() => {
    PageFiltersStore.reset();
  });

  it.each([
    {sampleCount: 0, expected: true},
    {sampleCount: 4, expected: false},
  ])(
    'uses the sample count after visible transformations ($sampleCount)',
    ({sampleCount, expected}) => {
      const transformed = TimeSeriesFixture({
        yAxis: 'count(span.duration)',
        requestedTransformations: ['smooth(sma,5)'],
        meta: {
          valueType: 'integer',
          valueUnit: null,
          interval: 1000,
          dataScanned: 'partial',
        },
        values: [{timestamp: 1000, value: 14, sampleCount}],
      });
      const raw = TimeSeriesFixture({
        yAxis: 'count(span.duration)',
        requestedTransformations: [],
        values: [{timestamp: 1000, value: 97, sampleCount: 97}],
      });

      expect(
        shouldTriggerHighAccuracy(
          {'count(span.duration)': [transformed, raw]},
          [
            new VisualizeFunction('count(span.duration)', {
              transformations: ['smooth(sma,5)'],
            }),
          ],
          false
        )
      ).toBe(expected);
    }
  );
});
