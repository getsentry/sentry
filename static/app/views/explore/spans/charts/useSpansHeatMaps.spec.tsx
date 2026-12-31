import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {VisualizeFunction} from 'sentry/views/explore/queryParams/visualize';

import {useSpansHeatMaps} from './useSpansHeatMaps';

const HEAT_MAP_RESPONSE = {
  meta: {
    dataset: 'spans',
    xAxis: {name: 'time', start: 0, end: 0, bucketCount: 1, bucketSize: 60},
    yAxis: {
      name: 'span.duration',
      start: 0,
      end: 1,
      bucketCount: 1,
      bucketSize: 1,
      valueType: 'duration',
      valueUnit: null,
    },
    zAxis: {name: 'count()', start: 1, end: 1},
  },
  values: [{xAxis: 0, yAxis: 0, zAxis: 1}],
};

describe('useSpansHeatMaps', () => {
  const organization = OrganizationFixture({features: ['explore-dev-features']});
  const duration = new VisualizeFunction('heatmap(span.duration)');
  const initialProps = {enabled: true, query: '', visualizes: [duration], width: 1000};
  let boundsRequest: jest.Mock;
  let heatMapRequest: jest.Mock;
  let percentilesRequest: jest.Mock;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    percentilesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });
    boundsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'min(span.duration)': 1,
            'p95(span.duration)': 100,
            'p99(span.duration)': 200,
            'max(span.duration)': 100_000,
            'count()': 50_000,
          },
        ],
      },
    });
    heatMapRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-heatmap/',
      body: HEAT_MAP_RESPONSE,
    });
  });

  it('shares one heat map between charts with the same Y axis', async () => {
    const {result} = renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps: {
        ...initialProps,
        visualizes: [duration, duration, new VisualizeFunction('count(span.duration)')],
      },
    });

    await waitFor(() => expect(result.current['span.duration']?.data).toBeDefined());
    expect(heatMapRequest).toHaveBeenCalledTimes(1);
    expect(heatMapRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          yAxis: 'span.duration',
          yMin: 1,
          yMax: expect.any(Number),
        }),
      })
    );
  });

  it('requests only the Y axes that are charted', async () => {
    renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps: {
        ...initialProps,
        visualizes: [new VisualizeFunction('heatmap(span.self_time)')],
      },
    });

    await waitFor(() => expect(heatMapRequest).toHaveBeenCalledTimes(1));
    expect(heatMapRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.objectContaining({yAxis: 'span.self_time'})})
    );
    expect(boundsRequest).toHaveBeenCalledTimes(1);
    expect(percentilesRequest).toHaveBeenCalledTimes(1);
    expect(percentilesRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({
          yAxis: ['p99(span.self_time)', 'p75(span.self_time)', 'p50(span.self_time)'],
        }),
      })
    );
  });

  it('requests nothing without a heat map', () => {
    renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps: {
        ...initialProps,
        visualizes: [new VisualizeFunction('count(span.duration)')],
      },
    });

    expect(heatMapRequest).not.toHaveBeenCalled();
    expect(boundsRequest).not.toHaveBeenCalled();
    expect(percentilesRequest).not.toHaveBeenCalled();
  });

  it('loads without bounds when the URL turns the outlier cutoff off', async () => {
    renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps,
      initialRouterConfig: {
        location: {pathname: '/explore/traces/', query: {outlierCutoff: 'off'}},
      },
    });

    await waitFor(() => expect(heatMapRequest).toHaveBeenCalledTimes(1));
    expect(heatMapRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.objectContaining({query: ''})})
    );
  });

  it('does not refetch when the chart is collapsed', async () => {
    const {result, rerender} = renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps,
    });
    await waitFor(() => expect(result.current['span.duration']?.data).toBeDefined());

    rerender({...initialProps, visualizes: [duration.replace({visible: false})]});
    rerender(initialProps);

    await waitFor(() => expect(result.current['span.duration']?.data).toBeDefined());
    expect(heatMapRequest).toHaveBeenCalledTimes(1);
  });

  it('sizes the buckets from the plot, not the whole chart', async () => {
    renderHookWithProviders(useSpansHeatMaps, {
      organization,
      // The full width would be enough for a 1h interval, but the plot isn't
      initialProps: {...initialProps, width: 841},
    });

    await waitFor(() => expect(heatMapRequest).toHaveBeenCalledTimes(1));
    expect(heatMapRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({interval: '3h', yBuckets: 44}),
      })
    );
  });

  it('waits for the charts to be measured', async () => {
    const {result, rerender} = renderHookWithProviders(useSpansHeatMaps, {
      organization,
      initialProps: {...initialProps, width: 0},
    });
    await waitFor(() =>
      expect(result.current['span.duration']?.outliers.isPending).toBe(false)
    );
    expect(heatMapRequest).not.toHaveBeenCalled();

    rerender(initialProps);

    await waitFor(() => expect(heatMapRequest).toHaveBeenCalledTimes(1));
  });
});
