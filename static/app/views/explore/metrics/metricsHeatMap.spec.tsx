import type {ReactNode} from 'react';
import {HeatMapSeriesFixture} from 'sentry-fixture/heatMapSeries';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {HeatMapSeries} from 'sentry/views/dashboards/widgets/common/types';
import type {HeatMapZoomContext} from 'sentry/views/dashboards/widgets/heatMapWidget/heatMapWidgetVisualization';

import {defaultMetricQuery, encodeMetricQueryParams} from './metricQuery';
import {MetricsHeatMap} from './metricsHeatMap';
import {MetricsQueryParamsProvider} from './metricsQueryParams';
import {
  MultiMetricsQueryParamsProvider,
  useMultiMetricsQueryParams,
} from './multiMetricsQueryParams';

jest.mock(
  'sentry/views/dashboards/widgets/heatMapWidget/heatMapWidgetVisualization',
  () => ({
    ...jest.requireActual(
      'sentry/views/dashboards/widgets/heatMapWidget/heatMapWidgetVisualization'
    ),
    HeatMapWidgetVisualization: ({
      onZoom,
      showConfidence,
    }: {
      onZoom: (context: HeatMapZoomContext) => void;
      showConfidence: boolean;
    }) => (
      <button
        aria-description={showConfidence ? 'Marks low confidence' : undefined}
        onClick={() =>
          onZoom({
            timestampStart: Date.UTC(2025, 0, 1, 10, 0, 30),
            timestampEnd: Date.UTC(2025, 0, 1, 11, 0, 30),
            valueMin: 1,
            valueMax: 5,
          })
        }
      >
        Zoom
      </button>
    ),
  })
);

function FirstMetricQueryProvider({children}: {children: ReactNode}) {
  const [metricQuery] = useMultiMetricsQueryParams();
  return (
    <MetricsQueryParamsProvider
      traceMetric={metricQuery!.metric}
      queryParams={metricQuery!.queryParams}
      setQueryParams={() => {}}
      setTraceMetric={() => {}}
      removeMetric={() => {}}
    >
      {children}
    </MetricsQueryParamsProvider>
  );
}

describe('MetricsHeatMap', () => {
  it('pushes the zoomed value filter and time range in one history entry when zooming', async () => {
    const metric = encodeMetricQueryParams({
      ...defaultMetricQuery(),
      metric: {name: 'm', type: 'distribution'},
    });
    const initialQuery = {metric, project: '1', statsPeriod: '24h'};
    const {router} = render(
      <MultiMetricsQueryParamsProvider>
        <FirstMetricQueryProvider>
          <MetricsHeatMap
            actions={null}
            queryLabel="A"
            heatMapData={{
              error: null,
              isFetching: false,
              isPartial: false,
              isPending: false,
              series: HeatMapSeriesFixture({values: [{xAxis: 0, yAxis: 0, zAxis: 1}]}),
            }}
          />
        </FirstMetricQueryProvider>
      </MultiMetricsQueryParamsProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/metrics/',
            query: initialQuery,
          },
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Zoom'}));
    await waitFor(() => expect(router.location.query.statsPeriod).toBeUndefined());
    const zoomedQuery = router.location.query;
    act(() => router.navigate(-1));

    expect(zoomedQuery).toEqual({
      metric: expect.stringContaining('value:>=1 value:<5'),
      project: '1',
      start: '2025-01-01T10:00:00',
      end: '2025-01-01T11:01:00',
    });
    expect(router.location.query).toEqual(initialQuery);
  });

  describe('Confidence layer', () => {
    function HeatMapWithConfidence({series}: {series: HeatMapSeries}) {
      return (
        <MultiMetricsQueryParamsProvider>
          <FirstMetricQueryProvider>
            <MetricsHeatMap
              actions={null}
              queryLabel="A"
              heatMapData={{
                error: null,
                isFetching: false,
                isPartial: false,
                isPending: false,
                series,
              }}
            />
          </FirstMetricQueryProvider>
        </MultiMetricsQueryParamsProvider>
      );
    }

    const lowConfidence = HeatMapSeriesFixture({
      values: [{xAxis: 0, yAxis: 0, zAxis: 1, confidence: 'low'}],
    });
    const highConfidence = HeatMapSeriesFixture({
      values: [{xAxis: 0, yAxis: 0, zAxis: 1, confidence: 'high'}],
    });

    const organization = OrganizationFixture({
      features: ['data-browsing-time-series-confidence'],
    });

    it('turns off the low confidence markers', async () => {
      render(<HeatMapWithConfidence series={lowConfidence} />, {organization});

      const chart = screen.getByRole('button', {name: 'Zoom'});
      expect(chart).toHaveAccessibleDescription('Marks low confidence');

      await userEvent.click(screen.getByRole('button', {name: 'Chart layers'}));
      await userEvent.click(screen.getByRole('option', {name: 'Confidence'}));

      expect(chart).not.toHaveAccessibleDescription();
    });

    it('cannot be selected without low confidence data', async () => {
      render(<HeatMapWithConfidence series={highConfidence} />, {organization});

      await userEvent.click(screen.getByRole('button', {name: 'Chart layers'}));

      expect(screen.getByRole('option', {name: 'Confidence'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('is not offered without the flag', () => {
      render(<HeatMapWithConfidence series={lowConfidence} />);

      expect(
        screen.getByRole('button', {name: 'Zoom'})
      ).not.toHaveAccessibleDescription();
      expect(
        screen.queryByRole('button', {name: 'Chart layers'})
      ).not.toBeInTheDocument();
    });
  });
});
