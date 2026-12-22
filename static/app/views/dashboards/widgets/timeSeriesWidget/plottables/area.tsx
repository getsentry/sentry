import type {CustomSeriesOption, LineSeriesOption} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {defined} from 'sentry/utils/defined';
import {scaleTimeSeriesData} from 'sentry/utils/timeSeries/scaleTimeSeriesData';
import {segmentTimeSeriesByDisplayStyle} from 'sentry/utils/timeSeries/segmentTimeSeriesByDisplayStyle';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {
  LINE_SERIES_Z,
  LOW_CONFIDENCE_OPACITY,
} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';
import {hatchLinesDecal} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/hatchLinesDecal';
import {markLineColor} from 'sentry/views/dashboards/widgets/timeSeriesWidget/visualTreatments/markLineColor';

import {
  ContinuousTimeSeries,
  DEFAULT_SEGMENT_BY,
  type ContinuousTimeSeriesPlottingOptions,
} from './continuousTimeSeries';
import type {Plottable} from './plottable';
import {timeRangeToCoordinates} from './timeRangeToCoordinates';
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
   * Stripes over the area's low confidence time ranges. They're a series of
   * their own, so the area stays a single line series instead of splitting into
   * segments. The stripes have to match the area ECharts draws, so they cover
   * the area's band of the stack (see `YAxisOffsets`)
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, yAxisOffsets = new YAxisOffsets()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const {timeRanges} = this.lowConfidenceLineTimeline(unit);

    const placeInStack = ({timestamp, value}: TimeSeriesItem) =>
      defined(value) ? yAxisOffsets.place(timestamp, value) : undefined;

    return {
      // The area's own name, so hiding it from the legend hides its stripes
      name: this.name,
      type: 'custom',
      yAxisIndex: yAxisPosition === 'left' ? 0 : 1,
      data: timeRanges.map(({start, end}) => [start, end]),
      // Mapping only `x` keeps the timestamps out of the Y axis extent
      encode: {x: [0, 1]},
      renderItem: (params, api) => {
        // ECharts calls this for each item of `data`, but passes its index
        // rather than the item, and `api.value` only reads numbers from it
        const timeRange = timeRanges[params.dataIndex];
        if (!timeRange) {
          return null;
        }

        const coordSys = params.coordSys as CartesianCoordSys;
        const top = timeRangeToCoordinates(
          timeRange,
          item => placeInStack(item)?.top,
          api,
          coordSys
        );
        const bottom = timeRangeToCoordinates(
          timeRange,
          item => placeInStack(item)?.bottom,
          api,
          coordSys
        );

        return {
          type: 'polygon',
          silent: true,
          // The fill's own `z2`, so the stripes draw right over their area's
          // fill, which comes just before them in series order, and under any
          // area drawn after it
          z2: AREA_FILL_Z2,
          // Along the top of the band, then back along the bottom
          shape: {points: [...top, ...bottom.reverse()]},
          style: {
            // A decal only draws over a fill
            fill: 'transparent',
            decal: hatchLinesDecal(stripeColor),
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

/**
 * ECharts draws an area's fill at this `z2`, and its line at 10
 */
const AREA_FILL_Z2 = 0;
