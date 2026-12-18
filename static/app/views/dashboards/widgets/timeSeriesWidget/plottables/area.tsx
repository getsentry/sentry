import type {
  CustomSeriesOption,
  CustomSeriesRenderItem,
  CustomSeriesRenderItemAPI,
  LineSeriesOption,
} from 'echarts';
import clamp from 'lodash/clamp';
import sortedIndexBy from 'lodash/sortedIndexBy';
import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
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
import {YAxisOffsets} from './yAxisOffsets';

type AreaPlottingOptions = ContinuousTimeSeriesPlottingOptions & {
  /**
   * The areas already stacked under this one on its Y axis. ECharts stacks the
   * area itself, but not its low confidence stripes, which are a custom series,
   * so the stripes use these offsets to find the area's edges
   */
  yAxisOffsets?: YAxisOffsets;
};

export class Area extends ContinuousTimeSeries implements Plottable {
  /**
   * `yAxisOffsets` with this area stacked on top, for the next area up
   */
  addToYAxisOffsets(
    yAxisOffsets: YAxisOffsets,
    unit: ContinuousTimeSeriesPlottingOptions['unit']
  ): YAxisOffsets {
    return yAxisOffsets.stack(scaleTimeSeriesData(this.timeSeries, unit).values);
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
   * A custom series that draws a striped polygon over each low confidence
   * stretch of the area. Drawing the stripes separately keeps the area itself
   * a single line series, instead of splitting it into segments.
   *
   * The polygons have to match the area ECharts draws, so they follow its
   * edges: the top of the areas stacked under it, and that plus its values
   * (see `YAxisOffsets`). A stretch spans half a bucket either side of its low
   * confidence data points, so its ends usually fall between two data points
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, yAxisOffsets = new YAxisOffsets()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const stretches = findStretches(
      splitAtGaps(scaleTimeSeriesData(this.timeSeries, unit).values, yAxisOffsets),
      this.lowConfidenceRanges
    );

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const stretch = stretches[params.dataIndex];
      if (!stretch) {
        return null;
      }

      return {
        type: 'polygon',
        silent: true,
        // The fill's own `z2`, so the stripes draw right over their area's fill,
        // which comes just before them in series order, and under any area
        // drawn after it
        z2: AREA_FILL_Z2,
        shape: {
          points: stretchOutline(stretch, api, params.coordSys as CartesianCoordSys),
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
 * A data point, with where it sits in the stack. Without a `bottom`, it sits
 * on the Y axis value closest to zero
 */
type StackedPoint = {timestamp: number; top: number; bottom?: number};

/**
 * A low confidence stretch, clipped to one run of consecutive data points
 */
type Stretch = {end: number; run: StackedPoint[]; start: number};

/**
 * Splits the area into runs of consecutive data points, and places each
 * point in the stack. ECharts leaves a gap in the area at a missing value, so
 * the stripes can't cross one
 */
function splitAtGaps(
  items: ReadonlyArray<{timestamp: number; value: number | null}>,
  yAxisOffsets: YAxisOffsets
): StackedPoint[][] {
  const runs: StackedPoint[][] = [[]];

  for (const {timestamp, value} of items) {
    if (value === null) {
      runs.push([]);
    } else {
      runs.at(-1)?.push({timestamp, ...yAxisOffsets.place(timestamp, value)});
    }
  }

  return runs;
}

/**
 * Clips the low confidence ranges to each run of data points. A lone data
 * point between two gaps gets no stretch, since ECharts draws no area for it.
 * `ranges` are sorted and don't overlap, so each run only looks at the ranges
 * that reach it
 */
function findStretches(runs: StackedPoint[][], ranges: readonly TimeRange[]): Stretch[] {
  return runs.flatMap(run => {
    const first = run.at(0)?.timestamp;
    const last = run.at(-1)?.timestamp;
    if (!defined(first) || !defined(last) || first === last) {
      return [];
    }

    const stretches: Stretch[] = [];
    const firstRangeIndex = sortedLastIndexBy(ranges, {start: first, end: first}, 'end');
    for (const range of ranges.slice(firstRangeIndex)) {
      if (range.start >= last) {
        break;
      }

      stretches.push({
        run,
        start: Math.max(range.start, first),
        end: Math.min(range.end, last),
      });
    }

    return stretches;
  });
}

/**
 * The stretch's outline in pixels: along the area's top edge from `start` to
 * `end`, then back along its bottom edge. ECharts draws straight lines between
 * data points on screen, so the ends are interpolated in pixels, between the
 * data points on either side
 */
function stretchOutline(
  {run, start, end}: Stretch,
  api: CustomSeriesRenderItemAPI,
  {y, height}: CartesianCoordSys
): number[][] {
  // Where ECharts starts an area with nothing under it: zero, or the edge of
  // the plot closest to zero when the Y axis doesn't reach it
  const zeroY = api.coord([start, 0])[1];
  const originY =
    defined(zeroY) && Number.isFinite(zeroY) ? clamp(zeroY, y, y + height) : y + height;

  const toPixels = ({timestamp, top, bottom}: StackedPoint): Vertex => {
    const [x = 0, topY = 0] = api.coord([timestamp, top]);
    const bottomY = defined(bottom) ? (api.coord([timestamp, bottom])[1] ?? 0) : originY;
    return {x, top: topY, bottom: bottomY};
  };

  const vertexAt = (timestamp: number): Vertex => {
    const afterIndex = sortedIndexBy(run, {timestamp} as StackedPoint, 'timestamp');
    const after = run[afterIndex];
    const before = run[afterIndex - 1];
    if (!after || !before || after.timestamp === timestamp) {
      return toPixels(after ?? before ?? {timestamp, top: 0});
    }

    const beforeVertex = toPixels(before);
    const afterVertex = toPixels(after);
    const interpolate = (key: keyof Vertex) =>
      interpolateLinearly(
        [before.timestamp, beforeVertex[key]],
        [after.timestamp, afterVertex[key]],
        timestamp
      );

    return {x: interpolate('x'), top: interpolate('top'), bottom: interpolate('bottom')};
  };

  const pointsInside = run.slice(
    sortedLastIndexBy(run, {timestamp: start} as StackedPoint, 'timestamp'),
    sortedIndexBy(run, {timestamp: end} as StackedPoint, 'timestamp')
  );
  const vertices = [vertexAt(start), ...pointsInside.map(toPixels), vertexAt(end)];

  return [
    ...vertices.map(vertex => [vertex.x, vertex.top]),
    ...vertices.map(vertex => [vertex.x, vertex.bottom]).reverse(),
  ];
}

/**
 * A point on both edges of a stretch's outline, in pixels
 */
type Vertex = {bottom: number; top: number; x: number};

/**
 * ECharts draws line series, areas included, at this `z`. The stripes share it,
 * so their `z2` can place them between an area's fill and its line
 */
const LINE_SERIES_Z = 3;

/**
 * ECharts draws an area's fill at this `z2`, and its line at 10
 */
const AREA_FILL_Z2 = 0;
