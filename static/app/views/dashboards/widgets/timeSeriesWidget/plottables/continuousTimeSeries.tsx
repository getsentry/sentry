import type {
  CustomSeriesOption,
  CustomSeriesRenderItem,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemReturn,
  SeriesOption,
} from 'echarts';

import {defined} from 'sentry/utils/defined';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import type {TimeSeriesSegmentField} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {
  isExtrapolatedTimeSeriesItem,
  isLowConfidenceTimeSeriesItem,
} from 'sentry/utils/timeSeries/timeSeriesItemConfidence';
import {timeSeriesItemToEChartsDataPoint} from 'sentry/utils/timeSeries/timeSeriesItemToEChartsDataPoint';
import {isAPlottableTimeSeriesValueType} from 'sentry/views/dashboards/widgets/common/typePredicates';
import type {
  TimeSeries,
  TimeSeriesItem,
  TimeSeriesValueUnit,
} from 'sentry/views/dashboards/widgets/common/types';
import {formatTimeSeriesLabel} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabel';
import {formatTimeSeriesName} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesName';
import {formatTimeSeriesTransformations} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesTransformations';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/lowConfidenceStripes';
import {FALLBACK_TYPE} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';

import type {PlottableConfidence, PlottableTimeSeriesValueType} from './plottable';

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
   * Color behind the plot. Faded line stretches are blended into it rather than
   * drawn translucent, so they stay opaque and cover the hatch under the data
   */
  backgroundColor?: string;
  /**
   * Draws a line's low confidence stretches again over it, thicker and in its
   * color mixed toward `textColor`, for lines that share a chart
   */
  lowConfidenceStretches?: boolean;
  /**
   * Hatches the plottable's low confidence bars and areas with lines in a
   * contrasting shade of their color
   */
  lowConfidenceStripes?: boolean;
  /**
   * Draws low confidence bars in a solid lighter tint of their color over
   * `backgroundColor`, for bars too thin or dense to hatch. The chart draws a
   * solid line of the color along their tops
   */
  lowConfidenceTint?: boolean;
  /**
   * Color of the chart's text
   */
  textColor?: string;
  /**
   * Which item properties get their own visual treatment (e.g., incomplete or low-confidence buckets). Defaults to `['completeness']`
   */
  segmentBy?: readonly TimeSeriesSegmentField[];
};

/**
 * Whether an item gets the low confidence treatment. Incomplete buckets are
 * drawn in the incomplete style instead, as in `confidence`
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

  get labelSuffix(): string {
    return formatTimeSeriesTransformations(this.timeSeries.requestedTransformations);
  }

  get isEmpty(): boolean {
    return this.timeSeries.values.every(datum => datum.value === null);
  }

  get confidence(): PlottableConfidence {
    const values = this.timeSeries.values.filter(datum => datum.value !== null);
    // Incomplete buckets are partial, so they often have few samples. Charts draw
    // them in the incomplete style, which hides low confidence, so they don't count
    const completeValues = values.filter(datum => !datum.incomplete);
    const lowCount = completeValues.filter(isLowConfidenceTimeSeriesItem).length;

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
    const {interval} = this.timeSeries.meta;

    return mergeTimeRanges(
      this.timeSeries.values
        .filter(isMarkedLowConfidence)
        .map(({timestamp}) => ({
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

  /**
   * The low confidence stretches, clipped to the data, each with its top along
   * the series and its bottom along `stackedOn`. A stretch's ends can fall
   * between data points, so its edges are interpolated there
   */
  protected lowConfidenceStretches(
    unit: TimeSeriesValueUnit,
    stackedOn: ReadonlyMap<number, number> = new Map()
  ): LowConfidenceStretch[] {
    const points = scaleTimeSeriesData(this.timeSeries, unit).values.filter(
      item => item.value !== null
    );
    const timestamps = points.map(item => item.timestamp);
    const bottoms: Point[] = points.map(({timestamp}) => [
      timestamp,
      stackedOn.get(timestamp) ?? 0,
    ]);
    const tops: Point[] = points.map(({timestamp, value}) => [
      timestamp,
      (stackedOn.get(timestamp) ?? 0) + (value ?? 0),
    ]);

    const first = timestamps.at(0);
    const last = timestamps.at(-1);
    if (!defined(first) || !defined(last)) {
      return [];
    }

    return this.lowConfidenceRanges
      .map(({start, end}) => ({start: Math.max(start, first), end: Math.min(end, last)}))
      .filter(({start, end}) => start < end)
      .map(({start, end}) => {
        const edges = [
          start,
          ...timestamps.filter(timestamp => timestamp > start && timestamp < end),
          end,
        ];

        return {
          start,
          end,
          top: edges.map((x): Point => [x, interpolate(tops, x)]),
          bottom: edges.map((x): Point => [x, interpolate(bottoms, x)]),
        };
      });
  }

  /**
   * Stripes over the low confidence stretches, between the series and
   * `stackedOn`, so the series stays one series rather than being split into
   * segments
   */
  protected lowConfidenceStripesSeries(
    {
      unit,
      yAxisPosition,
      stackedOn,
    }: Pick<ContinuousTimeSeriesPlottingOptions, 'unit' | 'yAxisPosition'> & {
      stackedOn?: ReadonlyMap<number, number>;
    },
    stripeColor: string
  ): CustomSeriesOption {
    return this.lowConfidenceSeries(
      LOW_CONFIDENCE_STRIPES_SUFFIX,
      yAxisPosition,
      this.lowConfidenceStretches(unit, stackedOn),
      ({top, bottom}, api) => ({
        type: 'polygon',
        silent: true,
        // Over an area's fill (0), under a line (10)
        z2: 5,
        shape: {points: [...top, ...bottom.toReversed()].map(point => api.coord(point))},
        style: {
          // A decal only draws over a fill
          fill: 'transparent',
          decal: hatchLinesDecal(stripeColor),
        },
      })
    );
  }

  /**
   * A custom series drawing each low confidence stretch with `render`. It takes
   * the series' own name, so hiding the series from the legend hides it too
   */
  protected lowConfidenceSeries(
    idSuffix: string,
    yAxisPosition: ContinuousTimeSeriesPlottingOptions['yAxisPosition'],
    stretches: LowConfidenceStretch[],
    render: (
      stretch: LowConfidenceStretch,
      api: CustomSeriesRenderItemAPI
    ) => CustomSeriesRenderItemReturn
  ): CustomSeriesOption {
    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const stretch = stretches[params.dataIndex];
      return stretch ? render(stretch, api) : null;
    };

    return {
      id: `${this.name}${idSuffix}`,
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: stretches.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem,
      // The same `z` as line series, so `z2` places the stretch's shapes among
      // an area's fill and its line
      z: 3,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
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

type Point = [x: number, y: number];

type LowConfidenceStretch = TimeRange & {
  bottom: Point[];
  top: Point[];
};

/**
 * Linear interpolation of a line through `points` at `x`, clamped to its ends.
 * `points` must be sorted by `x`
 */
function interpolate(points: Point[], x: number): number {
  const afterIndex = points.findIndex(([pointX]) => pointX >= x);
  const after = points[afterIndex];
  const before = points[afterIndex - 1];

  if (!after) {
    return points.at(-1)?.[1] ?? 0;
  }

  if (!before || after[0] === x) {
    return after[1];
  }

  const [beforeX, beforeY] = before;
  const [afterX, afterY] = after;

  return beforeY + ((afterY - beforeY) * (x - beforeX)) / (afterX - beforeX);
}

const LOW_CONFIDENCE_STRIPES_SUFFIX = '__low_confidence_stripes';
