import type {CustomSeriesOption, LineSeriesOption} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {
  segmentTimeSeriesByDisplayStyle,
  type TimeSeriesDisplayStyle,
} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {
  LINE_SERIES_Z,
  LOW_CONFIDENCE_OPACITY,
} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';

type LinePlottingOptions = ContinuousTimeSeriesPlottingOptions & {
  /**
   * Highlights the line's low confidence time ranges, drawing them thicker than
   * the rest of it, and in a contrasting shade of its color
   */
  lowConfidenceHighlights?: boolean;
};

export class Line extends ContinuousTimeSeries implements Plottable {
  toSeries(
    plottingOptions: LinePlottingOptions
  ): Array<LineSeriesOption | CustomSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;

    const color = plottingOptions.color ?? config.color ?? undefined;
    const highlightLowConfidence = plottingOptions.lowConfidenceHighlights && color;

    const commonOptions: LineSeriesOption = {
      name: this.name,
      color,
      animation: false,
      yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
      // Emphasis looks the same as normal, but it lifts the line over its low
      // confidence highlights, which then disappear on hover
      ...(highlightLowConfidence && {emphasis: {disabled: true}}),
    };

    const segments = segmentTimeSeriesByDisplayStyle(this.timeSeries, {segmentBy});

    const plottableSeries: Array<LineSeriesOption | CustomSeriesOption> = segments.map(
      ([timeSeries, style]) =>
        createLineSeries({
          ...commonOptions,
          ...STYLE_OPTIONS[style],
          data: scaleTimeSeriesData(timeSeries, plottingOptions.unit).values.map(item =>
            this.toDataPoint(item, segmentBy)
          ),
        })
    );

    if (highlightLowConfidence) {
      plottableSeries.push(
        this.lowConfidenceHighlightsSeries(plottingOptions, markLineColor(color))
      );
    }

    return plottableSeries;
  }

  /**
   * Highlights over the line's low confidence buckets. They're a series of
   * their own, so the line stays a single series instead of splitting into
   * segments. Each highlight is the line itself, drawn again over the buckets,
   * thicker and in `highlightColor`, and clipped to them
   */
  private lowConfidenceHighlightsSeries(
    {bounds, unit, yAxisPosition}: LinePlottingOptions,
    highlightColor: string
  ): CustomSeriesOption {
    const {
      values,
      meta: {interval},
    } = this.scaleToUnit(unit);
    const itemsWithValue = values.filter(
      (item): item is TimeSeriesItem & {value: number} => item.value !== null
    );
    const timeline = bounds
      ? this.lowConfidenceTimeline.trim(bounds)
      : this.lowConfidenceTimeline;

    return {
      // The line's own name, so hiding it from the legend hides its highlights
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: timeline.timeRanges.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem: (params, api) => {
        const start = Number(api.value(0));
        const end = Number(api.value(1));

        // The line has a slope inside the low confidence buckets that depends on
        // the items just outside them, so include one more bucket on each side.
        // `clipPath` hides the part that's drawn outside
        const items = itemsWithValue.filter(
          ({timestamp}) => timestamp >= start - interval && timestamp <= end + interval
        );
        if (items.length < 2) {
          // An item with a gap on both sides draws no line to highlight
          return null;
        }

        const {y, height} = params.coordSys as CartesianCoordSys;
        const [left = 0] = api.coord([start, 0]);
        const [right = 0] = api.coord([end, 0]);

        return {
          type: 'polyline',
          silent: true,
          // Over the line, which ECharts draws at `z2` 10
          z2: LOW_CONFIDENCE_HIGHLIGHT_Z2,
          shape: {
            points: items.map(({timestamp, value}) => api.coord([timestamp, value])),
          },
          clipPath: {type: 'rect', shape: {x: left, y, width: right - left, height}},
          style: {
            fill: 'none',
            stroke: highlightColor,
            lineWidth: LOW_CONFIDENCE_LINE_WIDTH,
            lineJoin: 'round',
          },
        };
      },
      z: LINE_SERIES_Z,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
  }
}

const STYLE_OPTIONS: Record<TimeSeriesDisplayStyle, Partial<LineSeriesOption>> = {
  normal: {},
  lowConfidence: {lineStyle: {opacity: LOW_CONFIDENCE_OPACITY}},
  incomplete: {lineStyle: {type: 'dotted'}, silent: true},
};

/**
 * Wider than ECharts' default line width of 2, so the highlights stand out by
 * their width as well as their color
 */
const LOW_CONFIDENCE_LINE_WIDTH = 2.5;

const LOW_CONFIDENCE_HIGHLIGHT_Z2 = 11;
