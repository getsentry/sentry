import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
  LineSeriesOption,
} from 'echarts';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {Area} from './area';

function lineSeries(
  area: Area,
  plottingOptions: Parameters<Area['toSeries']>[0]
): LineSeriesOption[] {
  return area
    .toSeries(plottingOptions)
    .filter((series): series is LineSeriesOption => series.type === 'line');
}

describe('Area', () => {
  const timeSeries = TimeSeriesFixture({
    values: [
      {timestamp: 1729796400000, value: 10},
      {timestamp: 1729798200000, value: 20, incomplete: true},
    ],
  });

  it.each(['left', 'right'] as const)(
    'stacks matching segments on the %s axis while keeping complete and incomplete data separate',
    yAxisPosition => {
      const plottingOptions = {
        color: '#7553FF',
        unit: timeSeries.meta.valueUnit,
        yAxisPosition,
      };
      const first = lineSeries(new Area(timeSeries), plottingOptions);
      const second = lineSeries(
        new Area(TimeSeriesFixture({...timeSeries, yAxis: 'other()'})),
        plottingOptions
      );

      expect(first).toHaveLength(2);
      expect(second).toHaveLength(2);
      expect(first[0]!.stack).toBeTruthy();
      expect(first[1]!.stack).toBeTruthy();
      expect(first[0]!.stack).toBe(second[0]!.stack);
      expect(first[1]!.stack).toBe(second[1]!.stack);
      expect(first[0]!.stack).not.toBe(first[1]!.stack);
    }
  );

  it('does not stack complete or incomplete data across Y axes', () => {
    const area = new Area(timeSeries);
    const plottingOptions = {color: '#7553FF', unit: timeSeries.meta.valueUnit};
    const left = lineSeries(area, {...plottingOptions, yAxisPosition: 'left'});
    const right = lineSeries(area, {...plottingOptions, yAxisPosition: 'right'});

    expect(left).toHaveLength(2);
    expect(right).toHaveLength(2);
    expect(left.map(series => series.yAxisIndex)).toEqual([0, 0]);
    expect(right.map(series => series.yAxisIndex)).toEqual([1, 1]);
    expect(left[0]!.stack).not.toBe(right[0]!.stack);
    expect(left[1]!.stack).not.toBe(right[1]!.stack);
  });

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
    const segmentedTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 1729796400000, value: 10},
        {timestamp: 1729798200000, value: 20, confidence: 'low'},
        {timestamp: 1729800000000, value: 30, incomplete: true},
      ],
    });
    const series = lineSeries(new Area(segmentedTimeSeries), {
      segmentBy,
      color: '#7553FF',
      unit: segmentedTimeSeries.meta.valueUnit,
      yAxisPosition: 'left',
    });

    expect(series.map(s => [s.lineStyle?.type, s.lineStyle?.opacity])).toEqual(
      lineStyles
    );
  });

  describe('low confidence stripes', () => {
    const lowTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: 10},
        {timestamp: 100, value: 20, confidence: 'low'},
        {timestamp: 200, value: 30},
      ],
      meta: {...TimeSeriesFixture().meta, interval: 100},
    });

    it('adds to Y axis offsets by timestamp, with missing values as zero', () => {
      const offsets = new Area(lowTimeSeries).addToYAxisOffsets(
        new Map([
          [0, 1],
          [300, 4],
        ]),
        lowTimeSeries.meta.valueUnit
      );

      expect([...offsets.entries()]).toEqual([
        [0, 11],
        [300, 4],
        [100, 20],
        [200, 30],
      ]);
    });

    it("stripes low confidence stretches over the area's own band of the stack", () => {
      const series = new Area(lowTimeSeries).toSeries({
        color: '#7553ff',
        unit: lowTimeSeries.meta.valueUnit,
        yAxisPosition: 'right',
        lowConfidenceStripes: true,
        yAxisOffsets: new Map([
          [0, 5],
          [100, 5],
          [200, 5],
        ]),
      });
      const stripes = series.at(-1) as CustomSeriesOption;

      expect(stripes).toEqual(
        expect.objectContaining({
          type: 'custom',
          name: lowTimeSeries.yAxis,
          yAxisIndex: 1,
          data: [[50, 150]],
          silent: true,
          tooltip: {show: false},
        })
      );
      expect(stripes.id).not.toBe(lowTimeSeries.yAxis);

      const item = stripes.renderItem!(
        {dataIndex: 0} as unknown as CustomSeriesRenderItemParams,
        {coord: (point: number[]) => point} as unknown as CustomSeriesRenderItemAPI
      );

      expect(item).toEqual(
        expect.objectContaining({
          type: 'polygon',
          shape: {
            points: [
              [50, 20],
              [100, 25],
              [150, 30],
              [150, 5],
              [100, 5],
              [50, 5],
            ],
          },
          style: expect.objectContaining({
            fill: 'transparent',
            decal: expect.objectContaining({color: '#320086', dashArrayY: [1, 5]}),
          }),
        })
      );
    });

    it('disables hover emphasis, which would lift the fill over the stripes', () => {
      const series = lineSeries(new Area(lowTimeSeries), {
        color: '#7553ff',
        unit: lowTimeSeries.meta.valueUnit,
        yAxisPosition: 'left',
        lowConfidenceStripes: true,
      });

      expect(series.length).toBeGreaterThan(0);
      expect(series.every(s => s.emphasis?.disabled)).toBe(true);
    });

    it('draws no stripes without the option', () => {
      const series = new Area(lowTimeSeries).toSeries({
        color: '#7553ff',
        unit: lowTimeSeries.meta.valueUnit,
        yAxisPosition: 'left',
      });

      expect(series.every(s => s.type === 'line')).toBe(true);
    });
  });
});
