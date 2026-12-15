import type {CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams} from 'echarts';
import {AnomalyDetectionBucketFixture} from 'sentry-fixture/anomalyDetectionBucket';
import {ThemeFixture} from 'sentry-fixture/theme';

import {AnomalyOverlay, type Bucket} from './anomalyOverlay';

const theme = ThemeFixture();
const HOUR_MS = 60 * 60_000;
const plotting = {name: 'count()', theme, yAxisIndex: 0};

function bucket(hour: number, isAnomaly = false): Bucket {
  return AnomalyDetectionBucketFixture({
    timestamp: hour * HOUR_MS,
    isAnomaly,
    yhatUpper: hour + 10,
  });
}

describe('AnomalyOverlay', () => {
  it('merges neighbouring anomalous buckets into one area', () => {
    const overlay = new AnomalyOverlay(
      [bucket(0), bucket(1, true), bucket(2, true), bucket(3), bucket(4, true)],
      HOUR_MS
    );

    expect(overlay.anomalyRanges).toEqual([
      {start: HOUR_MS, end: 3 * HOUR_MS},
      {start: 4 * HOUR_MS, end: 5 * HOUR_MS},
    ]);
  });

  it('draws the upper bound as silent lines, under hoverable anomaly areas', () => {
    const series = new AnomalyOverlay([bucket(0), bucket(1, true)], HOUR_MS).toSeries(
      plotting
    );

    expect(series.map(s => s.id)).toEqual([
      'count()-anomalies-above',
      'count()-anomalies-upper',
      'count()-anomalies-areas',
    ]);
    const [above, upper, areas] = series;
    expect(above?.silent).toBe(true);
    expect(upper?.silent).toBe(true);
    expect(areas?.silent).toBeUndefined();
    // Under line (3) and bar (2) series, so the data keeps its hovers and clicks
    expect(areas?.z).toBe(1);
    expect(areas?.cursor).toBe('default');

    expect(series[1]).toEqual(
      expect.objectContaining({
        data: [
          [0, 10],
          [HOUR_MS, 11],
        ],
        lineStyle: expect.objectContaining({type: 'dashed'}),
      })
    );
    expect(series[0]).toEqual(
      expect.objectContaining({areaStyle: expect.objectContaining({origin: 'end'})})
    );
    // Centered on the anomalous point, half a bucket either side
    expect(series[2]?.data).toEqual([[HOUR_MS / 2, 1.5 * HOUR_MS]]);
  });

  it("draws every series under its series' name and axis, without tooltip rows", () => {
    const series = new AnomalyOverlay([bucket(0), bucket(1, true)], HOUR_MS).toSeries({
      ...plotting,
      yAxisIndex: 1,
    });

    for (const item of series) {
      // Shared with the series, so the legend shows and hides them together
      expect(item.name).toBe('count()');
      expect(item.yAxisIndex).toBe(1);
      expect(item.tooltip).toEqual({show: false});
    }
  });

  it('clips anomaly areas to the bounds, dropping those outside', () => {
    const [, , areas] = new AnomalyOverlay(
      [bucket(0, true), bucket(1), bucket(2, true)],
      HOUR_MS
    ).toSeries({...plotting, bounds: {start: HOUR_MS, end: 2 * HOUR_MS}});

    expect(areas?.data).toEqual([[1.5 * HOUR_MS, 2 * HOUR_MS]]);
  });

  it('draws each anomaly area over the full plot height, darker when hovered', () => {
    const [, , areas] = new AnomalyOverlay([bucket(1, true)], HOUR_MS).toSeries(plotting);
    const values = [HOUR_MS, 2 * HOUR_MS];
    const renderItem = (areas as {renderItem: (...args: unknown[]) => unknown})
      .renderItem;

    const item = renderItem(
      {
        dataIndex: 0,
        coordSys: {type: 'cartesian2d', x: 0, y: 10, width: 500, height: 200},
      } as unknown as CustomSeriesRenderItemParams,
      {
        value: (dimension: number) => values[dimension],
        coord: ([time]: number[]) => [(time ?? 0) / HOUR_MS, 0],
      } as unknown as CustomSeriesRenderItemAPI
    ) as {emphasis: {style: {opacity: number}}; style: {opacity: number}};

    expect(item).toEqual(
      expect.objectContaining({type: 'rect', shape: {x: 1, y: 10, width: 1, height: 200}})
    );
    expect(item.emphasis.style.opacity).toBeGreaterThan(item.style.opacity);
  });

  it('draws the upper bound as Seer returns it, without smoothing', () => {
    const FIVE_MINUTES = 5 * 60_000;
    const buckets = Array.from({length: 13}, (_, index) =>
      AnomalyDetectionBucketFixture({
        timestamp: index * FIVE_MINUTES,
        yhatUpper: index % 2 === 0 ? 10 : 20,
      })
    );
    const [, upper] = new AnomalyOverlay(buckets, FIVE_MINUTES).toSeries(plotting);

    const middle = (upper!.data as Array<[number, number]>)[6]!;
    expect(middle[1]).toBe(10);
  });

  describe('lookups', () => {
    const overlay = new AnomalyOverlay(
      [bucket(0), bucket(1, true), bucket(2, true)],
      HOUR_MS
    );

    it('finds the threshold drawn at each bucket', () => {
      expect(overlay.getThresholdAt(0)).toBe(10);
      expect(overlay.getThresholdAt(HOUR_MS)).toBe(11);
    });

    it('has no threshold between buckets', () => {
      expect(overlay.getThresholdAt(HOUR_MS / 2)).toBeNull();
    });

    it('finds the anomaly a timestamp falls in', () => {
      expect(overlay.getAnomalyAt(HOUR_MS)).toEqual({
        range: {start: HOUR_MS, end: 3 * HOUR_MS},
        isOngoing: true,
      });
    });

    it('has no anomaly outside the anomalous ranges', () => {
      expect(overlay.getAnomalyAt(0)).toBeNull();
      expect(overlay.getAnomalyAt(3 * HOUR_MS)).toBeNull();
    });
  });
});
