import type {CustomSeriesOption, LineSeriesOption} from 'echarts';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {defined} from 'sentry/utils/defined';

import {Line} from './line';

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
    const series = new Line(timeSeries).toSeries({
      ...plottingOptions,
      segmentBy,
    }) as LineSeriesOption[];

    expect(series.map(s => [s.lineStyle?.type, s.lineStyle?.opacity])).toEqual(
      lineStyles
    );
  });

  it('blends low confidence stretches into the background', () => {
    const series = new Line(timeSeries).toSeries({
      ...plottingOptions,
      backgroundColor: '#FFFFFF',
      segmentBy: ['confidence'],
    }) as LineSeriesOption[];

    expect(series.map(s => s.lineStyle)).toEqual([
      undefined,
      {color: '#D6CBFF'},
      undefined,
    ]);
    expect(series[1]?.emphasis?.lineStyle?.color).toBe('#D6CBFF');
  });

  it('stripes under low confidence stretches in its own color', () => {
    const series = new Line(timeSeries).toSeries({
      ...plottingOptions,
      lowConfidenceStripes: true,
    });

    const lines = series.filter(s => s.type === 'line') as LineSeriesOption[];
    expect(lines.map(s => s.lineStyle?.opacity)).toEqual([undefined, undefined]);

    const stripes = series.find(s => s.type === 'custom') as CustomSeriesOption;
    expect(stripes).toEqual(expect.objectContaining({z: 3, encode: {x: [0, 1]}}));
    expect(stripes.data).toHaveLength(1);
  });

  it.each([
    {segmentBy: [], flags: [{}, {confidence: 'low'}, {}]},
    {
      segmentBy: ['completeness'],
      flags: [{}, {confidence: 'low'}, {completeness: 'incomplete'}],
    },
    {segmentBy: ['confidence'], flags: [{}, {confidence: 'low'}, {}]},
  ] as const)('attaches flags for $segmentBy to data points', ({segmentBy, flags}) => {
    const series = new Line(timeSeries).toSeries({
      ...plottingOptions,
      segmentBy,
    }) as LineSeriesOption[];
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
});
