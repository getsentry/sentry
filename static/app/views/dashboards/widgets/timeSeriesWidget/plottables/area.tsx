import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {segmentTimeSeriesByDisplayStyle} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import {LOW_CONFIDENCE_OPACITY} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/hatchLinesDecal';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';

/**
 * How far up the Y axis something starts at each timestamp, in the plotted unit
 */
export type YAxisOffsets = ReadonlyMap<number, number>;

type AreaPlottingOptions = ContinuousTimeSeriesPlottingOptions & {
  /**
   * Where the area starts on the Y axis: the top of the areas stacked under it.
   * ECharts stacks the area itself, but not its low confidence stripes, which
   * are a custom series, so the stripes use these offsets to find the area's
   * bottom edge
   */
  yAxisOffsets?: YAxisOffsets;
};

export class Area extends ContinuousTimeSeries implements Plottable {
  /**
   * The offsets for the next area up the stack: `yAxisOffsets` plus this area's
   * values. Matches how ECharts stacks areas: by timestamp, with missing values
   * as zero
   */
  addToYAxisOffsets(
    yAxisOffsets: YAxisOffsets,
    unit: ContinuousTimeSeriesPlottingOptions['unit']
  ): YAxisOffsets {
    const offsets = new Map(yAxisOffsets);

    for (const {timestamp, value} of scaleTimeSeriesData(this.timeSeries, unit).values) {
      offsets.set(timestamp, (offsets.get(timestamp) ?? 0) + (value ?? 0));
    }

    return offsets;
  }

  toSeries(
    plottingOptions: AreaPlottingOptions
  ): Array<LineSeriesOption | CustomSeriesOption> {
    const {config = {}} = this;
    const segmentBy = plottingOptions.segmentBy ?? DEFAULT_SEGMENT_BY;

    const color = plottingOptions.color ?? config.color ?? undefined;

    const plottableSeries: Array<LineSeriesOption | CustomSeriesOption> = [];

    const commonOptions = {
      name: this.name,
      color,
      animation: false,
      yAxisIndex: plottingOptions.yAxisPosition === 'left' ? 0 : 1,
      // Emphasis looks the same as normal, but it lifts the area's fill over the
      // low confidence stripes, which then disappear on hover
      emphasis: {disabled: true},
    };

    // ECharts groups stacks by name, even when series use different Y axes.
    const stackPrefix = plottingOptions.yAxisPosition;

    const segments = segmentTimeSeriesByDisplayStyle(this.timeSeries, {segmentBy});

    segments.forEach(([timeSeries, style], index) => {
      const data = scaleTimeSeriesData(timeSeries, plottingOptions.unit).values.map(
        item => this.toDataPoint(item, segmentBy)
      );

      if (style === 'incomplete') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `incomplete-${stackPrefix}-${index}`,
            data,
            lineStyle: {type: 'dotted'},
            areaStyle: {color, opacity: 0.8},
            silent: true,
          })
        );
      }

      if (style === 'lowConfidence') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `lowConfidence-${stackPrefix}-${index}`,
            data,
            lineStyle: {opacity: LOW_CONFIDENCE_OPACITY},
            areaStyle: {color, opacity: LOW_CONFIDENCE_OPACITY},
          })
        );
      }

      if (style === 'normal') {
        plottableSeries.push(
          createLineSeries({
            ...commonOptions,
            stack: `complete-${stackPrefix}-${index}`,
            areaStyle: {color, opacity: 1},
            data,
          })
        );
      }
    });

    const {lowConfidenceStripes} = plottingOptions;
    if (lowConfidenceStripes && color) {
      plottableSeries.push(
        this.lowConfidenceStripesSeries(plottingOptions, markLineColor(color))
      );
    }

    return plottableSeries;
  }

  /**
   * A custom series that draws one striped polygon per low confidence stretch,
   * between the area's bottom edge (`yAxisOffsets`) and its top edge (the
   * offsets plus the area's values). Drawing the stripes separately keeps the
   * area itself a single line series, instead of splitting it into segments.
   * A stretch spans half a bucket either side of its low confidence data
   * points, so its ends usually fall between two data points, and the polygon's
   * edges are interpolated there
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, yAxisOffsets = new Map()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const points = scaleTimeSeriesData(this.timeSeries, unit).values.filter(
      item => item.value !== null
    );
    const timestamps = points.map(item => item.timestamp);
    const bottoms: Point[] = points.map(({timestamp}) => [
      timestamp,
      yAxisOffsets.get(timestamp) ?? 0,
    ]);
    const tops: Point[] = points.map(({timestamp, value}) => [
      timestamp,
      (yAxisOffsets.get(timestamp) ?? 0) + (value ?? 0),
    ]);

    const first = timestamps.at(0);
    const last = timestamps.at(-1);
    const ranges: TimeRange[] =
      defined(first) && defined(last)
        ? this.lowConfidenceRanges
            .map(({start, end}) => ({
              start: Math.max(start, first),
              end: Math.min(end, last),
            }))
            .filter(({start, end}) => start < end)
        : [];

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const range = ranges[params.dataIndex];
      if (!range) {
        return null;
      }

      const edges = [
        range.start,
        ...timestamps.filter(
          timestamp => timestamp > range.start && timestamp < range.end
        ),
        range.end,
      ];

      const topEdge = edges.map(x => api.coord([x, edgeY(tops, x)]));
      const bottomEdge = edges.map(x => api.coord([x, edgeY(bottoms, x)])).reverse();

      return {
        type: 'polygon',
        silent: true,
        z2: STRIPES_Z2,
        shape: {points: [...topEdge, ...bottomEdge]},
        style: {
          // A decal only draws over a fill
          fill: 'transparent',
          decal: hatchLinesDecal(stripeColor),
        },
      };
    };

    return {
      id: `${this.name}${LOW_CONFIDENCE_STRIPES_SUFFIX}`,
      // The area's own name, so hiding the area from the legend hides its stripes
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: ranges.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem,
      z: LINE_SERIES_Z,
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    };
  }
}

type Point = [x: number, y: number];

/**
 * ECharts draws line series, areas included, at this `z`. The stripes share it,
 * so their `z2` can place them between an area's fill and its line
 */
const LINE_SERIES_Z = 3;

/**
 * Over an area's fill (`z2` 0) and under its line (`z2` 10)
 */
const STRIPES_Z2 = 5;

/**
 * The `y` at `x` on the edge through `points`, which are sorted by `x`. The
 * stripes' ends usually fall between two data points
 */
function edgeY(points: Point[], x: number): number {
  const afterIndex = points.findIndex(([pointX]) => pointX >= x);
  const after = points[afterIndex];
  if (!after) {
    return points.at(-1)?.[1] ?? 0;
  }

  return interpolateLinearly(points[afterIndex - 1] ?? after, after, x);
}

const LOW_CONFIDENCE_STRIPES_SUFFIX = '__low_confidence_stripes';
