import type {
  CustomSeriesOption,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
} from 'echarts';

import {DataTimeline, type TimeRange} from 'sentry/utils/timeSeries/dataTimeline';

import {HatchAreas} from './hatchAreas';

describe('HatchAreas', () => {
  const config = {
    name: 'areas',
    color: '#dad9de',
    fillColor: '#f6f5fa',
    dataType: 'number' as const,
  };

  function timelineOf(...timeRanges: TimeRange[]) {
    return new DataTimeline(timeRanges);
  }

  it('merges the low confidence timelines of its plottables', () => {
    const areas = HatchAreas.fromPlottables(
      [
        {lowConfidenceTimeline: timelineOf({start: 40, end: 60})},
        {lowConfidenceTimeline: timelineOf({start: 0, end: 10}, {start: 50, end: 70})},
      ],
      config
    );

    expect(areas.toSeries()[0]?.data).toEqual([
      [0, 10],
      [40, 70],
    ]);
  });

  it('trims areas to the bounds it is plotted with', () => {
    const [series] = new HatchAreas(
      timelineOf({start: -50, end: 50}, {start: 80, end: 90}, {start: 100, end: 150}),
      config
    ).toSeries({bounds: {start: 0, end: 100}});

    expect(series?.data).toEqual([
      [0, 50],
      [80, 90],
    ]);
  });

  it('is empty without ranges', () => {
    expect(new HatchAreas(timelineOf(), config).isEmpty).toBe(true);
  });

  function renderItem(series: CustomSeriesOption | undefined, values = [1_000, 3_000]) {
    return series!.renderItem!(
      {
        dataIndex: 0,
        coordSys: {type: 'cartesian2d', x: 0, y: 10, width: 500, height: 200},
      } as unknown as CustomSeriesRenderItemParams,
      {
        value: (dimension: number) => values[dimension],
        coord: ([time]: number[]) => [(time ?? 0) / 10, 0],
      } as unknown as CustomSeriesRenderItemAPI
    );
  }

  it('draws hatched columns under the data and the grid lines', () => {
    const [series] = new HatchAreas(
      timelineOf({start: 1_000, end: 3_000}),
      config
    ).toSeries();

    expect(series).toEqual(
      expect.objectContaining({
        id: 'areas',
        data: [[1_000, 3_000]],
        encode: {x: [0, 1]},
        silent: true,
        tooltip: {show: false},
        z: -1,
        clip: false,
      })
    );

    expect(renderItem(series)).toEqual(
      expect.objectContaining({
        type: 'rect',
        shape: {x: 100, y: 2, width: 200, height: 208},
        style: {
          fill: '#f6f5fa',
          decal: expect.objectContaining({color: '#dad9de', dashArrayY: [1, 5]}),
        },
      })
    );
  });

  it('rises above the plot but stays within its sides', () => {
    const [series] = new HatchAreas(
      timelineOf({start: -1_000, end: 7_000}),
      config
    ).toSeries();

    expect(renderItem(series, [-1_000, 7_000])).toEqual(
      expect.objectContaining({shape: {x: 0, y: 2, width: 500, height: 208}})
    );
  });

  it('skips columns outside the plot', () => {
    const [series] = new HatchAreas(
      timelineOf({start: 6_000, end: 7_000}),
      config
    ).toSeries();

    expect(renderItem(series, [6_000, 7_000])).toBeNull();
  });
});
