import type {Confidence} from 'sentry/types/organization';
import type {DataUnit} from 'sentry/utils/discover/fields';
import type {ThresholdsConfig} from 'sentry/views/dashboards/widgetBuilder/buildSteps/thresholdsStep/thresholds';

type AttributeValueType =
  | 'number'
  | 'integer'
  | 'date'
  | 'boolean'
  | 'duration'
  | 'percentage'
  | 'percent_change'
  | 'string'
  | 'size'
  | 'rate'
  | 'score'
  | 'currency'
  | 'array';

type AttributeValueUnit = DataUnit | null;

type TimeSeriesValueType = AttributeValueType;
export type TimeSeriesValueUnit = AttributeValueUnit;
export type TimeSeriesMeta = {
  /**
   * Difference between the timestamps of the datapoints, in milliseconds.
   */
  interval: number;
  /**
   * The type of the values (e.g., "duration")
   */
  valueType: TimeSeriesValueType;
  /**
   * The unit of the values, if available. The value unit is null if the value type is unitless (e.g., "number"), or the unit could not be determined (this is usually an error case).
   */
  valueUnit: TimeSeriesValueUnit;
  dataScanned?: 'partial' | 'full';
  /**
   * `isOther` is true if this `TimeSeries` is the result of a `groupBy` query, and this is the "other" group.
   */
  isOther?: boolean;
  /**
   * For a top N request, the order is the position of this `TimeSeries` within the respective yAxis.
   */
  order?: number;
};

export type TimeSeriesItem = {
  /**
   * Milliseconds since Unix epoch
   */
  timestamp: number;
  value: number | null;
  confidence?: Confidence;
  /**
   * Indicates that the data point only contains partial data. The frontend uses this information when plotting timeseries, to indicate to the user that some of the data is not reliable. A reason may be attached.
   */
  incomplete?: boolean;
  incompleteReason?: IncompleteReason;
  /**
   * Indicates the sample count that's associated with the data point. Might be `undefined` if the data set doesn't support extrapolation, or `null` if the extrapolation data was not known.
   */
  sampleCount?: number | null;
  /**
   * Indicates the sampling rate that's associated with the data point. Might be `undefined` if the data set doesn't support extrapolation, or `null` if the extrapolation data was not known.
   */
  sampleRate?: number | null;
};

/**
 * Why a bucket holds less data than its width suggests. Mirrors `IncompleteReason` in `src/sentry/api/endpoints/timeseries.py`.
 *
 * - `NOT_ELAPSED`: the bucket's time window hasn't finished yet
 * - `INGESTION_PENDING`: the window has elapsed, but events for it may still be arriving
 * - `OUTSIDE_RETENTION`: the bucket starts before the project's retention window
 * - `EXCEEDS_QUERY_RANGE`: the bucket extends past the requested time range
 */
type IncompleteReason =
  | 'NOT_ELAPSED'
  | 'INGESTION_PENDING'
  | 'OUTSIDE_RETENTION'
  | 'EXCEEDS_QUERY_RANGE';

/**
 * Shared base type for grouping information.
 * The `value` can sometimes be an array, because some datasets support array values.
 * e.g., in the error dataset, the error type could be an array that looks like `["Exception", null, "TypeError"]`
 */
type GroupBy = {
  key: string;
  value: string | number | boolean | null | Array<string | null> | Array<number | null>;
};

// Aliases - allows divergence later if unique cases arise
export type TimeSeriesGroupBy = GroupBy;
type CategoricalGroupBy = GroupBy;

/**
 * Time series data. Unlike other time series abstractions, this is tightly supported by both the backend and the frontend. The `/events-timeseries/` endpoint uses this as the respone data, and `TimeSeriesWidgetVisualization` plottable objects accept this as the backing data.
 */
export type TimeSeries = {
  meta: TimeSeriesMeta;
  values: TimeSeriesItem[];
  yAxis: string;
  /**
   * Represents the grouping information for the time series, if applicable.
   * e.g., if the initial request supplied a `groupBy` query param of `"span.op"`, the
   * `groupBy` of the `TimeSeries` could be `[{key: 'span.op': value: 'db' }]`
   * If the `excludeOther` query param is `true`, an "other" time series will be part of the response. `TimeSeries.meta.isOther` specifies the "other" time series, and `groupBy` is `null` in that case
   */
  groupBy?: TimeSeriesGroupBy[] | null;
  requestedTransformations?: readonly string[];
};

export type TabularValueType = AttributeValueType | null;
export type TabularValueUnit = AttributeValueUnit;
export type TabularMeta<TFields extends string = string> = {
  fields: Record<TFields, TabularValueType>;
  units: Record<TFields, TabularValueUnit>;
};
type TabularRowValue = number | string | string[] | boolean | null;

export type TabularRow<TFields extends string = string> = Record<
  TFields,
  TabularRowValue
>;

export type TabularData<TFields extends string = string> = {
  data: Array<TabularRow<TFields>>;
  meta: TabularMeta<TFields>;
};

export type TabularColumn<TFields extends string = string> = {
  key: TFields;
  sortable?: boolean;
  type?: TabularValueType;
  width?: number;
};

type ErrorProp = Error | string;
export interface ErrorPropWithResponseJSON extends Error {
  responseJSON?: {detail: string};
}

export interface StateProps {
  error?: ErrorProp | ErrorPropWithResponseJSON;
  isLoading?: boolean;
  onRetry?: () => void;
}

export type Thresholds = ThresholdsConfig;

export type Release = {timestamp: string; version: string};

export type LegendSelection = Record<string, boolean>;

/**
 * The type of values in a categorical series.
 * This is the broadest set of types supported - any value type that can come
 * from the API. The plottable layer constrains this to plottable types.
 */
type CategoricalValueType = AttributeValueType;

/**
 * The type of a category in a categorical series.
 * Matches the possible values in a TabularRow, since the source data is from
 * the same endpoint
 */
export type CategoricalItemCategory = TabularRowValue;
type CategoricalItemValue = number | null;

/**
 * A single item in a categorical bar chart series.
 */
export interface CategoricalItem {
  /**
   * The category value for this data point.
   */
  category: CategoricalItemCategory;
  /**
   * The numeric value for this category.
   */
  value: CategoricalItemValue;
}

/**
 * Metadata for a categorical series.
 */
interface CategoricalSeriesMeta {
  /**
   * The type of the values (e.g., "duration", "number")
   */
  valueType: CategoricalValueType;
  /**
   * The unit of the values, if applicable.
   */
  valueUnit: DataUnit | null;
}

/**
 * A categorical data series for bar charts. Unlike time series,
 * categorical series have discrete labels on the X axis rather than timestamps.
 */
export interface CategoricalSeries {
  /**
   * Metadata about the series.
   */
  meta: CategoricalSeriesMeta;
  /**
   * The aggregate function this series represents (e.g., "p95(span.duration)").
   */
  valueAxis: string;
  /**
   * The data points in this series.
   */
  values: CategoricalItem[];
  /**
   * Represents the grouping information for the series, if applicable.
   */
  groupBy?: CategoricalGroupBy[] | null;
}

/**
 * The type of values in a heatmap series.
 * This is the broadest set of types supported - any value type that can come
 * from the API. The plottable layer constrains this to plottable types.
 */
type HeatMapValueType = AttributeValueType;
export type HeatMapValueUnit = AttributeValueUnit;

/**
 * A single item in a heat map series.
 */
export interface HeatMapItem {
  /**
   * The X-axis value
   */
  xAxis: number;
  /**
   * The Y-axis value
   */
  yAxis: number;
  /**
   * The Z-axis value. This can be null if the value is missing.
   */
  zAxis: number | null;
  /**
   * Confidence of the item's X-axis bucket. `'low'` where the bucket's data is
   * extrapolated from too few samples to be reliable
   */
  confidence?: Confidence;
}

interface BoundedMeta {
  /**
   * The largest value of data on the axis
   */
  end: number;
  /**
   * The name of the series. Corresponds to what it's plotting. Could be `"time"` or something like `"count()"`
   */
  name: string;
  /**
   * The smallest value of data on the axis
   */
  start: number;
}

interface BucketedMeta {
  /**
   * The total count of buckets on this axis. Matches what was requested, if were requested
   */
  bucketCount: number;
  /**
   * The size of the buckets on this axis.
   */
  bucketSize: number;
}

interface NamedMeta {
  /**
   * The name of the series. Corresponds to what it's plotting. Could be `"time"` or something like `"count()"`
   */
  name: string;
}

/**
 * Metadata for a heat map series X-axis. Right now this axis is always time.
 */
interface HeatMapSeriesXAxisMeta extends NamedMeta, BoundedMeta, BucketedMeta {}

/**
 * Metadata for a heat map series Y axis. Right now this is the only axis that is configurable by the user, so it returns the value type and unit.
 */
interface HeatMapSeriesYAxisMeta extends NamedMeta, BoundedMeta, BucketedMeta {
  /**
   * The type of the values (e.g., "duration", "number")
   */
  valueType: HeatMapValueType;
  /**
   * The unit of the values, if applicable.
   */
  valueUnit: DataUnit | null;
}

/**
 * Metadata for a heat map series Z axis. Right now this is always a count.
 */
interface HeatMapSeriesZAxisMeta extends NamedMeta, BoundedMeta {}

/**
 * Metadata for a heat map series.
 */
interface HeatMapSeriesMeta {
  xAxis: HeatMapSeriesXAxisMeta;
  yAxis: HeatMapSeriesYAxisMeta;
  zAxis: HeatMapSeriesZAxisMeta;
}

/**
 * A heat map data series for heat map visualizations.
 */
export interface HeatMapSeries {
  /**
   * Metadata about the series.
   */
  meta: HeatMapSeriesMeta;
  /**
   * The data points in this series.
   */
  values: HeatMapItem[];
  /**
   * Represents the grouping information for the series, if applicable.
   */
  groupBy?: CategoricalGroupBy[] | null;
}
