import type {Theme} from '@emotion/react';
import {IconClock} from '@sentry/icons/clock';
import type {CustomSeriesRenderItem, LineSeriesOption, SeriesOption} from 'echarts';

import {formatDateTime} from '@sentry/scraps/dateTime';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_OPACITY,
  ANOMALY_HIGHLIGHTED_AREA_OPACITY,
  ANOMALY_THRESHOLD_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {smartRound} from 'sentry/views/detectors/utils/anomalyThresholdSeries';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
  PlottableTooltipContext,
  TooltipBaggage,
} from './plottable';

/**
 * Translated from the data returned by Seer.A bucket has only a start
 * timestamp, not a width: every bucket is `config.interval` milliseconds long.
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
  /**
   * Name of the plottable the anomalies were detected on. Its tooltip rows
   * show how far above the threshold they are
   */
  seriesName: string;
};

type AnomaliesPlottingOptions = {
  theme: Theme;
  /**
   * Anomaly areas are clipped to these bounds
   */
  bounds?: TimeRange;
};

export class Anomalies implements Plottable {
  buckets: readonly Bucket[];
  config: Readonly<AnomaliesConfig>;
  anomalyRanges: TimeRange[];
  private indexByTimestamp: Map<number, number>;

  // Required by `Plottable`. Anomaly detection runs on the plotted data, so
  // nothing here is extrapolated beyond what that data already is
  confidence: PlottableConfidence = 'full';
  dataUnit = null;
  needsColor = false;

  constructor(buckets: readonly Bucket[], config: AnomaliesConfig) {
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

  getBaggage(timestamp: number): TooltipBaggage {
    const threshold = this.getThresholdAt(timestamp);
    return threshold === null ? {} : {thresholds: {[this.config.seriesName]: threshold}};
  }

  extraTooltipContent({
    timestamp,
    formatValue,
    utc,
  }: PlottableTooltipContext): React.ReactNode {
    const anomaly = this.getAnomalyAt(timestamp);
    if (!anomaly) {
      return null;
    }
    return (
      <AnomalyTooltipDetails
        anomaly={anomaly}
        threshold={this.getThresholdAt(timestamp)}
        formatValue={value => formatValue(value, this.dataType)}
        utc={utc}
      />
    );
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
    // them via `getBaggage` and `extraTooltipContent`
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

interface AnomalyTooltipDetailsProps {
  anomaly: Anomaly;
  formatValue: (value: number) => string;
  threshold: number | null;
  utc: boolean;
}

/**
 * Formatted like the chart tooltip's header. The header already shows the
 * timezone, so it's left out here
 */
function formatTime(timestamp: number, utc: boolean): string {
  return formatDateTime(timestamp, {
    timezone: utc ? 'UTC' : undefined,
    showTimezone: false,
  });
}

function PeriodRow({label, time}: {label: string; time: string}) {
  return (
    <Flex justify="between" align="center" gap="xl">
      <Flex as="span" align="center" gap="sm">
        <IconClock size="xs" variant="muted" />
        <Text>{label}</Text>
      </Flex>
      <Text>{time}</Text>
    </Flex>
  );
}

/**
 * The threshold, and when the anomaly started and ended, for a tooltip over an
 * anomaly
 */
function AnomalyTooltipDetails({
  anomaly,
  formatValue,
  threshold,
  utc,
}: AnomalyTooltipDetailsProps) {
  const {range, isOngoing} = anomaly;

  return (
    <Stack width="100%">
      {threshold === null ? null : (
        <Flex justify="between" align="baseline">
          <Flex as="span" align="center" gap="xs">
            <Container
              as="span"
              display="inline-block"
              width="10px"
              height="10px"
              radius="full"
              borderColor="primary"
            />
            <Text>{t('threshold')}</Text>
          </Flex>
          {/* Prophet's bounds aren't whole numbers, so round them like detector charts do */}
          <Text>{formatValue(smartRound(threshold))}</Text>
        </Flex>
      )}
      <PeriodRow label={t('Started')} time={formatTime(range.start, utc)} />
      <PeriodRow
        label={t('Ended')}
        time={isOngoing ? t('Ongoing') : formatTime(range.end, utc)}
      />
    </Stack>
  );
}
