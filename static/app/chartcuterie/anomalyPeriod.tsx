import type {GridComponentOption, LineSeriesOption} from 'echarts';

import {MarkArea} from 'sentry/components/charts/components/markArea';
import {markLine} from 'sentry/components/charts/components/markLine';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';

const GRID_TOP_CLEAR_OF_LEGEND = 30;

export interface AnomalyPeriod {
  end: number;
  start: number;
}

export function makeAnomalyPeriodGrid(grid: GridComponentOption): GridComponentOption {
  // The top of the grid needs extra padding or any potential shading would intersect with the legend
  return {...grid, top: GRID_TOP_CLEAR_OF_LEGEND};
}

export function makeAnomalyPeriodMarkers(
  anomalyPeriod: AnomalyPeriod,
  lineColor: string
): Pick<LineSeriesOption, 'markArea' | 'markLine'> {
  const startMilliseconds = anomalyPeriod.start * 1000;

  const endMilliseconds = anomalyPeriod.end * 1000;

  return {
    markArea: MarkArea({
      silent: true,
      itemStyle: {color: ANOMALY_AREA_COLOR, opacity: ANOMALY_AREA_OPACITY},
      data: [[{xAxis: startMilliseconds}, {xAxis: endMilliseconds}]],
    }),
    markLine: markLine({
      silent: true,
      label: {show: false},
      lineStyle: {color: lineColor, type: 'solid', width: 1},
      data: [{xAxis: startMilliseconds}, {xAxis: endMilliseconds}],
    }),
  };
}
