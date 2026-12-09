import type {Theme} from '@emotion/react';
import type {CustomSeriesRenderItem, LineSeriesOption, SeriesOption} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_OPACITY,
  ANOMALY_THRESHOLD_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
} from './plottable';

interface AnomalyBucket {
  isAnomaly: boolean;
  /**
   * Bucket start, in milliseconds
   */
  timestamp: number;
  /**
   * The top of Prophet's expected range for the bucket, if it has one
   */
  yhatUpper?: number | null;
}

export interface AnomalyAtTimestamp {
  /**
   * The anomaly the bucket is part of, if it's anomalous
   */
  anomaly: {
    /**
     * Index of the anomaly's area in the series `areasSeriesId` names, for
     * highlighting it
     */
    index: number;
    /**
     * Whether the anomaly runs to the last bucket, so it may not have ended
     */
    isOngoing: boolean;
    range: TimeRange;
  } | null;
  /**
   * The upper bound as drawn, so smoothed
   */
  threshold: number | null;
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

/**
 * Alerts don't highlight anomalies, so this has no counterpart there
 */
const HIGHLIGHTED_ANOMALY_AREA_OPACITY = 0.6;

/**
 * Used for smoothing bounds
 */
const SMOOTHING_HALF_WINDOW_MS = 30 * 60_000;

/**
 * Anomaly areas are at least this wide, so a single bucket stays visible.
 */
const MIN_AREA_WIDTH_PX = 4;

/**
 * Anomaly series are decoration only: the tooltip reads them via `getAt`
 */
const NON_INTERACTIVE = {
  silent: true,
  animation: false,
  legendHoverLink: false,
  tooltip: {show: false},
} as const;

/**
 * Seer's Prophet bounds have a lot jitter the smaller the interval, so
 * the bounds are smoothed using a moving average of neighbours within
 * half buckets. Missing values are skipped.
 */
export function smoothBound(
  values: ReadonlyArray<number | null>,
  halfWindow: number
): Array<number | null> {
  if (halfWindow < 1) {
    return [...values];
  }
  return values.map((value, index) => {
    if (value === null) {
      return null;
    }
    let total = 0;
    let count = 0;
    const end = Math.min(values.length - 1, index + halfWindow);
    for (let i = Math.max(0, index - halfWindow); i <= end; i++) {
      const neighbour = values[i];
      if (neighbour !== null && neighbour !== undefined) {
        total += neighbour;
        count += 1;
      }
    }
    return total / count;
  });
}

export class Anomalies implements Plottable {
  buckets: readonly AnomalyBucket[];
  config: Readonly<AnomaliesConfig>;
  anomalyRanges: TimeRange[];
  private smoothedUpper: Array<number | null>;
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
    this.smoothedUpper = smoothBound(
      this.buckets.map(bucket => bucket.yhatUpper ?? null),
      Math.floor(SMOOTHING_HALF_WINDOW_MS / config.interval)
    );
    this.indexByTimestamp = new Map(
      this.buckets.map((bucket, index) => [bucket.timestamp, index])
    );
  }

  /**
   * The threshold at a bucket, and the anomaly it's part of. `null` if there's
   * no bucket at that timestamp.
   */
  getAt(timestamp: number): AnomalyAtTimestamp | null {
    const index = this.indexByTimestamp.get(timestamp);
    if (index === undefined) {
      return null;
    }
    const lastTimestamp = this.end ?? -Infinity;
    const range = this.anomalyRanges.find(
      ({start, end}) => start <= timestamp && timestamp < end
    );
    return {
      threshold: this.smoothedUpper[index] ?? null,
      anomaly: range
        ? {
            range,
            index: this.anomalyRanges.indexOf(range),
            isOngoing: range.end > lastTimestamp,
          }
        : null,
    };
  }

  get name(): string {
    return this.config.name;
  }

  get areasSeriesId(): string {
    return `${this.name}-areas`;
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
    const color = theme.colors.red400;
    const upperData = this.buckets.map((bucket, index): [number, number | null] => [
      bucket.timestamp,
      this.smoothedUpper[index] ?? null,
    ]);

    const shared: LineSeriesOption = {...NON_INTERACTIVE, type: 'line', symbol: 'none'};

    // Each value is drawn at its bucket's start, so an area runs from half a
    // bucket before its first point to half a bucket after its last
    const halfBucket = this.config.interval / 2;
    const centeredRanges = this.anomalyRanges.map(({start, end}) => ({
      start: start - halfBucket,
      end: end - halfBucket,
    }));
    // Ranges outside the bounds are kept, and not drawn, so each data item's
    // index stays the anomaly's index for highlighting
    const anomalyRanges = bounds
      ? centeredRanges.map(({start, end}) => ({
          start: Math.max(start, bounds.start),
          end: Math.min(end, bounds.end),
        }))
      : centeredRanges;

    const renderAnomalyArea: CustomSeriesRenderItem = (params, api) => {
      if (Number(api.value(0)) >= Number(api.value(1))) {
        return null;
      }
      const [left] = api.coord([api.value(0), 0]);
      const [right] = api.coord([api.value(1), 0]);
      if (!defined(left) || !defined(right)) {
        return null;
      }
      const {y, height} = params.coordSys as CartesianCoordSys;
      const width = Math.max(right - left, MIN_AREA_WIDTH_PX);
      const x = (left + right - width) / 2;
      return {
        type: 'rect',
        shape: {x, y, width, height},
        style: {fill: ANOMALY_AREA_COLOR, opacity: ANOMALY_AREA_OPACITY},
        emphasis: {style: {opacity: HIGHLIGHTED_ANOMALY_AREA_OPACITY}},
      };
    };

    return [
      {
        ...shared,
        id: `${this.name}-above`,
        name: `${this.name}-above`,
        data: upperData,
        lineStyle: {opacity: 0},
        areaStyle: {color, opacity: ANOMALY_THRESHOLD_AREA_OPACITY, origin: 'end'},
        z: 1,
      },
      {
        ...shared,
        id: `${this.name}-upper`,
        name: `${this.name}-upper`,
        data: upperData,
        color,
        lineStyle: {color, type: 'dashed', width: 1},
      },
      {
        id: this.areasSeriesId,
        name: this.areasSeriesId,
        type: 'custom',
        data: anomalyRanges.map(({start, end}) => [start, end]),
        // Mapping only `x` keeps the timestamps out of the Y axis extent
        encode: {x: [0, 1]},
        renderItem: renderAnomalyArea,
        clip: true,
        ...NON_INTERACTIVE,
      },
    ];
  }
}
