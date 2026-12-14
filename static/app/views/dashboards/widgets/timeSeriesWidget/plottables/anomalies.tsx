import type {Theme} from '@emotion/react';
import type {CustomSeriesRenderItem, LineSeriesOption, SeriesOption} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_MIN_WIDTH_PX,
  ANOMALY_AREA_OPACITY,
  ANOMALY_HIGHLIGHTED_AREA_OPACITY,
  ANOMALY_THRESHOLD_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
} from './plottable';

/**
 * What Seer returned for one bucket. A bucket is defined by the chart's selected time interval.
 * E.g., if 5 minutes is selected, each bucket is 5 minutes long.
 *
 * A bucket is anomalous if Seer thinks the value is outside the expected range for that time
 * interval.
 */
interface AnomalyBucket {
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
 * Consecutive AnomalyBuckets which have isAnomaly set to true, turned into one time range to be plotted
 */
export interface Anomaly {
  /**
   * Whether the anomaly runs to the last bucket, so it may not have ended
   */
  isOngoing: boolean;
  range: TimeRange;
}

type AnomaliesConfig = {
  /**
   * Type of the Y axis to draw against. The bounds are values of the plotted
   * series, so this should be the type of that series
   */
  dataType: PlottableTimeSeriesValueType;
  /**
   * Bucket width, in milliseconds
   */
  interval: number;
  name: string;
};

type AnomaliesPlottingOptions = {
  theme: Theme;
  /**
   * Anomaly areas are clipped to these bounds
   */
  bounds?: TimeRange;
};

export class Anomalies implements Plottable {
  buckets: readonly AnomalyBucket[];
  config: Readonly<AnomaliesConfig>;
  anomalyRanges: TimeRange[];
  private indexByTimestamp: Map<number, number>;

  // Required by `Plottable`. Anomaly detection runs on the plotted data, so
  // nothing here is extrapolated beyond what that data already is
  confidence: PlottableConfidence = 'full';
  dataUnit = null;
  needsColor = false;

  constructor(buckets: readonly AnomalyBucket[], config: AnomaliesConfig) {
    this.buckets = buckets.toSorted((a, b) => a.timestamp - b.timestamp);
    this.config = config;
    this.anomalyRanges = mergeTimeRanges(
      this.buckets
        .filter(bucket => bucket.isAnomaly)
        .map(bucket => ({
          start: bucket.timestamp,
          end: bucket.timestamp + config.interval,
        }))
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

  get name(): string {
    return this.config.name;
  }

  get dataType(): PlottableTimeSeriesValueType {
    return this.config.dataType;
  }

  get label(): string {
    return this.config.name;
  }

  get isEmpty(): boolean {
    return this.buckets.length === 0;
  }

  get start(): number | null {
    return this.buckets.at(0)?.timestamp ?? null;
  }

  get end(): number | null {
    return this.buckets.at(-1)?.timestamp ?? null;
  }

  toSeries({theme, bounds}: AnomaliesPlottingOptions): SeriesOption[] {
    const color = theme.tokens.graphics.danger.vibrant;
    const upperData = this.buckets.map((bucket): [number, number | null] => [
      bucket.timestamp,
      bucket.yhatUpper ?? null,
    ]);

    // The lines are decoration only, so they're silent: the tooltip reads
    // them via `getThresholdAt` and `getAnomalyAt`
    const lineSeriesBase: LineSeriesOption = {
      type: 'line',
      symbol: 'none',
      silent: true,
      animation: false,
    };

    // Each value is drawn at its bucket's start, so an area runs from half a
    // bucket before its first point to half a bucket after its last
    const halfBucket = this.config.interval / 2;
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
      const width = Math.max(right - left, ANOMALY_AREA_MIN_WIDTH_PX);
      const x = (left + right - width) / 2;
      return {
        type: 'rect',
        shape: {x, y, width, height},
        style: {fill: ANOMALY_AREA_COLOR, opacity: ANOMALY_AREA_OPACITY},
        emphasis: {style: {opacity: ANOMALY_HIGHLIGHTED_AREA_OPACITY}},
      };
    };

    return [
      {
        ...lineSeriesBase,
        id: `${this.name}-above`,
        name: `${this.name}-above`,
        data: upperData,
        lineStyle: {opacity: 0},
        areaStyle: {color, opacity: ANOMALY_THRESHOLD_AREA_OPACITY, origin: 'end'},
        z: 1,
      },
      {
        ...lineSeriesBase,
        id: `${this.name}-upper`,
        name: `${this.name}-upper`,
        data: upperData,
        color,
        lineStyle: {color, type: 'dashed', width: 1},
      },
      {
        id: `${this.name}-areas`,
        name: `${this.name}-areas`,
        type: 'custom',
        data: anomalyRanges.map(({start, end}) => [start, end]),
        // Mapping only `x` keeps the timestamps out of the Y axis extent
        encode: {x: [0, 1]},
        renderItem: renderAnomalyArea,
        clip: true,
        z: 1,
        cursor: 'default',
        animation: false,
      },
    ];
  }
}
