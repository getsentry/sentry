import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
  LineSeriesOption,
} from 'echarts';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {Area} from './area';
import {YAxisOffsets} from './yAxisOffsets';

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
    const meta = {...TimeSeriesFixture().meta, interval: 100};
    const lowTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: 10},
        {timestamp: 100, value: 20, confidence: 'low'},
        {timestamp: 200, value: 30},
      ],
      meta,
    });

    // A plot from 0 to 1000 pixels on both axes, with data drawn at its value
    const coordSys = {type: 'cartesian2d', x: 0, y: 0, width: 1000, height: 1000};
    const identityCoord = (point: number[]) => point;

    function renderStripe(
      stripes: CustomSeriesOption | undefined,
      dataIndex: number,
      coord = identityCoord
    ) {
      const data = (stripes?.data ?? []) as number[][];
      return stripes?.renderItem?.(
        {dataIndex, coordSys} as unknown as CustomSeriesRenderItemParams,
        {
          value: (dimension: number) => data[dataIndex]?.[dimension],
          coord,
        } as unknown as CustomSeriesRenderItemAPI
      );
    }

    function stripesSeries(
      area: Area,
      yAxisOffsets?: YAxisOffsets
    ): CustomSeriesOption | undefined {
      return area
        .toSeries({
          color: '#7553ff',
          unit: area.timeSeries.meta.valueUnit,
          yAxisPosition: 'right',
          lowConfidenceStripes: true,
          yAxisOffsets,
        })
        .find((series): series is CustomSeriesOption => series.type === 'custom');
    }

    function stripePolygons(
      stripes: CustomSeriesOption | undefined,
      coord = identityCoord
    ): number[][][] {
      const data = (stripes?.data ?? []) as unknown[];
      return data.flatMap((_, dataIndex) => {
        const item = renderStripe(stripes, dataIndex, coord) as {
          shape: {points: number[][]};
        } | null;
        return item ? [item.shape.points] : [];
      });
    }

    function offsetsOf(...areas: Area[]): YAxisOffsets {
      return areas.reduce(
        (offsets, area) =>
          area.addToYAxisOffsets(offsets, area.timeSeries.meta.valueUnit),
        new YAxisOffsets()
      );
    }

    it("stripes low confidence time ranges over the area's own band of the stack", () => {
      const stripes = stripesSeries(
        new Area(lowTimeSeries),
        new YAxisOffsets().stack([
          {timestamp: 0, value: 5},
          {timestamp: 100, value: 5},
          {timestamp: 200, value: 5},
        ])
      );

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
      // ECharts assigns the ID, since two areas can share a name
      expect(stripes?.id).toBeUndefined();

      expect(renderStripe(stripes, 0)).toEqual(
        expect.objectContaining({
          type: 'polygon',
          z2: 0,
          shape: {
            points: [
              [0, 15],
              [100, 25],
              [200, 35],
              [200, 5],
              [100, 5],
              [0, 5],
            ],
          },
          // Only the low confidence bucket shows
          clipPath: {type: 'rect', shape: {x: 50, y: 0, width: 100, height: 1000}},
          style: expect.objectContaining({
            fill: 'transparent',
            decal: expect.objectContaining({color: '#140042', dashArrayY: [1, 5]}),
          }),
        })
      );
    });

    it('trims stripes to the bounds, so they do not lengthen the X axis', () => {
      const [, stripes] = new Area(
        TimeSeriesFixture({
          values: [{timestamp: 100, value: 10, confidence: 'low'}],
          meta,
        })
      ).toSeries({
        color: '#7553ff',
        unit: meta.valueUnit,
        yAxisPosition: 'left',
        lowConfidenceStripes: true,
        bounds: {start: 0, end: 100},
      });

      expect(stripes?.data).toEqual([[50, 100]]);
    });

    it('starts a negative low confidence area on the negative total', () => {
      const reliable = new Area(
        TimeSeriesFixture({
          values: [
            {timestamp: 0, value: 10},
            {timestamp: 100, value: 10},
          ],
          meta,
        })
      );
      const negative = new Area(
        TimeSeriesFixture({
          yAxis: 'negative()',
          values: [
            {timestamp: 0, value: -5, confidence: 'low'},
            {timestamp: 100, value: -5, confidence: 'low'},
          ],
          meta,
        })
      );

      expect(stripePolygons(stripesSeries(negative, offsetsOf(reliable)))).toEqual([
        [
          [0, -5],
          [100, -5],
          [100, 0],
          [0, 0],
        ],
      ]);
    });

    it('stops stripes at missing values, where ECharts leaves a gap', () => {
      const gappy = new Area(
        TimeSeriesFixture({
          values: [
            {timestamp: 0, value: 10, confidence: 'low'},
            {timestamp: 100, value: null},
            {timestamp: 200, value: 20, confidence: 'low'},
            {timestamp: 300, value: 20, confidence: 'low'},
          ],
          meta,
        })
      );

      // The lone first point draws no area, so it gets no stripes
      expect(stripePolygons(stripesSeries(gappy))).toEqual([
        [
          [200, 20],
          [300, 20],
          [300, 0],
          [200, 0],
        ],
      ]);
    });

    it('starts the stripes where ECharts starts the area when nothing is under it', () => {
      const under = new Area(
        TimeSeriesFixture({
          values: [
            {timestamp: 0, value: 180},
            {timestamp: 100, value: null},
            {timestamp: 200, value: 180},
          ],
          meta,
        })
      );
      const over = new Area(
        TimeSeriesFixture({
          yAxis: 'over()',
          values: [
            {timestamp: 0, value: 120, confidence: 'low'},
            {timestamp: 100, value: 125, confidence: 'low'},
            {timestamp: 200, value: 125, confidence: 'low'},
          ],
          meta,
        })
      );

      // A Y axis fitted to the data, from 100 at the bottom of the plot (pixel
      // 1000) to 400 at the top (pixel 0)
      const fittedCoord = ([x = 0, value = 0]: number[]) => [
        x,
        ((400 - value) / 300) * 1000,
      ];
      const [polygon] = stripePolygons(
        stripesSeries(over, offsetsOf(under)),
        fittedCoord
      );

      // At timestamp 100 the area under has no value, so the stripes start on the
      // bottom of the plot, where 100 is, instead of at 0
      expect(polygon?.slice(3)).toEqual([
        [200, ((400 - 180) / 300) * 1000],
        [100, 1000],
        [0, ((400 - 180) / 300) * 1000],
      ]);
    });

    it('stripes over an incomplete part of the area under', () => {
      const under = new Area(
        TimeSeriesFixture({
          values: [
            {timestamp: 0, value: 10},
            {timestamp: 100, value: 10},
            {timestamp: 200, value: 4, incomplete: true},
          ],
          meta,
        })
      );
      const over = new Area(
        TimeSeriesFixture({
          yAxis: 'over()',
          values: [
            {timestamp: 0, value: 5},
            {timestamp: 100, value: 5, confidence: 'low'},
            {timestamp: 200, value: 2, incomplete: true},
          ],
          meta,
        })
      );

      expect(stripePolygons(stripesSeries(over, offsetsOf(under)))).toEqual([
        [
          [0, 15],
          [100, 15],
          [200, 6],
          [200, 4],
          [100, 10],
          [0, 10],
        ],
      ]);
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
