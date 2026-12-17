import type {ECharts, LineSeriesOption} from 'echarts';
import type {CallbackDataParams} from 'echarts/types/dist/shared';
import {AnomalyDetectionBucketFixture} from 'sentry-fixture/anomalyDetectionBucket';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {
  AnnotationCount,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {
  BAND_HEIGHT,
  BAND_STACK_PADDING_BOTTOM,
  BAND_Z,
} from 'sentry/components/charts/bands/bandShapes';
import {ANNOTATION_BAND_SERIES_ID} from 'sentry/components/charts/bands/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {ANNOTATION_MARKERS_SERIES_ID} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {DROPPED_DATA_SERIES_ID} from 'sentry/components/droppedData/band/useDroppedDataBand';
import type {EChartClickHandler} from 'sentry/types/echarts';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {sampleDurationTimeSeries} from './fixtures/sampleDurationTimeSeries';
import {sampleThroughputTimeSeries} from './fixtures/sampleThroughputTimeSeries';
import {Anomalies} from './plottables/anomalies';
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

const annotationCounts: AnnotationCount[] = [
  {category: 'release', count: 1, start: sampleThroughputTimeSeries.values[2]!.timestamp},
];

/**
 * Renders the tooltip ECharts would show when hovering `timestamp`
 */
function renderTooltipAt(timestamp: number) {
  const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
  const params = (series ?? []).flatMap((item, seriesIndex) => {
    // Points are `[timestamp, value]` tuples, or objects that hold one
    const valueOf = (datum: any) => (Array.isArray(datum) ? datum : datum?.value);
    const point = (Array.isArray(item.data) ? item.data : []).find(
      (datum: any) => valueOf(datum)?.[0] === timestamp
    );
    return point
      ? [
          {
            seriesIndex,
            seriesName: item.name,
            seriesType: item.type,
            data: point,
            value: valueOf(point),
            marker: '',
          } as CallbackDataParams,
        ]
      : [];
  });
  return renderTooltip(params);
}

/**
 * Renders the tooltip ECharts would show for `params`
 */
function renderTooltip(params: CallbackDataParams[]) {
  const {tooltip} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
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

  it('draws annotation counts as a band aligned to the chart buckets', () => {
    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotationCounts={annotationCounts}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const annotationBand = series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID);

    expect(annotationBand?.data).toEqual(
      sampleThroughputTimeSeries.values.map(({timestamp}, index) =>
        expect.objectContaining({
          start: timestamp,
          items: index === 2 ? annotationCounts : [],
        })
      )
    );
    expect(series?.find(({name}) => name === 'Releases')).toBeUndefined();
  });

  it('keeps the annotations band space while counts load, then fills it in', () => {
    const {rerender} = render(<TimeSeriesWidgetVisualization plottables={plottables} />);
    const withoutBand = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    expect(
      withoutBand.series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID)
    ).toBeUndefined();

    rerender(
      <TimeSeriesWidgetVisualization plottables={plottables} isAnnotationsLoading />
    );
    const loading = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const loadingBand = loading.series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID);
    expect(loadingBand).toEqual(expect.objectContaining({silent: true}));
    expect(loadingBand).not.toHaveProperty('tooltip');
    const {bottom} = withoutBand.grid as {bottom: number};
    expect(loading.grid).toEqual(
      expect.objectContaining({bottom: bottom + BAND_HEIGHT + BAND_STACK_PADDING_BOTTOM})
    );

    rerender(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotationCounts={annotationCounts}
      />
    );
    const loaded = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const loadedBand = loaded.series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID);
    expect(loadedBand?.data).toHaveLength(sampleThroughputTimeSeries.values.length);
    expect(loaded.grid).toEqual(loading.grid);
  });

  it('draws the bands above the plotted series so their highlight covers them', () => {
    const {timestamp: start} = sampleThroughputTimeSeries.values[2]!;

    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        annotationCounts={annotationCounts}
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
        annotationCounts={annotationCounts}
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

  it('calls onAnnotationClick with the bucket and contents of a clicked pinned marker', () => {
    const {timestamp: start} = sampleThroughputTimeSeries.values[2]!;
    const pinned: AnnotationItem = {
      id: 'timeseriesAnnotation:1',
      kind: 'timeseriesAnnotation',
      category: 'infrastructure_change',
      start,
      title: 'Span ingestion outage',
      pinned: true,
    };
    const onAnnotationClick = jest.fn();

    render(
      <TimeSeriesWidgetVisualization
        plottables={plottables}
        pinnedAnnotations={[pinned]}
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
      }),
      {element: 'marker', categories: ['infrastructure_change'], count: 1}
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

    it('keeps several lines solid', () => {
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

      expect(plottedLines().map(item => item.lineStyle)).toEqual([undefined, undefined]);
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

  describe('anomalies', () => {
    const line = new Line(
      TimeSeriesFixture({
        values: [
          {timestamp: 1729796400000, value: 10},
          {timestamp: 1729800000000, value: 30},
          {timestamp: 1729803600000, value: 5},
        ],
      })
    );
    const anomalies = new Anomalies(
      [
        AnomalyDetectionBucketFixture({timestamp: 1729796400000, yhatUpper: 20}),
        AnomalyDetectionBucketFixture({
          timestamp: 1729800000000,
          yhatUpper: 20,
          isAnomaly: true,
        }),
        AnomalyDetectionBucketFixture({timestamp: 1729803600000, yhatUpper: 20}),
      ],
      {
        name: 'anomalies',
        seriesName: line.name,
        dataType: 'number',
        interval: 60 * 60_000,
      }
    );

    it('shows how far the series is above the threshold, and the anomaly', () => {
      render(<TimeSeriesWidgetVisualization plottables={[line]} anomalies={anomalies} />);

      const tooltip = renderTooltipAt(1729800000000);
      const rows = tooltip.querySelectorAll('.tooltip-series > div');

      // The series row, the threshold row, then the anomaly's details
      expect(rows).toHaveLength(3);
      expect(rows[0]).toHaveTextContent(line.label);
      expect(rows[0]).toHaveTextContent('+10');
      expect(rows[1]).toHaveTextContent('anomalies-upper 20');
      expect(rows[2]).toHaveTextContent('Started');
    });

    it('shows the anomaly after other series details', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={[line]}
          anomalies={anomalies}
          renderTooltipSeriesDetails={() => '<div>Event ingestion is incomplete.</div>'}
        />
      );

      const rows = renderTooltipAt(1729800000000).querySelectorAll(
        '.tooltip-series > div'
      );

      expect(rows).toHaveLength(4);
      expect(rows[1]).toHaveTextContent('anomalies-upper');
      expect(rows[2]).toHaveTextContent('Event ingestion is incomplete.');
      expect(rows[3]).toHaveTextContent('Started');
    });

    it('matches rows to plottables by series name, since ECharts can reorder series', () => {
      render(<TimeSeriesWidgetVisualization plottables={[line]} anomalies={anomalies} />);

      // ECharts keeps series with an `id` at their old index when the series
      // change, so these indices don't match the order the chart passed in
      const rows = renderTooltip([
        {
          seriesIndex: 3,
          seriesName: line.name,
          value: [1729800000000, 30],
          data: {value: [1729800000000, 30]},
        },
        {
          seriesIndex: 0,
          seriesName: 'anomalies-areas',
          value: [1729798200000, 1729801800000],
          data: [1729798200000, 1729801800000],
        },
      ] as CallbackDataParams[]).querySelectorAll('.tooltip-series > div');

      expect(rows).toHaveLength(2);
      expect(rows[0]).toHaveTextContent(line.label);
      expect(rows[0]).toHaveTextContent('+10');
      expect(rows[1]).toHaveTextContent('Started');
    });

    it('shows nothing when only anomaly series are under the pointer', () => {
      render(<TimeSeriesWidgetVisualization plottables={[line]} anomalies={anomalies} />);

      // Near an anomaly's edge, ECharts snaps to the anomaly area's own start
      const tooltip = renderTooltip([
        {
          seriesIndex: 0,
          seriesName: 'anomalies-areas',
          value: [1729798200000, 1729801800000],
          data: [1729798200000, 1729801800000],
        },
      ] as CallbackDataParams[]);

      expect(tooltip).toBeEmptyDOMElement();
    });

    it('keeps the threshold row last, even when rows are sorted by value', () => {
      render(
        <TimeSeriesWidgetVisualization
          plottables={[line]}
          anomalies={anomalies}
          tooltipLimit={5}
        />
      );

      // Outside the anomaly, the threshold (20) is above the series (10)
      const rows = renderTooltipAt(1729796400000).querySelectorAll(
        '.tooltip-series > div'
      );

      expect(rows).toHaveLength(2);
      expect(rows[0]).toHaveTextContent(line.label);
      expect(rows[0]).not.toHaveTextContent('+');
      expect(rows[1]).toHaveTextContent('anomalies-upper 20');
    });
  });
});
