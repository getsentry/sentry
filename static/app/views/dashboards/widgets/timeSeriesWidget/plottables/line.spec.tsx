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

  describe('low confidence stretches', () => {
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
    const identityApi = {
      coord: (point: number[]) => point,
    } as unknown as CustomSeriesRenderItemAPI;

    const stretchOptions = {
      color: '#7553ff',
      unit: lowTimeSeries.meta.valueUnit,
      yAxisPosition: 'right' as const,
      lowConfidenceStretches: true,
    };

    function stretchesSeries(line: Line): CustomSeriesOption | undefined {
      return line
        .toSeries({...stretchOptions, unit: line.timeSeries.meta.valueUnit})
        .find((series): series is CustomSeriesOption => series.type === 'custom');
    }

    function stretchPolylines(stretches: CustomSeriesOption | undefined): number[][][] {
      const data = (stretches?.data ?? []) as unknown[];
      return data.map((_, dataIndex) => {
        const item = stretches?.renderItem?.(
          {dataIndex, coordSys} as unknown as CustomSeriesRenderItemParams,
          identityApi
        ) as {shape: {points: number[][]}};
        return item.shape.points;
      });
    }

    it('draws each stretch over the line, thicker and in a contrasting shade of its color', () => {
      const stretches = stretchesSeries(new Line(lowTimeSeries));

      expect(stretches).toEqual(
        expect.objectContaining({
          type: 'custom',
          name: lowTimeSeries.yAxis,
          yAxisIndex: 1,
          data: [[50, 150]],
          silent: true,
          tooltip: {show: false},
        })
      );

      const item = stretches?.renderItem?.(
        {dataIndex: 0, coordSys} as unknown as CustomSeriesRenderItemParams,
        identityApi
      );

      expect(item).toEqual(
        expect.objectContaining({
          type: 'polyline',
          z2: 11,
          shape: {
            points: [
              [50, 15],
              [100, 20],
              [150, 25],
            ],
          },
          style: expect.objectContaining({
            fill: 'none',
            stroke: '#140042',
            lineWidth: 2.5,
          }),
        })
      );
    });

    it('stops stretches at missing values, where ECharts leaves a gap', () => {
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

      // The lone first point draws no line, so it gets no stretch
      expect(stretchPolylines(stretchesSeries(gappy))).toEqual([
        [
          [200, 20],
          [300, 40],
        ],
      ]);
    });

    it('disables hover emphasis, which would lift the line over its stretches', () => {
      const series = lineSeries(new Line(lowTimeSeries), stretchOptions);

      expect(series.every(s => s.emphasis?.disabled)).toBe(true);
    });

    it('draws no stretches without the option', () => {
      const series = new Line(lowTimeSeries).toSeries({
        ...stretchOptions,
        lowConfidenceStretches: false,
      });

      expect(series.every(s => s.type === 'line')).toBe(true);
      expect((series as LineSeriesOption[]).map(s => s.lineStyle)).toEqual([undefined]);
    });
  });
});
