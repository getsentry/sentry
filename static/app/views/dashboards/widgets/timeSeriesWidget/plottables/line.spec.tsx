import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
  LineSeriesOption,
} from 'echarts';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {defined} from 'sentry/utils/defined';

import {Line} from './line';

function lineSeries(
  line: Line,
  plottingOptions: Parameters<Line['toSeries']>[0]
): LineSeriesOption[] {
  return line
    .toSeries(plottingOptions)
    .filter((series): series is LineSeriesOption => series.type === 'line');
}

describe('Line', () => {
  const timeSeries = TimeSeriesFixture({
    values: [
      {timestamp: 1729796400000, value: 10},
      {timestamp: 1729798200000, value: 20, confidence: 'low'},
      {timestamp: 1729800000000, value: 30, incomplete: true},
    ],
  });

  const plottingOptions = {
    color: '#7553FF',
    unit: timeSeries.meta.valueUnit,
    yAxisPosition: 'left' as const,
  };

  it.each([
    {segmentBy: [], lineStyles: [[undefined, undefined]]},
    {
      segmentBy: ['completeness'],
      lineStyles: [
        [undefined, undefined],
        ['dotted', undefined],
      ],
    },
    {
      segmentBy: ['confidence'],
      lineStyles: [
        [undefined, undefined],
        [undefined, 0.3],
        [undefined, undefined],
      ],
    },
    {
      segmentBy: ['completeness', 'confidence'],
      lineStyles: [
        [undefined, undefined],
        [undefined, 0.3],
        ['dotted', undefined],
      ],
    },
  ] as const)('segments by $segmentBy', ({segmentBy, lineStyles}) => {
    const series = lineSeries(new Line(timeSeries), {...plottingOptions, segmentBy});

    expect(series.map(s => [s.lineStyle?.type, s.lineStyle?.opacity])).toEqual(
      lineStyles
    );
  });

  it.each([
    {segmentBy: [], flags: [{}, {confidence: 'low'}, {}]},
    {
      segmentBy: ['completeness'],
      flags: [{}, {confidence: 'low'}, {completeness: 'incomplete'}],
    },
    {segmentBy: ['confidence'], flags: [{}, {confidence: 'low'}, {}]},
  ] as const)('attaches flags for $segmentBy to data points', ({segmentBy, flags}) => {
    const series = new Line(timeSeries).toSeries({...plottingOptions, segmentBy});
    const dataPoints = series.flatMap(s => s.data as Array<Record<string, unknown>>);

    const flagsByTimestamp = new Map(
      dataPoints.map(({value, confidence, completeness}) => [
        (value as [number, number])[0],
        {
          ...(defined(confidence) && {confidence}),
          ...(defined(completeness) && {completeness}),
        },
      ])
    );

    expect(timeSeries.values.map(item => flagsByTimestamp.get(item.timestamp))).toEqual(
      flags
    );
  });

  describe('low confidence highlights', () => {
    const meta = {...TimeSeriesFixture().meta, interval: 100};
    const lowTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: 10},
        {timestamp: 100, value: 20, confidence: 'low'},
        {timestamp: 200, value: 30},
      ],
      meta,
    });

    const coordSys = {type: 'cartesian2d', x: 0, y: 0, width: 1000, height: 1000};
    function renderHighlight(
      highlights: CustomSeriesOption | undefined,
      dataIndex: number
    ) {
      const data = (highlights?.data ?? []) as number[][];
      return highlights?.renderItem?.(
        {dataIndex, coordSys} as unknown as CustomSeriesRenderItemParams,
        {
          value: (dimension: number) => data[dataIndex]?.[dimension],
          coord: (point: number[]) => point,
        } as unknown as CustomSeriesRenderItemAPI
      );
    }

    const highlightOptions = {
      color: '#7553ff',
      unit: lowTimeSeries.meta.valueUnit,
      yAxisPosition: 'right' as const,
      lowConfidenceHighlights: true,
    };

    function highlightsSeries(line: Line): CustomSeriesOption | undefined {
      return line
        .toSeries({...highlightOptions, unit: line.timeSeries.meta.valueUnit})
        .find((series): series is CustomSeriesOption => series.type === 'custom');
    }

    function highlightPolylines(
      highlights: CustomSeriesOption | undefined
    ): number[][][] {
      const data = (highlights?.data ?? []) as unknown[];
      return data.flatMap((_, dataIndex) => {
        const item = renderHighlight(highlights, dataIndex) as {
          shape: {points: number[][]};
        } | null;
        return item ? [item.shape.points] : [];
      });
    }

    it('draws each low confidence time range over the line, thicker and in a contrasting shade of its color', () => {
      const highlights = highlightsSeries(new Line(lowTimeSeries));

      expect(highlights).toEqual(
        expect.objectContaining({
          type: 'custom',
          name: lowTimeSeries.yAxis,
          yAxisIndex: 1,
          data: [[50, 150]],
          silent: true,
          tooltip: {show: false},
        })
      );

      expect(renderHighlight(highlights, 0)).toEqual(
        expect.objectContaining({
          type: 'polyline',
          z2: 11,
          shape: {
            points: [
              [0, 10],
              [100, 20],
              [200, 30],
            ],
          },
          // Only the low confidence bucket shows
          clipPath: {type: 'rect', shape: {x: 50, y: 0, width: 100, height: 1000}},
          style: expect.objectContaining({
            fill: 'none',
            stroke: '#140042',
            lineWidth: 2.5,
          }),
        })
      );
    });

    it('trims highlights to the bounds, so they do not lengthen the X axis', () => {
      const [, highlights] = new Line(
        TimeSeriesFixture({
          values: [{timestamp: 100, value: 10, confidence: 'low'}],
          meta,
        })
      ).toSeries({...highlightOptions, bounds: {start: 0, end: 100}});

      expect(highlights?.data).toEqual([[50, 100]]);
    });

    it('stops highlights at missing values, where ECharts leaves a gap', () => {
      const gappy = new Line(
        TimeSeriesFixture({
          values: [
            {timestamp: 0, value: 10, confidence: 'low'},
            {timestamp: 100, value: null},
            {timestamp: 200, value: 20, confidence: 'low'},
            {timestamp: 300, value: 40, confidence: 'low'},
          ],
          meta,
        })
      );

      // The lone first point draws no line, so it gets no highlight
      expect(highlightPolylines(highlightsSeries(gappy))).toEqual([
        [
          [200, 20],
          [300, 40],
        ],
      ]);
    });

    it('disables hover emphasis, which would lift the line over its highlights', () => {
      const series = lineSeries(new Line(lowTimeSeries), highlightOptions);

      expect(series.every(s => s.emphasis?.disabled)).toBe(true);
    });

    it('draws no highlights without the option', () => {
      const series = new Line(lowTimeSeries).toSeries({
        ...highlightOptions,
        lowConfidenceHighlights: false,
      });

      expect(series.every(s => s.type === 'line')).toBe(true);
      expect((series as LineSeriesOption[]).map(s => s.lineStyle)).toEqual([undefined]);
    });
  });
});
