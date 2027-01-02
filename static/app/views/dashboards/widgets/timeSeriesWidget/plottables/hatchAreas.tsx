import type {CustomSeriesOption, CustomSeriesRenderItem} from 'echarts';

import type {Theme} from '@sentry/scraps/theme';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {DataTimeline, type TimeRange} from 'sentry/utils/timeSeries/dataTimeline';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/hatchLinesDecal';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
} from './plottable';

type HatchAreasConfig = {
  /**
   * Color of the lines. Use a muted graphics color, so the lines mark empty
   * space without competing with the data
   */
  color: string;
  /**
   * Type of the Y axis to draw against. The areas don't read Y values, but the
   * chart puts every plottable on an axis by its type, so this should match an
   * axis the chart already has
   */
  dataType: PlottableTimeSeriesValueType;
  /**
   * Color between the lines. Use a subtle background color, so the columns
   * stand apart from the rest of the plot without competing with the data
   */
  fillColor: string;
  /**
   * Identifies the plottable. It becomes the ECharts series ID and name, so it
   * must be unique among the chart's plottables
   */
  name: string;
};

type HatchAreasPlottingOptions = {
  /**
   * Areas are trimmed to these bounds. The X axis grows to fit any series that
   * runs past the plotted data, so pass the data's first and last timestamps
   */
  bounds?: TimeRange;
};

/**
 * Colors of the columns that mark low confidence data. Muted graphics stand
 * out over the dark theme's column, so the column there sits a step lighter
 * and the lines a step above it
 */
export function lowConfidenceAreaColors(
  theme: Theme
): Pick<HatchAreasConfig, 'color' | 'fillColor'> {
  return theme.type === 'dark'
    ? {
        color: theme.tokens.background.primary,
        fillColor: theme.tokens.background.secondary,
      }
    : {
        color: theme.tokens.graphics.neutral.muted,
        fillColor: theme.tokens.background.tertiary,
      };
}

/**
 * Hatched columns that span the full height of the plot over time ranges,
 * drawn under the data and the grid lines. They mark the time ranges even
 * where the data draws nothing, such as zero-value buckets, hairline bars, or
 * the space around a line, with thin diagonal lines over a light fill.
 *
 * Unlike time series plottables, it has no data of its own, so it never takes
 * up a Y axis, a legend item, or a tooltip row.
 */
export class HatchAreas implements Plottable {
  timeline: DataTimeline<unknown>;
  config: Readonly<HatchAreasConfig>;

  // Required by `Plottable`. The areas have no data, so none of it is extrapolated
  confidence: PlottableConfidence = 'full';
  dataUnit = null;
  needsColor = false;

  constructor(timeline: DataTimeline<unknown>, config: HatchAreasConfig) {
    this.timeline = timeline;
    this.config = config;
  }

  /**
   * Hatch areas over the time that any of `plottables` has low confidence data
   */
  static fromPlottables(
    plottables: ReadonlyArray<{lowConfidenceTimeline: DataTimeline<unknown>}>,
    config: HatchAreasConfig
  ): HatchAreas {
    return new HatchAreas(
      DataTimeline.union(plottables.map(plottable => plottable.lowConfidenceTimeline)),
      config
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
    return this.timeline.isEmpty;
  }

  get start(): number | null {
    return this.timeline.start;
  }

  get end(): number | null {
    return this.timeline.end;
  }

  toSeries({bounds}: HatchAreasPlottingOptions = {}): CustomSeriesOption[] {
    const timeline = bounds ? this.timeline.trim(bounds) : this.timeline;

    return [
      {
        id: this.name,
        name: this.name,
        type: 'custom',
        data: timeline.timeRanges.map(({start, end}) => [start, end]),
        // Mapping only `x` keeps the timestamps out of the Y axis extent
        encode: {x: [0, 1]},
        renderItem: this.renderItem,
        // Below the grid lines (0), so they stay visible over the columns
        z: -1,
        // `renderItem` clips the columns itself, so they can rise above the plot
        clip: false,
        silent: true,
        animation: false,
        legendHoverLink: false,
        tooltip: {show: false},
      },
    ];
  }

  // A custom series rather than a `markArea`, because only custom series render
  // a `decal`, which ECharts redraws at the device pixel ratio so the lines stay
  // crisp
  private renderItem: CustomSeriesRenderItem = (params, api) => {
    const [left] = api.coord([api.value(0), 0]);
    const [right] = api.coord([api.value(1), 0]);
    if (!defined(left) || !defined(right)) {
      return null;
    }

    const {x, y, width, height} = params.coordSys as CartesianCoordSys;
    const start = Math.max(left, x);
    const end = Math.min(right, x + width);
    if (start >= end) {
      return null;
    }

    return {
      type: 'rect',
      silent: true,
      shape: {
        x: start,
        y: y - OVERHANG_TOP,
        width: end - start,
        height: height + OVERHANG_TOP,
      },
      style: {fill: this.config.fillColor, decal: hatchLinesDecal(this.config.color)},
    };
  };
}

/**
 * How far the columns rise above the plot, into the chart's top padding. An
 * opaque area that reaches the top of the Y axis covers the whole column, so
 * the overhang keeps a sliver of it visible
 */
const OVERHANG_TOP = 8;
