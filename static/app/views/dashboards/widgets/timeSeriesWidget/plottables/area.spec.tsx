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

function overlaySeries(
  area: Area,
  plottingOptions: Parameters<Area['toSeries']>[0]
): CustomSeriesOption {
  return area
    .toSeries(plottingOptions)
    .find((series): series is CustomSeriesOption => series.type === 'custom')!;
}

function renderOverlayItem(overlay: CustomSeriesOption, dataIndex: number) {
  return overlay.renderItem!(
    {dataIndex} as unknown as CustomSeriesRenderItemParams,
    {coord: (point: number[]) => point} as unknown as CustomSeriesRenderItemAPI
  );
}

describe('Area', () => {
  const timeSeries = TimeSeriesFixture({
    values: [
      {timestamp: 1729796400000, value: 10},
      {timestamp: 1729798200000, value: 20, incomplete: true},
    ],
  });

  it.each(['left', 'right'] as const)(
    'stacks every area on the %s axis in one series each, whatever their display styles',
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

      expect(first).toHaveLength(1);
      expect(second).toHaveLength(1);
      expect(first[0]!.stack).toBeTruthy();
      expect(first[0]!.stack).toBe(second[0]!.stack);
    }
  );

  it('does not stack across Y axes', () => {
    const area = new Area(timeSeries);
    const plottingOptions = {color: '#7553FF', unit: timeSeries.meta.valueUnit};
    const [left] = lineSeries(area, {...plottingOptions, yAxisPosition: 'left'});
    const [right] = lineSeries(area, {...plottingOptions, yAxisPosition: 'right'});

    expect(left!.yAxisIndex).toBe(0);
    expect(right!.yAxisIndex).toBe(1);
    expect(left!.stack).not.toBe(right!.stack);
  });

  it("plots a gap at the stack's timestamps the area has no value for", () => {
    const [series] = lineSeries(new Area(timeSeries), {
      color: '#7553FF',
      unit: timeSeries.meta.valueUnit,
      yAxisPosition: 'left',
      stackTimestamps: [1729794600000, 1729796400000, 1729798200000],
    });

    expect(
      (series!.data as Array<{value: [number, number | string]}>).map(
        point => point.value
      )
    ).toEqual([
      [1729794600000, '-'],
      [1729796400000, 10],
      [1729798200000, 20],
    ]);
  });

  it('leaves drawing to the overlay', () => {
    const [series] = lineSeries(new Area(timeSeries), {
      color: '#7553FF',
      unit: timeSeries.meta.valueUnit,
      yAxisPosition: 'left',
    });

    expect(series!.lineStyle?.width).toBe(0);
    expect(series!.areaStyle).toBeUndefined();
  });

  it.each([
    {segmentBy: [], styles: [[1, 1, undefined]]},
    {
      segmentBy: ['completeness'],
      styles: [
        [1, 1, undefined],
        [0.8, 1, 'dotted'],
      ],
    },
    {
      segmentBy: ['confidence'],
      styles: [
        [1, 1, undefined],
        [0.3, 0.3, undefined],
        [1, 1, undefined],
      ],
    },
    {
      segmentBy: ['completeness', 'confidence'],
      styles: [
        [1, 1, undefined],
        [0.3, 0.3, undefined],
        [1, 1, undefined],
        [0.8, 1, 'dotted'],
      ],
    },
  ] as const)('draws stretches segmented by $segmentBy', ({segmentBy, styles}) => {
    const segmentedTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: 10},
        {timestamp: 100, value: 20},
        {timestamp: 200, value: 30, confidence: 'low'},
        {timestamp: 300, value: 40},
        {timestamp: 400, value: 50},
        {timestamp: 500, value: 60, incomplete: true},
      ],
    });
    const overlay = overlaySeries(new Area(segmentedTimeSeries), {
      segmentBy,
      color: '#7553FF',
      unit: segmentedTimeSeries.meta.valueUnit,
      yAxisPosition: 'left',
    });

    const drawnStyles = (overlay.data as unknown[]).map((_, index) => {
      const [fill, line] = (renderOverlayItem(overlay, index) as any).children;
      return [fill.style.opacity, line.style.opacity, line.style.lineDash];
    });

    expect(drawnStyles).toEqual(styles);
  });

  it("draws the area's band of the stack, broken where values are missing", () => {
    const gappyTimeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: 10},
        {timestamp: 100, value: 20},
        {timestamp: 200, value: null},
        {timestamp: 300, value: 30},
        {timestamp: 400, value: 40},
      ],
    });
    const overlay = overlaySeries(new Area(gappyTimeSeries), {
      color: '#7553FF',
      unit: gappyTimeSeries.meta.valueUnit,
      yAxisPosition: 'left',
      stackedOn: new Map([
        [0, 5],
        [100, 5],
        [300, 5],
      ]),
    });

    const {children} = renderOverlayItem(overlay, 0) as any;

    expect(children.map((child: any) => [child.type, child.shape.points])).toEqual([
      [
        'polygon',
        [
          [0, 15],
          [100, 25],
          [100, 5],
          [0, 5],
        ],
      ],
      [
        'polyline',
        [
          [0, 15],
          [100, 25],
        ],
      ],
      [
        'polygon',
        [
          [300, 35],
          [400, 40],
          [400, 0],
          [300, 5],
        ],
      ],
      [
        'polyline',
        [
          [300, 35],
          [400, 40],
        ],
      ],
    ]);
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

    it('stacks by timestamp, with missing values as zero', () => {
      const stack = new Area(lowTimeSeries).stackOn(
        new Map([
          [0, 1],
          [300, 4],
        ]),
        lowTimeSeries.meta.valueUnit
      );

      expect([...stack.entries()]).toEqual([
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
        stackedOn: new Map([
          [0, 5],
          [100, 5],
          [200, 5],
        ]),
      });
      const overlay = series.at(-1) as CustomSeriesOption;

      expect(overlay).toEqual(
        expect.objectContaining({
          type: 'custom',
          name: lowTimeSeries.yAxis,
          yAxisIndex: 1,
          data: [
            [0, 200],
            [50, 150],
          ],
          silent: true,
          tooltip: {show: false},
        })
      );
      expect(overlay.id).not.toBe(lowTimeSeries.yAxis);

      const item = renderOverlayItem(overlay, 1);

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

    it('draws no stripes without the option', () => {
      const overlay = overlaySeries(new Area(lowTimeSeries), {
        color: '#7553ff',
        unit: lowTimeSeries.meta.valueUnit,
        yAxisPosition: 'left',
      });

      expect(overlay.data).toEqual([[0, 200]]);
    });
  });
});
