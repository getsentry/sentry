import type {CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams} from 'echarts';
import {ThemeFixture} from 'sentry-fixture/theme';

import {Anomalies, smoothBound} from './anomalies';

const theme = ThemeFixture();
const HOUR_MS = 60 * 60_000;
const config = {name: 'anomalies', dataType: 'number' as const, interval: HOUR_MS};

function bucket(hour: number, isAnomaly = false) {
  return {timestamp: hour * HOUR_MS, isAnomaly, yhatUpper: hour + 10};
}

describe('Anomalies', () => {
  it('merges neighbouring anomalous buckets into one area', () => {
    const anomalies = new Anomalies(
      [bucket(0), bucket(1, true), bucket(2, true), bucket(3), bucket(4, true)],
      config
    );

    expect(anomalies.anomalyRanges).toEqual([
      {start: HOUR_MS, end: 3 * HOUR_MS},
      {start: 4 * HOUR_MS, end: 5 * HOUR_MS},
    ]);
  });

  it('draws the upper bound and anomaly areas without tooltips', () => {
    const series = new Anomalies([bucket(0), bucket(1, true)], config).toSeries({theme});

    expect(series.map(s => s.id)).toEqual([
      'anomalies-above',
      'anomalies-upper',
      'anomalies-areas',
    ]);
    for (const s of series) {
      expect(s.tooltip).toEqual({show: false});
      expect(s.silent).toBe(true);
    }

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

  it('clips anomaly areas to the bounds, keeping those outside so indexes match', () => {
    const [, , areas] = new Anomalies(
      [bucket(0, true), bucket(1), bucket(2, true)],
      config
    ).toSeries({theme, bounds: {start: HOUR_MS, end: 2 * HOUR_MS}});

    expect(areas?.data).toEqual([
      // Entirely outside, so empty and not drawn
      [HOUR_MS, HOUR_MS / 2],
      [1.5 * HOUR_MS, 2 * HOUR_MS],
    ]);
  });

  it('draws each anomaly area over the full plot height, darker when highlighted', () => {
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
      expect.objectContaining({
        type: 'rect',
        shape: {x: -0.5, y: 10, width: 4, height: 200},
      })
    );
    expect(item.emphasis.style.opacity).toBeGreaterThan(item.style.opacity);
  });

  it('smooths the upper bound over an hour of 5 minute buckets', () => {
    const FIVE_MINUTES = 5 * 60_000;
    const buckets = Array.from({length: 13}, (_, index) => ({
      timestamp: index * FIVE_MINUTES,
      isAnomaly: false,
      yhatUpper: index % 2 === 0 ? 10 : 20,
    }));
    const [, upper] = new Anomalies(buckets, {
      ...config,
      interval: FIVE_MINUTES,
    }).toSeries({theme});

    const middle = (upper!.data as Array<[number, number]>)[6]!;
    expect(middle[1]).toBeCloseTo((7 * 10 + 6 * 20) / 13);
  });

  describe('getAt', () => {
    const anomalies = new Anomalies(
      [bucket(0), bucket(1, true), bucket(2, true)],
      config
    );

    it('finds the anomaly a bucket is part of, and the threshold drawn there', () => {
      expect(anomalies.getAt(HOUR_MS)).toEqual({
        threshold: 11,
        anomaly: {range: {start: HOUR_MS, end: 3 * HOUR_MS}, index: 0, isOngoing: true},
      });
    });

    it('has a threshold but no anomaly for a normal bucket', () => {
      expect(anomalies.getAt(0)).toEqual({threshold: 10, anomaly: null});
    });

    it('knows nothing about timestamps without a bucket', () => {
      expect(anomalies.getAt(HOUR_MS / 2)).toBeNull();
      expect(anomalies.getAt(3 * HOUR_MS)).toBeNull();
    });
  });
});

describe('smoothBound', () => {
  it('averages each value with its neighbours, narrowing at the edges', () => {
    expect(smoothBound([1, 3, 5, 7], 1)).toEqual([2, 3, 5, 6]);
  });

  it('skips missing values and keeps them missing', () => {
    expect(smoothBound([1, null, 5], 1)).toEqual([1, null, 5]);
  });

  it('leaves values alone without a window', () => {
    expect(smoothBound([1, 9, 1], 0)).toEqual([1, 9, 1]);
  });
});
