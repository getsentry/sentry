import type {Theme} from '@emotion/react';
import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_OPACITY,
  ANOMALY_HIGHLIGHTED_AREA_OPACITY,
  ANOMALY_THRESHOLD_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

/**
 * Translated from the data returned by Seer. A bucket has only a start
 * timestamp, not a width: every bucket is as wide as its series' interval.
 *
 * A bucket is anomalous if Seer thinks the value is outside the expected range for
 * that time interval.
 */
export interface Bucket {
  /**
   * Whether Seer flagged the bucket as anomalous
   */
  isAnomaly: boolean;
  /**
   * Bucket start, in milliseconds
   */
  timestamp: number;
  /**
   * The top of Prophet's expected range for the bucket, if it has one.
   */
  yhatUpper?: number | null;
}

/**
 * Consecutive AnomalyBuckets which have isAnomaly set to true, turned
 * into one time range to be plotted
 */
export interface Anomaly {
  /**
   * Whether the anomaly runs to the last bucket, so it may not have ended
   */
  isOngoing: boolean;
  range: TimeRange;
}

/**
 * The `anomalyOverlay` prop of `TimeSeriesWidgetVisualization`: the buckets
 * Seer returned for one series of the chart, and the name of that series
 */
export interface AnomalyOverlayProps {
  buckets: readonly Bucket[];
  /**
   * `name` of the plottable the anomalies were detected on
   */
  seriesName: string;
}

type AnomaliesPlottingOptions = {
  /**
   * Name of the series the anomalies belong to. The anomaly series share it,
   * so the legend shows and hides them with that series
   */
  name: string;
  theme: Theme;
  /**
   * Y axis of the series the anomalies belong to
   */
  yAxisIndex: number;
  /**
   * Anomaly areas are clipped to these bounds
   */
  bounds?: TimeRange;
};

/**
 * Seer's expected range and anomalies, overlaid on one series of a chart.
 * `TimeSeriesWidgetVisualization` builds this from its `anomalyOverlay` prop,
 * draws it with that series, and reads it for the tooltip
 */
export class AnomalyOverlay {
  buckets: readonly Bucket[];
  anomalyRanges: TimeRange[];
  private interval: number;
  private indexByTimestamp: Map<number, number>;

  /**
   * @param interval Bucket width, in milliseconds
   */
  constructor(buckets: readonly Bucket[], interval: number) {
    this.buckets = buckets.toSorted((a, b) => a.timestamp - b.timestamp);
    this.interval = interval;
    this.anomalyRanges = mergeTimeRanges(
      this.buckets
        .filter(bucket => bucket.isAnomaly)
        .map(bucket => ({start: bucket.timestamp, end: bucket.timestamp + interval}))
    );
    this.indexByTimestamp = new Map(
      this.buckets.map((bucket, index) => [bucket.timestamp, index])
    );
  }

  /**
   * The red dashed line's value at a bucket. `null` if there's no bucket at
   * that timestamp, or Seer gave it no bound
   */
  getThresholdAt(timestamp: number): number | null {
    const index = this.indexByTimestamp.get(timestamp);
    return index === undefined ? null : (this.buckets[index]?.yhatUpper ?? null);
  }

  /**
   * The anomaly a timestamp falls in, or `null` if it isn't in one
   */
  getAnomalyAt(timestamp: number): Anomaly | null {
    const range = this.anomalyRanges.find(
      ({start, end}) => start <= timestamp && timestamp < end
    );
    if (!range) {
      return null;
    }
    return {range, isOngoing: range.end > (this.end ?? -Infinity)};
  }

  get isEmpty(): boolean {
    return this.buckets.length === 0;
  }

  get end(): number | null {
    return this.buckets.at(-1)?.timestamp ?? null;
  }

  toSeries({
    name,
    theme,
    yAxisIndex,
    bounds,
  }: AnomaliesPlottingOptions): Array<LineSeriesOption | CustomSeriesOption> {
    const color = theme.tokens.graphics.danger.vibrant;
    const upperData = this.buckets.map((bucket): [number, number | null] => [
      bucket.timestamp,
      bucket.yhatUpper ?? null,
    ]);

    // Every anomaly series takes the name of its series, so the legend shows
    // and hides them together
    const seriesBase = {
      name,
      yAxisIndex,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };

    // The lines are decoration only, so they're silent
    const lineSeriesBase: LineSeriesOption = {
      ...seriesBase,
      type: 'line',
      symbol: 'none',
      silent: true,
    };

    // Each value is drawn at its bucket's start, so an area runs from half a
    // bucket before its first point to half a bucket after its last
    const halfBucket = this.interval / 2;
    const centeredRanges = this.anomalyRanges.map(({start, end}) => ({
      start: start - halfBucket,
      end: end - halfBucket,
    }));
    const anomalyRanges = bounds
      ? centeredRanges
          .map(({start, end}) => ({
            start: Math.max(start, bounds.start),
            end: Math.min(end, bounds.end),
          }))
          .filter(({start, end}) => start < end)
      : centeredRanges;

    const renderAnomalyArea: CustomSeriesRenderItem = (params, api) => {
      const [left] = api.coord([api.value(0), 0]);
      const [right] = api.coord([api.value(1), 0]);
      if (!defined(left) || !defined(right)) {
        return null;
      }
      const {y, height} = params.coordSys as CartesianCoordSys;
      return {
        type: 'rect',
        shape: {x: left, y, width: right - left, height},
        style: {fill: ANOMALY_AREA_COLOR, opacity: ANOMALY_AREA_OPACITY},
        emphasis: {style: {opacity: ANOMALY_HIGHLIGHTED_AREA_OPACITY}},
      };
    };

    return [
      {
        ...lineSeriesBase,
        id: `${name}-anomalies-above`,
        data: upperData,
        lineStyle: {opacity: 0},
        areaStyle: {color, opacity: ANOMALY_THRESHOLD_AREA_OPACITY, origin: 'end'},
        z: 1,
      },
      {
        ...lineSeriesBase,
        id: `${name}-anomalies-upper`,
        data: upperData,
        color,
        lineStyle: {color, type: 'dashed', width: 1},
      },
      {
        ...seriesBase,
        id: `${name}-anomalies-areas`,
        type: 'custom',
        data: anomalyRanges.map(({start, end}) => [start, end]),
        // Mapping only `x` keeps the timestamps out of the Y axis extent
        encode: {x: [0, 1]},
        renderItem: renderAnomalyArea,
        clip: true,
        z: 1,
        cursor: 'default',
      },
    ];
  }
}
