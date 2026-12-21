import type {CustomSeriesOption, CustomSeriesRenderItem, LineSeriesOption} from 'echarts';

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
import {linePoints} from './linePoints';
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
   * A custom series that draws a striped polygon over each low confidence time
   * range of the area. Drawing the stripes separately keeps the area itself a
   * single line series, instead of splitting it into segments.
   *
   * The polygons have to match the area ECharts draws, so they follow its
   * edges: the top of the areas stacked under it, and that plus its values
   * (see `YAxisOffsets`)
   */
  private lowConfidenceStripesSeries(
    {unit, yAxisPosition, yAxisOffsets = new YAxisOffsets()}: AreaPlottingOptions,
    stripeColor: string
  ): CustomSeriesOption {
    const lines = this.lowConfidenceLines(scaleTimeSeriesData(this.timeSeries, unit));
    const place = ({timestamp, value}: TimeSeriesItem) =>
      defined(value) ? yAxisOffsets.place(timestamp, value) : undefined;

    const renderItem: CustomSeriesRenderItem = (params, api) => {
      const line = lines[params.dataIndex];
      if (!line) {
        return null;
      }

      const coordSys = params.coordSys as CartesianCoordSys;
      const top = linePoints(
        line.timeSeries,
        line.timeRange,
        item => place(item)?.top,
        api,
        coordSys
      );
      const bottom = linePoints(
        line.timeSeries,
        line.timeRange,
        item => place(item)?.bottom,
        api,
        coordSys
      );

      return {
        type: 'polygon',
        silent: true,
        // The fill's own `z2`, so the stripes draw right over their area's fill,
        // which comes just before them in series order, and under any area
        // drawn after it
        z2: AREA_FILL_Z2,
        shape: {
          // Along the area's top edge from the time range's start to its end,
          // then back along its bottom edge
          points: [...top, ...bottom.reverse()],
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
      data: lines.map(({timeRange}) => [timeRange.start, timeRange.end]),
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
 * ECharts draws an area's fill at this `z2`, and its line at 10
 */
const AREA_FILL_Z2 = 0;
