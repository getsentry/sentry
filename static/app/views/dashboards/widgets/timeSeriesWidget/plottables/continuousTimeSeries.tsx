import {Fragment} from 'react';
import {IconWarning} from '@sentry/icons/warning';
import type {SeriesOption} from 'echarts';
import type {CallbackDataParams} from 'echarts/types/dist/shared';
import uniq from 'lodash/uniq';

import {Text} from '@sentry/scraps/text';

import {isTokenFunction} from 'sentry/components/arithmeticBuilder/token';
import {tokenizeExpression} from 'sentry/components/arithmeticBuilder/tokenizer';
import {defined} from 'sentry/utils/defined';
import {isEquation, stripEquationPrefix} from 'sentry/utils/discover/fields';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import type {TimeSeriesSegmentField} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {
  isExtrapolatedTimeSeriesItem,
  isLowConfidenceTimeSeriesItem,
} from 'sentry/utils/timeSeries/timeSeriesItemConfidence';
import {
  ECHARTS_MISSING_DATA_VALUE,
  timeSeriesItemToEChartsDataPoint,
} from 'sentry/utils/timeSeries/timeSeriesItemToEChartsDataPoint';
import {isAPlottableTimeSeriesValueType} from 'sentry/views/dashboards/widgets/common/typePredicates';
import type {
  TimeSeries,
  TimeSeriesItem,
  TimeSeriesValueUnit,
} from 'sentry/views/dashboards/widgets/common/types';
import {formatTimeSeriesLabel} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabel';
import {formatTimeSeriesName} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesName';
import {formatTimeSeriesTransformations} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesTransformations';
import {FALLBACK_TYPE} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {
  ThresholdDelta,
  TooltipSeriesRow,
} from 'sentry/views/dashboards/widgets/timeSeriesWidget/tooltipSeriesRow';
import {parseConditionalAggregate} from 'sentry/views/explore/utils/parseConditionalAggregate';

import type {
  PlottableConfidence,
  PlottableTimeSeriesValueType,
  PlottableTooltipContext,
} from './plottable';

export type ContinuousTimeSeriesConfig = {
  /**
   * Optional alias. If not provided, the series name from the legend will be computed from the `TimeSeries`.
   */
  alias?: string;
  /**
   * Optional color. If not provided, a backfill from a common palette will be provided to `toSeries`
   */
  color?: string;
  /**
   * Optional name override. If not provided, the name will be computed from the `TimeSeries` yAxis and groupBy.
   * This is used for ECharts series identification (e.g. legend/tooltip lookup). Tooltips display the `timeSeries.label`
   * (alias or computed from `formatTimeSeriesLabel`), not this name.
   */
  name?: string;
};

export type ContinuousTimeSeriesDataPoint = {
  value: ReturnType<typeof timeSeriesItemToEChartsDataPoint>;
  completeness?: 'complete' | 'incomplete';
  confidence?: TimeSeriesItem['confidence'];
};

export type ContinuousTimeSeriesPlottingOptions = {
  /**
   * Final plottable color. If no color is specified in configuration, a fallback must be provided while attempting to plot
   */
  color: string;
  /**
   * Final plottable unit. This might be different from the original unit of the data, because we scale all time series to a single common unit.
   */
  unit: TimeSeriesValueUnit;
  /**
   * If the chart has multiple Y axes (e.g., plotting durations and rates on the same chart), whether this value should be plotted on the left or right axis.
   */
  yAxisPosition: 'left' | 'right';
  /**
   * Hatches the plottable's low confidence marks with lines in a contrasting
   * shade of the plottable's color
   */
  lowConfidenceStripes?: boolean;
  /**
   * Which item properties get their own visual treatment (e.g., incomplete or low-confidence buckets). Defaults to `['completeness']`
   */
  segmentBy?: readonly TimeSeriesSegmentField[];
};

/**
 * Whether an item gets the low confidence treatment. Incomplete buckets are
 * partial, so they often have few samples, but they're drawn in the incomplete
 * style, which hides low confidence, so they never count as low confidence.
 * `isLowConfidenceDataPoint` applies the same rule to ECharts data points
 */
export function isMarkedLowConfidence(item: TimeSeriesItem): boolean {
  return item.value !== null && !item.incomplete && isLowConfidenceTimeSeriesItem(item);
}

/**
 * `ContinuousTimeSeries` is a plottable that represents a continuous data time series. This is used for tasks like plotting a changing duration over time, for example. This is distinct from plotting items like sample series, threshold lines, etc. This ABC is inherited by specific plottable time series like `Line`, `Area`, and `Bars` to enforce the interface and share functionality.
 */
export abstract class ContinuousTimeSeries<
  TConfig extends ContinuousTimeSeriesConfig = ContinuousTimeSeriesConfig,
> {
  // Ideally both the `timeSeries` and `config` would be protected properties.
  timeSeries: Readonly<TimeSeries>;
  #timestamps: readonly number[];
  config?: Readonly<TConfig>;

  constructor(timeSeries: TimeSeries, config?: TConfig) {
    this.timeSeries = timeSeries;
    this.#timestamps = timeSeries.values.map(datum => datum.timestamp).toSorted();
    this.config = config;
  }

  /**
   * Continuous time series names need to be unique to disambiguate them from other series. We use both the `yAxis` and the `groupBy` to create the name. This makes it possible to pass in two different time series with the same `yAxis` as long as they have different `groupBy` information.
   * For cases where we have multiple time series with the same `yAxis` and no `groupBy` (for example dashboards with multiple filters), we can manually set the name.
   */
  get name(): string {
    return this.config?.name ?? formatTimeSeriesName(this.timeSeries);
  }

  get label(): string {
    return this.config?.alias ?? formatTimeSeriesLabel(this.timeSeries);
  }

  /**
   * Names of the aggregate functions this series plots, e.g. `['p95']` for `p95(span.duration)`, or `['count', 'count_unique']` for `equation|count() / count_unique(user)`. Conditional aggregates report their base aggregate, so `count_unique_if(...)` is `count_unique`. Empty if the `yAxis` has no aggregates.
   */
  get aggregates(): string[] {
    const {yAxis} = this.timeSeries;
    const fields = isEquation(yAxis)
      ? tokenizeExpression(stripEquationPrefix(yAxis))
          .filter(isTokenFunction)
          .map(token => token.text)
      : [yAxis];

    return uniq(
      fields.map(field => parseConditionalAggregate(field)?.name).filter(defined)
    );
  }

  get labelSuffix(): string {
    return formatTimeSeriesTransformations(this.timeSeries.requestedTransformations);
  }

  get isEmpty(): boolean {
    return this.timeSeries.values.every(datum => datum.value === null);
  }

  get confidence(): PlottableConfidence {
    const values = this.timeSeries.values.filter(datum => datum.value !== null);
    const completeValues = values.filter(datum => !datum.incomplete);
    const lowCount = values.filter(isMarkedLowConfidence).length;

    if (lowCount > 0) {
      return lowCount === completeValues.length ? 'low' : 'mixed';
    }

    return values.some(isExtrapolatedTimeSeriesItem) ? 'high' : 'full';
  }

  /**
   * Stretches of time covered by low confidence buckets. A bucket spans half an
   * interval either side of its timestamp, the slot a bar fills, so consecutive
   * buckets merge into one range. Incomplete buckets don't count, as in `confidence`
   */
  get lowConfidenceRanges(): TimeRange[] {
    return this.#toBucketRanges(
      this.#completeValues.filter(isLowConfidenceTimeSeriesItem)
    );
  }

  /**
   * Stretches of time covered by complete buckets, including empty ones, so
   * sparse data doesn't make a few low confidence buckets look like most of the
   * chart. Incomplete buckets don't count, as in `confidence`
   */
  get completeRanges(): TimeRange[] {
    return this.#toBucketRanges(this.#completeBuckets);
  }

  /**
   * Values from complete buckets that have data
   */
  get #completeValues(): TimeSeriesItem[] {
    return this.#completeBuckets.filter(datum => datum.value !== null);
  }

  /**
   * Incomplete buckets are partial and drawn in their own style, so confidence
   * calculations skip them
   */
  get #completeBuckets(): TimeSeriesItem[] {
    return this.timeSeries.values.filter(datum => !datum.incomplete);
  }

  /**
   * Converts bucket items into the merged time ranges they span
   */
  #toBucketRanges(items: readonly TimeSeriesItem[]): TimeRange[] {
    const {interval} = this.timeSeries.meta;

    return mergeTimeRanges(
      items.map(({timestamp}) => ({
        start: timestamp - interval / 2,
        end: timestamp + interval / 2,
      }))
    );
  }

  get needsColor(): boolean {
    return !this.config?.color;
  }

  get dataType(): PlottableTimeSeriesValueType {
    return isAPlottableTimeSeriesValueType(this.timeSeries.meta.valueType)
      ? this.timeSeries.meta.valueType
      : FALLBACK_TYPE;
  }

  get dataUnit(): TimeSeriesValueUnit {
    return this.timeSeries.meta.valueUnit;
  }

  get start(): number | null {
    return this.#timestamps.at(0) ?? null;
  }

  get end(): number | null {
    return this.#timestamps.at(-1) ?? null;
  }

  /**
   * Shallow clones `timeSeries` and constrains `timeSeries` data to be between
   * boundary datetime (if provided).
   */
  constrainTimeSeries(boundaryStart: Date | null, boundaryEnd: Date | null) {
    return {
      ...this.timeSeries,
      data: this.timeSeries.values.filter(dataItem => {
        const ts = new Date(dataItem.timestamp);
        return (
          (!boundaryStart || ts >= boundaryStart) && (!boundaryEnd || ts <= boundaryEnd)
        );
      }),
    };
  }

  /**
   * Converts an item to an ECharts data point. Confidence, and any fields the plottable segments by, ride along on the point, so the tooltip can read them for whichever point is hovered
   */
  protected toDataPoint(
    item: TimeSeriesItem,
    segmentBy: readonly TimeSeriesSegmentField[]
  ): ContinuousTimeSeriesDataPoint {
    return {
      value: timeSeriesItemToEChartsDataPoint(item),
      confidence: getConfidence(item),
      completeness: segmentBy.includes('completeness')
        ? getCompleteness(item)
        : undefined,
    };
  }

  scaleToUnit(destinationUnit: TimeSeriesValueUnit): TimeSeries {
    return scaleTimeSeriesData(this.timeSeries, destinationUnit);
  }

  tooltipLine(
    param: CallbackDataParams,
    {baggage, formatValue, showConfidence}: PlottableTooltipContext
  ): React.ReactNode {
    const value = Array.isArray(param.value) ? param.value[1] : undefined;
    const formattedValue = formatValue(
      typeof value === 'number' ? value : ECHARTS_MISSING_DATA_VALUE,
      this.dataType
    );

    return (
      <TooltipSeriesRow
        color={param.color}
        label={this.label}
        labelSuffix={this.labelSuffix}
        value={
          <Fragment>
            {typeof value === 'number' ? (
              <ThresholdDelta
                value={value}
                threshold={baggage.thresholds?.[this.name]}
                formatValue={delta => formatValue(delta, this.dataType)}
              />
            ) : null}
            {showConfidence && isLowConfidenceDataPoint(param.data) ? (
              // Trimming the text box, or laying the icon out in a flex row, moves
              // the value's baseline and makes the row taller than its neighbours
              <Text variant="inherit" wrap="nowrap" trim={false}>
                <IconWarning size="xs" aria-hidden style={{verticalAlign: '-0.125em'}} />{' '}
                {formattedValue}
              </Text>
            ) : (
              formattedValue
            )}
          </Fragment>
        }
      />
    );
  }

  abstract toSeries(plottingOptions: ContinuousTimeSeriesPlottingOptions): SeriesOption[];
}

export const DEFAULT_SEGMENT_BY: readonly TimeSeriesSegmentField[] = ['completeness'];

/**
 * Incomplete points don't count: the chart draws them in the incomplete style,
 * which hides low confidence
 */
export function isLowConfidenceDataPoint(data: unknown): boolean {
  return (
    typeof data === 'object' &&
    data !== null &&
    'confidence' in data &&
    data.confidence === 'low' &&
    !('completeness' in data && data.completeness === 'incomplete')
  );
}

function getCompleteness(
  item: TimeSeriesItem
): ContinuousTimeSeriesDataPoint['completeness'] {
  if (item.incomplete === undefined) {
    return undefined;
  }

  return item.incomplete ? 'incomplete' : 'complete';
}

function getConfidence(
  item: TimeSeriesItem
): ContinuousTimeSeriesDataPoint['confidence'] {
  return isLowConfidenceTimeSeriesItem(item) ? 'low' : item.confidence;
}
