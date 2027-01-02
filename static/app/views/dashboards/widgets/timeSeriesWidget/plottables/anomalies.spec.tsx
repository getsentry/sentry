import type {CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams} from 'echarts';
import {AnomalyDetectionBucketFixture} from 'sentry-fixture/anomalyDetectionBucket';
import {ThemeFixture} from 'sentry-fixture/theme';

import {Anomalies, type Bucket} from './anomalies';

const theme = ThemeFixture();
const HOUR_MS = 60 * 60_000;
const config = {name: 'anomalies', dataType: 'number' as const, interval: HOUR_MS};

function bucket(hour: number, isAnomaly = false): Bucket {
  return AnomalyDetectionBucketFixture({
    timestamp: hour * HOUR_MS,
    isAnomaly,
    yhatUpper: hour + 10,
  });
}

describe('Anomalies', () => {
  it('merges neighbouring anomalous buckets into one area', () => {
    const anomalies = new Anomalies(
      [bucket(0), bucket(1, true), bucket(2, true), bucket(3), bucket(4, true)],
      config
    );

    expect(anomalies.anomalyTimeline.timeRanges).toEqual([
      {start: HOUR_MS, end: 3 * HOUR_MS, data: [bucket(1, true), bucket(2, true)]},
      {start: 4 * HOUR_MS, end: 5 * HOUR_MS, data: [bucket(4, true)]},
    ]);
  });

  it('draws the upper bound as silent lines, under hoverable anomaly areas', () => {
    const series = new Anomalies([bucket(0), bucket(1, true)], config).toSeries({theme});

    expect(series.map(s => s.id)).toEqual([
      'anomalies-above',
      'anomalies-upper',
      'anomalies-areas',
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

  it('trims anomaly areas to the bounds, dropping those outside', () => {
    const [, , areas] = new Anomalies(
      [bucket(0, true), bucket(1), bucket(2, true)],
      config
    ).toSeries({theme, bounds: {start: HOUR_MS, end: 2 * HOUR_MS}});

    expect(areas?.data).toEqual([[1.5 * HOUR_MS, 2 * HOUR_MS]]);
  });

  it('keeps the width of an anomaly when the chart has a single bucket', () => {
    const [, , areas] = new Anomalies([bucket(1, true)], config).toSeries({
      theme,
      bounds: {start: HOUR_MS, end: HOUR_MS},
    });

    expect(areas?.data).toEqual([[HOUR_MS / 2, 1.5 * HOUR_MS]]);
  });

  it('draws each anomaly area over the full plot height, darker when hovered', () => {
    const [, , areas] = new Anomalies([bucket(1, true)], config).toSeries({theme});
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
    const [, upper] = new Anomalies(buckets, {
      ...config,
      interval: FIVE_MINUTES,
    }).toSeries({theme});

    const middle = (upper!.data as Array<[number, number]>)[6]!;
    expect(middle[1]).toBe(10);
  });

  describe('lookups', () => {
    const anomalies = new Anomalies(
      [bucket(0), bucket(1, true), bucket(2, true)],
      config
    );

    it('finds the threshold drawn at each bucket', () => {
      expect(anomalies.getThresholdAt(0)).toBe(10);
      expect(anomalies.getThresholdAt(HOUR_MS)).toBe(11);
    });

    it('has no threshold between buckets', () => {
      expect(anomalies.getThresholdAt(HOUR_MS / 2)).toBeNull();
    });

    it('finds the anomaly a timestamp falls in', () => {
      expect(anomalies.getAnomalyAt(HOUR_MS)).toEqual({
        range: expect.objectContaining({start: HOUR_MS, end: 3 * HOUR_MS}),
        isOngoing: true,
      });
    });

    it('has no anomaly outside the anomalous ranges', () => {
      expect(anomalies.getAnomalyAt(0)).toBeNull();
      expect(anomalies.getAnomalyAt(3 * HOUR_MS)).toBeNull();
    });
  });
});
