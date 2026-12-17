import type {SeriesOption} from 'echarts';
import type {CallbackDataParams} from 'echarts/types/dist/shared';

import type {ReactEchartsRef} from 'sentry/types/echarts';
import type {ECHARTS_MISSING_DATA_VALUE} from 'sentry/utils/timeSeries/timeSeriesItemToEChartsDataPoint';
import type {PLOTTABLE_TIME_SERIES_VALUE_TYPES} from 'sentry/views/dashboards/widgets/common/settings';
import type {TimeSeriesValueUnit} from 'sentry/views/dashboards/widgets/common/types';

export type PlottableTimeSeriesValueType =
  (typeof PLOTTABLE_TIME_SERIES_VALUE_TYPES)[number];

/**
 * How trustworthy a plottable's data is.
 * - `full`: no data is extrapolated
 * - `high`: some data is extrapolated, but none of it is low confidence
 * - `mixed`: some data is low confidence
 * - `low`: all data is low confidence
 */
export type PlottableConfidence = 'full' | 'high' | 'mixed' | 'low';

/**
 * Information a plottable shares with the tooltip content of the other
 * plottables on the chart, for one timestamp. Like the baggage of table widget
 * field renderers, but plottables fill it in, see `Plottable.getBaggage`.
 */
export interface TooltipBaggage {
  /**
   * The top of a series' expected range, by plottable name. A row above it
   * shows how far above it is.
   */
  thresholds?: Record<string, number>;
}

/**
 * What `TimeSeriesWidgetVisualization` passes to a plottable's tooltip content
 */
export interface PlottableTooltipContext {
  /**
   * Every plottable's baggage at `timestamp`, merged
   */
  baggage: TooltipBaggage;
  /**
   * Formats a value in the unit the chart scaled values of that type to
   */
  formatValue: (
    value: number | typeof ECHARTS_MISSING_DATA_VALUE,
    type: PlottableTimeSeriesValueType
  ) => string;
  /**
   * Whether low-confidence values are marked
   */
  showConfidence: boolean;
  timestamp: number;
  utc: boolean;
}

/**
 * A `Plottable` is any object that can be converted to an ECharts `Series` and therefore plotted on an ECharts chart. This could be a data series, releases, samples, and other kinds of markers. `TimeSeriesWidgetVisualization` uses `Plottable` objects under the hood, to convert data coming into the component via props into ECharts series.
 */
export interface Plottable {
  /**
   * Confidence rating of the underlying data, accounting for extrapolation and low-confidence points.
   */
  confidence: PlottableConfidence;
  /**
   * Type of the underlying data
   */
  dataType: PlottableTimeSeriesValueType;
  /**
   * Unit of the underlying data
   */
  dataUnit: TimeSeriesValueUnit;
  /**
   * Start timestamp of the plottable, if applicable
   */
  end: number | null;
  /**
   * Whether this plottable has enough data to be visually represented.
   */
  isEmpty: boolean;
  /**
   * Label for this plottable, used in the legend and in tooltips.
   */
  label: string;
  /**
   * Name of the series. This is used under-the-hood in ECharts.
   */
  name: string;
  /**
   * Whether this plottable needs a color from a shared palette. For example, data series plottables share a palette which is created based on how many series will be plotted.
   */
  needsColor: boolean;
  /**
   * Start timestamp of the plottable, if applicable
   */
  start: number | null;
  /**
   *
   * @param plottingOptions Plotting options depend on the specific implementation of the interface.
   */
  toSeries(plottingOptions: unknown): SeriesOption[];
  /**
   * Content shown under the tooltip's rows. `TimeSeriesWidgetVisualization`
   * stacks and spaces out the content of every plottable, so this returns only
   * the content. Return `null` to show nothing.
   */
  extraTooltipContent?: (context: PlottableTooltipContext) => React.ReactNode;
  /**
   * Information to share with the other plottables' tooltip content at a
   * timestamp. See `TooltipBaggage`.
   */
  getBaggage?: (timestamp: number) => TooltipBaggage;
  /**
   * Optional callback to get access to the chart `ref`. Some Plottables implement this to allow dispatching events to the chart
   */
  handleChartRef?: (ref: ReactEchartsRef) => void;
  labelSuffix?: string;
  /**
   * `TimeSeriesWidgetVisualization` will call this function if the user clicks a point on a series that originated from this plottable.
   */
  onClick?: (dataIndex: number) => void;
  /**
   * `TimeSeriesWidgetVisualization` will call this function if the user moves the highlighting (via mouse, or imperatively) from one point to another point on a series that originated from this plottable.
   */
  onDownplay?: (dataIndex: number) => void;
  /**
   * `TimeSeriesWidgetVisualization` will call this function if the user highlights (via mouse, or imperatively) a point on a series that originated from this plottable.
   */
  onHighlight?: (dataIndex: number) => void;
  /**
   * The tooltip row for a point on one of this plottable's series, with the
   * series' name and value. A plottable without it has no rows in the tooltip.
   */
  tooltipLine?: (
    param: CallbackDataParams,
    context: PlottableTooltipContext
  ) => React.ReactNode;
}
