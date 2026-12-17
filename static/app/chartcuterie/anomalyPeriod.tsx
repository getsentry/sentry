import type {LineSeriesOption} from 'echarts';

import {MarkArea} from 'sentry/components/charts/components/markArea';
import {markLine} from 'sentry/components/charts/components/markLine';
import {
  ANOMALY_AREA_COLOR,
  ANOMALY_AREA_OPACITY,
} from 'sentry/utils/timeSeries/anomalyDetection/anomalyStyles';

export interface AnomalyPeriod {
  end: number;
  start: number;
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
