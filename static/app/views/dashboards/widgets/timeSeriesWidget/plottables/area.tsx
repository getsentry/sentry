import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';
import clamp from 'lodash/clamp';
import sortedIndexBy from 'lodash/sortedIndexBy';
import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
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
 * Where the next area up a stack starts on the Y axis at each timestamp, in the
 * plotted unit. ECharts stacks positive and negative values separately: a
 * positive value starts on the latest positive total under it, and a negative
 * value on the latest negative total. A zero value starts on the latest total
 * of either sign. Without a total, the area starts on the Y axis value closest
 * to zero
 */
export type YAxisOffsets = ReadonlyMap<number, StackTotals>;

type StackTotals = {latest?: number; negative?: number; positive?: number};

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
   * The offsets for the next area up the stack: `yAxisOffsets` with this
   * area's values stacked on. ECharts skips missing values when it stacks, and
   * a total of zero, so neither changes the offsets
   */
  addToYAxisOffsets(
    yAxisOffsets: YAxisOffsets,
    unit: ContinuousTimeSeriesPlottingOptions['unit']
  ): YAxisOffsets {
    const offsets = new Map(yAxisOffsets);

    for (const {timestamp, value} of scaleTimeSeriesData(this.timeSeries, unit).values) {
      if (value === null) {
        continue;
      }

      const totals = offsets.get(timestamp) ?? {};
      const total = value + (stackBase(totals, value) ?? 0);
      if (total !== 0) {
        offsets.set(timestamp, {
          ...totals,
          latest: total,
          [total > 0 ? 'positive' : 'negative']: total,
        });
      }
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
   * edges are interpolated there. ECharts leaves a gap in the area at each
   * missing value, so the stretches stop at gaps too
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, yAxisOffsets = new Map()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const runs: StackedSample[][] = [[]];
    for (const {timestamp, value} of scaleTimeSeriesData(this.timeSeries, unit).values) {
      if (value === null) {
        runs.push([]);
        continue;
      }

      const bottom = stackBase(yAxisOffsets.get(timestamp) ?? {}, value);
      runs.at(-1)?.push({timestamp, top: value + (bottom ?? 0), bottom});
    }

    // Sorted, and they don't overlap
    const ranges = this.lowConfidenceRanges;
    const stretches: Stretch[] = runs.flatMap(run => {
      const first = run.at(0)?.timestamp;
      const last = run.at(-1)?.timestamp;
      // ECharts draws no area for a lone data point between gaps
      if (!defined(first) || !defined(last) || first === last) {
        return [];
      }

      const runStretches: Stretch[] = [];
      for (
        let index = sortedLastIndexBy(ranges, {start: first, end: first}, 'end');
        index < ranges.length;
        index++
      ) {
        const range = ranges[index];
        if (!range || range.start >= last) {
          break;
        }

        runStretches.push({
          run,
          start: Math.max(range.start, first),
          end: Math.min(range.end, last),
        });
      }

      return runStretches;
    });

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const stretch = stretches[params.dataIndex];
      if (!stretch) {
        return null;
      }

      const {run, start, end} = stretch;
      const {y, height} = params.coordSys as CartesianCoordSys;

      // Where ECharts starts an area with nothing under it
      const zeroY = api.coord([start, 0])[1];
      const originY =
        defined(zeroY) && Number.isFinite(zeroY)
          ? clamp(zeroY, y, y + height)
          : y + height;

      const toVertex = ({timestamp, top, bottom}: StackedSample): Vertex => {
        const [vertexX = 0, topY = 0] = api.coord([timestamp, top]);
        return {
          x: vertexX,
          top: topY,
          bottom: defined(bottom) ? (api.coord([timestamp, bottom])[1] ?? 0) : originY,
        };
      };

      // ECharts draws straight lines between data points on screen, so the
      // ends are interpolated on screen too
      const vertexAt = (timestamp: number): Vertex => {
        const afterIndex = sortedIndexBy(run, {timestamp} as StackedSample, 'timestamp');
        const after = run[afterIndex];
        const before = run[afterIndex - 1];
        if (!after || !before || after.timestamp === timestamp) {
          return toVertex(after ?? before ?? {timestamp, top: 0});
        }

        const beforeVertex = toVertex(before);
        const afterVertex = toVertex(after);
        const along = (key: keyof Vertex) =>
          interpolateLinearly(
            [before.timestamp, beforeVertex[key]],
            [after.timestamp, afterVertex[key]],
            timestamp
          );

        return {x: along('x'), top: along('top'), bottom: along('bottom')};
      };

      const vertices = [
        vertexAt(start),
        ...run
          .slice(
            sortedLastIndexBy(run, {timestamp: start} as StackedSample, 'timestamp'),
            sortedIndexBy(run, {timestamp: end} as StackedSample, 'timestamp')
          )
          .map(toVertex),
        vertexAt(end),
      ];

      return {
        type: 'polygon',
        silent: true,
        // The fill's own `z2`, so the stripes draw right over their area's fill,
        // which comes just before them in series order, and under any area
        // drawn after it
        z2: AREA_FILL_Z2,
        shape: {
          points: [
            ...vertices.map(vertex => [vertex.x, vertex.top]),
            ...vertices.map(vertex => [vertex.x, vertex.bottom]).reverse(),
          ],
        },
        style: {
          // A decal only draws over a fill
          fill: 'transparent',
          decal: hatchLinesDecal(stripeColor),
        },
      };
    };

    return {
      // The area's own name, so hiding the area from the legend hides its stripes
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: stretches.map(({start, end}) => [start, end]),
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

/**
 * A data point with where it sits in the stack. Without a `bottom`, the area
 * starts on the Y axis value closest to zero
 */
type StackedSample = {timestamp: number; top: number; bottom?: number};

/**
 * A low confidence stretch, within one run of data points without gaps
 */
type Stretch = {end: number; run: StackedSample[]; start: number};

/**
 * A point on both edges of a stripes polygon, in pixels
 */
type Vertex = {bottom: number; top: number; x: number};

/**
 * Where a value starts in the stack, given the totals under it. Mirrors how
 * ECharts stacks with its default `stackStrategy`, `'samesign'`
 */
function stackBase(totals: StackTotals, value: number): number | undefined {
  if (value > 0) {
    return totals.positive;
  }

  if (value < 0) {
    return totals.negative;
  }

  return totals.latest;
}

/**
 * ECharts draws line series, areas included, at this `z`. The stripes share it,
 * so their `z2` can place them between an area's fill and its line
 */
const LINE_SERIES_Z = 3;

/**
 * ECharts draws an area's fill at this `z2`, and its line at 10
 */
const AREA_FILL_Z2 = 0;
