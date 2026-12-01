import type {
  CustomSeriesOption,
  CustomSeriesRenderItem,
  CustomSeriesRenderItemAPI,
  CustomSeriesRenderItemParams,
} from 'echarts';

import {
  BAND_Z,
  HATCH_Z2,
  type CartesianCoordSys,
} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {
  Plottable,
  PlottableConfidence,
  PlottableTimeSeriesValueType,
} from './plottable';

type HatchAreasConfig = {
  /**
   * Color of the stripes. Use the chart's background color, so the stripes
   * vanish over empty space and only lighten the data under them
   */
  color: string;
  /**
   * Type of the Y axis to draw against. The areas don't read Y values, but the
   * chart puts every plottable on an axis by its type, so this should match an
   * axis the chart already has
   */
  dataType: PlottableTimeSeriesValueType;
  /**
   * Identifies the plottable. It becomes the ECharts series ID and name, so it
   * must be unique among the chart's plottables
   */
  name: string;
  /**
   * Color of the lines between the stripes under the data. Use a faint
   * translucent color, so empty space in an area reads as hatched
   */
  underlayColor: string;
};

type HatchAreasPlottingOptions = {
  /**
   * Areas are clipped to these bounds. The X axis grows to fit any series that
   * runs past the plotted data, so pass the data's first and last timestamps
   */
  bounds?: TimeRange;
};

/**
 * Hatched areas that span the full height of the plot over stretches of time,
 * in two layers. Over the data, stripes blend with the overlay blend mode,
 * which lightens the data under them without washing out its hue, and leaves
 * empty space unchanged. Under the data, faint lines fill the gaps between
 * those stripes, so empty space, such as zero-value buckets or the space around
 * a line, reads as hatched too. Canvas patterns are anchored to the chart's
 * origin, so both layers' stripes line up across areas, bars, and gaps without
 * any offsets.
 *
 * Unlike time series plottables, it has no data of its own, so it never takes
 * up a Y axis, a legend item, or a tooltip row.
 */
export class HatchAreas implements Plottable {
  ranges: readonly TimeRange[];
  config: Readonly<HatchAreasConfig>;

  // Required by `Plottable`. The areas have no data, so none of it is extrapolated
  confidence: PlottableConfidence = 'full';
  dataUnit = null;
  needsColor = false;

  /**
   * @param ranges Sorted ranges that don't overlap, such as the output of `mergeTimeRanges`
   */
  constructor(ranges: readonly TimeRange[], config: HatchAreasConfig) {
    this.ranges = ranges;
    this.config = config;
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
    return this.ranges.length === 0;
  }

  get start(): number | null {
    return this.ranges.at(0)?.start ?? null;
  }

  get end(): number | null {
    return this.ranges.at(-1)?.end ?? null;
  }

  toSeries({bounds}: HatchAreasPlottingOptions = {}): CustomSeriesOption[] {
    const ranges = bounds
      ? this.ranges
          .map(({start, end}) => ({
            start: Math.max(start, bounds.start),
            end: Math.min(end, bounds.end),
          }))
          .filter(({start, end}) => start < end)
      : this.ranges;

    const series = {
      type: 'custom',
      data: ranges.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      clip: true,
      silent: true,
      animation: false,
      legendHoverLink: false,
      tooltip: {show: false},
    } satisfies CustomSeriesOption;

    return [
      {
        ...series,
        id: `${this.name}${UNDERLAY_SUFFIX}`,
        name: `${this.name}${UNDERLAY_SUFFIX}`,
        renderItem: this.renderUnderlay,
        // Below bar (2), line, and area (3) series, so its lines only show
        // where they draw nothing
        z: 1,
      },
      {
        ...series,
        id: this.name,
        name: this.name,
        renderItem: this.renderOverlay,
        // ECharts overwrites the `blend` style of every element with the
        // series' blend mode, so it can't be set on the elements themselves
        blendMode: 'overlay',
        // Line and area series default to 3, and each element sets a `z2`
        // that puts the hatch over them
        z: BAND_Z - 1,
      },
    ];
  }

  // Lines only in the overlay's gaps, rather than background-colored stripes
  // over a fill, so the grid lines under them stay visible. The zero-length
  // first dash shifts the lines into those gaps
  private renderUnderlay: CustomSeriesRenderItem = (params, api) =>
    renderStripes(params, api, {
      color: this.config.underlayColor,
      dashArrayY: [0, STRIPE_WIDTH, STRIPE_GAP, 0],
    });

  private renderOverlay: CustomSeriesRenderItem = (params, api) =>
    renderStripes(params, api, {
      color: this.config.color,
      dashArrayY: [STRIPE_WIDTH, STRIPE_GAP],
      opacity: STRIPE_OPACITY,
      z2: HATCH_Z2,
    });
}

// A custom series rather than a `markArea`, because only custom series render
// a `decal`, which ECharts redraws at the device pixel ratio so the stripes
// stay crisp
function renderStripes(
  params: CustomSeriesRenderItemParams,
  api: CustomSeriesRenderItemAPI,
  {
    color,
    dashArrayY,
    opacity = 1,
    z2 = 0,
  }: {color: string; dashArrayY: number[]; opacity?: number; z2?: number}
) {
  const [left] = api.coord([api.value(0), 0]);
  const [right] = api.coord([api.value(1), 0]);
  if (!defined(left) || !defined(right)) {
    return null;
  }

  const {y, height} = params.coordSys as CartesianCoordSys;

  return {
    type: 'rect' as const,
    silent: true,
    z2,
    shape: {x: left, y, width: right - left, height},
    style: {
      // A decal only draws over a fill
      fill: 'transparent',
      opacity,
      decal: {
        symbol: 'rect',
        symbolSize: 1,
        dashArrayX: [1, 0],
        dashArrayY,
        rotation: STRIPE_ROTATION,
        color,
      },
    },
  };
}

const UNDERLAY_SUFFIX = '__underlay';
const STRIPE_WIDTH = 6;
const STRIPE_GAP = 2;
const STRIPE_ROTATION = -Math.PI / 6;
const STRIPE_OPACITY = 0.46;
