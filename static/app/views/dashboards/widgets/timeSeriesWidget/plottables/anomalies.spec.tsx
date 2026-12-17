import type {CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams} from 'echarts';
import {AnomalyDetectionBucketFixture} from 'sentry-fixture/anomalyDetectionBucket';
import {ThemeFixture} from 'sentry-fixture/theme';

import {render} from 'sentry-test/reactTestingLibrary';

import {Anomalies, type Bucket} from './anomalies';
import type {PlottableTooltipContext} from './plottable';

const theme = ThemeFixture();
const HOUR_MS = 60 * 60_000;
const config = {
  name: 'anomalies',
  seriesName: 'count()',
  dataType: 'number' as const,
  interval: HOUR_MS,
};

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

    expect(anomalies.anomalyRanges).toEqual([
      {start: HOUR_MS, end: 3 * HOUR_MS},
      {start: 4 * HOUR_MS, end: 5 * HOUR_MS},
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

  it('clips anomaly areas to the bounds, dropping those outside', () => {
    const [, , areas] = new Anomalies(
      [bucket(0, true), bucket(1), bucket(2, true)],
      config
    ).toSeries({theme, bounds: {start: HOUR_MS, end: 2 * HOUR_MS}});

    expect(areas?.data).toEqual([[1.5 * HOUR_MS, 2 * HOUR_MS]]);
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
        range: {start: HOUR_MS, end: 3 * HOUR_MS},
        isOngoing: true,
      });
    });

    it('has no anomaly outside the anomalous ranges', () => {
      expect(anomalies.getAnomalyAt(0)).toBeNull();
      expect(anomalies.getAnomalyAt(3 * HOUR_MS)).toBeNull();
    });
  });

  describe('tooltip', () => {
    // The anomaly runs from the second bucket to the third
    const anomalies = new Anomalies(
      [bucket(0), bucket(1, true), bucket(2, true), bucket(3)],
      config
    );

    function getContext(
      timestamp: number,
      formatValue: (value: number) => string = value => `${value}M`
    ): PlottableTooltipContext {
      return {
        baggage: {},
        formatValue: value => formatValue(Number(value)),
        showConfidence: false,
        timestamp,
        utc: true,
      };
    }

    /**
     * The tooltip text, as the user reads it. Intl may separate the time from
     * AM/PM with a narrow no-break space
     */
    function renderContent(content: React.ReactNode): string {
      const {container} = render(<div>{content}</div>);
      return (container.textContent ?? '').replace(/\s/g, ' ');
    }

    it('shares the threshold with the series the anomalies were detected on', () => {
      expect(anomalies.getBaggage(HOUR_MS)).toEqual({thresholds: {'count()': 11}});
    });

    it('shares nothing where there is no threshold', () => {
      expect(anomalies.getBaggage(HOUR_MS / 2)).toEqual({});
    });

    it('shows the threshold and when the anomaly started and ended', () => {
      expect(renderContent(anomalies.extraTooltipContent(getContext(HOUR_MS)))).toBe(
        'threshold11MStartedJan 1, 1970 1:00 AMEndedJan 1, 1970 3:00 AM'
      );
    });

    it('marks an anomaly that runs to the last bucket as ongoing', () => {
      const ongoing = new Anomalies([bucket(0), bucket(1, true)], config);

      expect(renderContent(ongoing.extraTooltipContent(getContext(HOUR_MS)))).toContain(
        'EndedOngoing'
      );
    });

    it('shows nothing outside anomalies', () => {
      expect(anomalies.extraTooltipContent(getContext(0))).toBeNull();
    });

    it('rounds large thresholds', () => {
      const large = new Anomalies(
        [
          AnomalyDetectionBucketFixture({
            timestamp: HOUR_MS,
            isAnomaly: true,
            yhatUpper: 5_123_456.7891,
          }),
        ],
        config
      );

      expect(
        renderContent(
          large.extraTooltipContent(
            getContext(HOUR_MS, value =>
              value.toLocaleString(undefined, {maximumFractionDigits: 4})
            )
          )
        )
      ).toContain('threshold5,123,457');
    });
  });
});
