import type {ECharts, LineSeriesOption} from 'echarts';
import type {CallbackDataParams} from 'echarts/types/dist/shared';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {BAND_Z} from 'sentry/components/charts/bands/bandShapes';
import {ANNOTATION_BAND_SERIES_ID} from 'sentry/components/charts/bands/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {ANNOTATION_MARKERS_SERIES_ID} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {DROPPED_DATA_SERIES_ID} from 'sentry/components/droppedData/band/useDroppedDataBand';
import type {EChartClickHandler} from 'sentry/types/echarts';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {sampleDurationTimeSeries} from './fixtures/sampleDurationTimeSeries';
import {sampleThroughputTimeSeries} from './fixtures/sampleThroughputTimeSeries';
import {Area} from './plottables/area';
import {Line} from './plottables/line';
import {
  LOW_CONFIDENCE_AREAS_NAME,
  TimeSeriesWidgetVisualization,
} from './timeSeriesWidgetVisualization';

jest.mock('sentry/components/charts/baseChart', () => {
  const actual = jest.requireActual('sentry/components/charts/baseChart');
  return {...actual, BaseChart: jest.fn(actual.BaseChart)};
});

jest.mock('sentry/components/charts/utils', () => ({
  ...jest.requireActual('sentry/components/charts/utils'),
  isChartHovered: () => true,
}));

const plottables = [
  new Line(sampleThroughputTimeSeries),
  new Line(sampleDurationTimeSeries),
];

const releases = [
  {
    version: 'ui@0.1.2',
    timestamp: new Date(sampleThroughputTimeSeries.values[2]!.timestamp).toISOString(),
  },
];

const annotations: AnnotationItem[] = [
  {
    id: 'release:ui@0.1.2',
    kind: 'release',
    category: 'release',
    start: sampleThroughputTimeSeries.values[2]!.timestamp,
    title: 'ui@0.1.2',
  },
];

describe('TimeSeriesWidgetVisualization', () => {
  it('lists release lines in the legend', async () => {
    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        releases={releases}
        showReleaseAs="line"
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /more/}));

    expect(screen.getByRole('option', {name: 'Releases'})).toBeInTheDocument();
  });

  it('leaves release bubbles out of the legend', async () => {
    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        releases={releases}
        showReleaseAs="bubble"
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /more/}));

    expect(screen.getByRole('option', {name: 'eps()'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Releases'})).not.toBeInTheDocument();
  });

  it('draws annotations as a band aligned to the chart buckets', () => {
    render(
      <TimeSeriesWidgetVisualization plottables={plottables} annotations={annotations} />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const annotationBand = series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID);

    expect(annotationBand?.data).toEqual(
      sampleThroughputTimeSeries.values.map(({timestamp}, index) =>
        expect.objectContaining({start: timestamp, items: index === 2 ? annotations : []})
      )
    );
    expect(series?.find(({name}) => name === 'Releases')).toBeUndefined();
  });

  it('draws the bands above the plotted series so their highlight covers them', () => {
    const {timestamp: start} = sampleThroughputTimeSeries.values[2]!;

    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotations={annotations}
        droppedData={{
          dataset: DiscoverDatasets.SPANS,
          droppedEvents: [OutcomeRowFixture({start, count: 10})],
        }}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];

    expect(series).toEqual(
      expect.arrayContaining([
        expect.objectContaining({id: DROPPED_DATA_SERIES_ID, z: BAND_Z}),
        expect.objectContaining({id: ANNOTATION_BAND_SERIES_ID, z: BAND_Z}),
      ])
    );
  });

  it('shows the same tooltip on the annotation and dropped data bands for a bucket', async () => {
    const {timestamp: start} = sampleThroughputTimeSeries.values[2]!;
    const end = start + sampleThroughputTimeSeries.meta.interval;

    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotations={annotations}
        droppedData={{
          dataset: DiscoverDatasets.SPANS,
          droppedEvents: [OutcomeRowFixture({start, end, count: 10})],
        }}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    function hoverBand(id: string, dataIndex: number) {
      const formatter = series?.find(item => item.id === id)?.tooltip?.formatter as (
        params: CallbackDataParams
      ) => string;
      return act(() => formatter({dataIndex} as CallbackDataParams));
    }

    const fromAnnotations = await hoverBand(ANNOTATION_BAND_SERIES_ID, 2);
    const fromDroppedData = await hoverBand(DROPPED_DATA_SERIES_ID, 0);

    expect(fromAnnotations).toBe(fromDroppedData);
    expect(fromAnnotations).toContain('Dropped Spans');
    expect(fromAnnotations).toContain('Release');
  });

  it('calls onAnnotationClick with the bucket of a clicked pinned marker', () => {
    const {timestamp: start} = sampleThroughputTimeSeries.values[2]!;
    const pinned: AnnotationItem = {
      id: 'timeseriesAnnotation:1',
      kind: 'timeseriesAnnotation',
      category: 'sentry_outage',
      start,
      title: 'Span ingestion outage',
      pinned: true,
    };
    const onAnnotationClick = jest.fn();

    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotations={[pinned]}
        onAnnotationClick={onAnnotationClick}
      />
    );

    const {onClick} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    onClick?.(
      {
        seriesId: ANNOTATION_MARKERS_SERIES_ID,
        dataIndex: 0,
      } as Parameters<EChartClickHandler>[0],
      {} as ECharts
    );

    expect(onAnnotationClick).toHaveBeenCalledWith(
      expect.objectContaining({
        start,
        end: start + sampleThroughputTimeSeries.meta.interval,
        items: [pinned],
      })
    );
  });

  describe('confidence', () => {
    const lowConfidencePlottables = [
      new Line(
        TimeSeriesFixture({
          values: [
            {timestamp: 1729796400000, value: 10},
            {timestamp: 1729798200000, value: 20, confidence: 'low'},
            {timestamp: 1729800000000, value: 30},
          ],
        })
      ),
    ];

    function lowConfidenceAreas() {
      const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      return series?.find(({id}) => id === LOW_CONFIDENCE_AREAS_NAME);
    }

    function plottedLines() {
      const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      return series?.filter(item => item.type === 'line') as LineSeriesOption[];
    }

    it('plots low-confidence buckets in the same series as the rest of the data', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={lowConfidencePlottables}
          showConfidence
        />
      );

      expect(plottedLines()).toHaveLength(1);
      expect(plottedLines()[0]?.lineStyle?.opacity).toBeUndefined();
    });

    it('fades low-confidence stretches when more than one line is plotted', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={[
            ...lowConfidencePlottables,
            new Line(
              TimeSeriesFixture({
                yAxis: 'p50(span.duration)',
                values: [
                  {timestamp: 1729796400000, value: 5},
                  {timestamp: 1729798200000, value: 15},
                  {timestamp: 1729800000000, value: 25},
                ],
              })
            ),
          ]}
          showConfidence
        />
      );

      // Faded by blending into the background, so the line stays opaque
      const lines = plottedLines();
      expect(lines.map(item => item.lineStyle?.opacity)).toEqual([
        undefined,
        undefined,
        undefined,
        undefined,
      ]);
      expect(lines.map(item => defined(item.lineStyle?.color))).toEqual([
        false,
        true,
        false,
        false,
      ]);
      expect(lines[1]?.lineStyle?.color).not.toEqual(lines[1]?.color);
    });

    it('keeps stacked areas stacked when their low-confidence buckets differ', () => {
      const timestamps = [1729796400000, 1729798200000, 1729800000000, 1729801800000];
      const stackedAreas = [0, 2].map(
        lowConfidenceIndex =>
          new Area(
            TimeSeriesFixture({
              yAxis: `p${lowConfidenceIndex}(span.duration)`,
              values: timestamps.map((timestamp, index) => ({
                timestamp,
                value: 10,
                confidence: index === lowConfidenceIndex ? 'low' : 'high',
              })),
            })
          )
      );

      render(<TimeSeriesWidgetVisualization plottables={stackedAreas} showConfidence />);

      const stacks = plottedLines().map(item => item.stack);
      expect(stacks).toHaveLength(2);
      expect(stacks[0]).toBeTruthy();
      expect(stacks[0]).toBe(stacks[1]);
    });

    it('plots stacked areas on shared timestamps when their data differs', () => {
      const timestamps = [1729796400000, 1729798200000, 1729800000000];
      const stackedAreas = [
        new Area(
          TimeSeriesFixture({
            yAxis: 'p50(span.duration)',
            values: timestamps.map((timestamp, index) => ({
              timestamp,
              value: 10,
              incomplete: index === timestamps.length - 1,
            })),
          })
        ),
        new Area(
          TimeSeriesFixture({
            yAxis: 'p75(span.duration)',
            values: timestamps.slice(1).map(timestamp => ({timestamp, value: 10})),
          })
        ),
      ];

      render(<TimeSeriesWidgetVisualization plottables={stackedAreas} />);

      const lines = plottedLines();
      expect(lines).toHaveLength(2);
      expect(lines[0]!.stack).toBe(lines[1]!.stack);
      for (const line of lines) {
        expect(
          (line.data as Array<{value: [number, unknown]}>).map(point => point.value[0])
        ).toEqual(timestamps);
      }
    });

    it('does not hatch low-confidence buckets by default', () => {
      render(<TimeSeriesWidgetVisualization plottables={lowConfidencePlottables} />);

      expect(lowConfidenceAreas()).toBeUndefined();
    });

    it('hatches low-confidence buckets with showConfidence', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={lowConfidencePlottables}
          showConfidence
        />
      );

      expect(lowConfidenceAreas()).toBeDefined();
    });

    function renderTooltipAt(timestamp: number) {
      const {series, tooltip} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      const params = (series ?? []).flatMap((item, seriesIndex) => {
        const point = (Array.isArray(item.data) ? item.data : []).find(
          (datum: any) => datum?.value?.[0] === timestamp
        );
        return point
          ? [
              {
                seriesIndex,
                seriesName: item.name,
                seriesType: item.type,
                data: point,
                value: point.value,
                marker: '',
              } as CallbackDataParams,
            ]
          : [];
      });
      const formatter = tooltip?.formatter as (
        params: CallbackDataParams[],
        asyncTicket: string
      ) => string;

      let html = '';
      act(() => {
        html = formatter(params, '');
      });
      const container = document.createElement('div');
      container.innerHTML = html;
      return container;
    }

    it('shows a header and value icon for a low-confidence bucket', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={lowConfidencePlottables}
          showConfidence
        />
      );

      const tooltip = renderTooltipAt(1729798200000);

      expect(tooltip.querySelector('.tooltip-header')).toHaveTextContent(
        'Low confidence'
      );
      expect(tooltip.querySelectorAll('.tooltip-series svg')).toHaveLength(1);
      expect(tooltip).not.toHaveTextContent('(Low confidence)');
    });

    it('leaves high-confidence buckets unmarked', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={lowConfidencePlottables}
          showConfidence
        />
      );

      const tooltip = renderTooltipAt(1729796400000);

      expect(tooltip.querySelector('.tooltip-header')).toBeNull();
      expect(tooltip.querySelector('svg')).toBeNull();
    });

    it('does not mark incomplete low-confidence buckets', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={[
            new Line(
              TimeSeriesFixture({
                values: [
                  {timestamp: 1729796400000, value: 10},
                  {timestamp: 1729798200000, value: 20},
                  {
                    timestamp: 1729800000000,
                    value: 30,
                    confidence: 'low',
                    incomplete: true,
                  },
                ],
              })
            ),
          ]}
          showConfidence
        />
      );

      const tooltip = renderTooltipAt(1729800000000);

      expect(tooltip.querySelector('.tooltip-header')).toBeNull();
      expect(tooltip.querySelector('svg')).toBeNull();
    });
  });
});
