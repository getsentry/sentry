import type {Series} from 'sentry/types/echarts';
import type {GroupOpenPeriod} from 'sentry/types/group';
import type {SessionApiResponse} from 'sentry/types/organization';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {getCrashFreeRateSeries} from 'sentry/utils/sessions';
import {Dataset} from 'sentry/views/alerts/rules/metric/types';
import {SESSION_AGGREGATE_TO_FIELD} from 'sentry/views/alerts/utils';
import {AlertWizardAlertNames} from 'sentry/views/alerts/wizard/options';
import {getAlertTypeFromAggregateDataset} from 'sentry/views/alerts/wizard/utils';

export type MetricDetectorChartData = {
  detector: MetricDetector;
  timeseriesData: Series[];
  openPeriods?: GroupOpenPeriod[];
};

export function transformSessionResponseToSeries(
  response: SessionApiResponse | null,
  detector: MetricDetector
): MetricDetectorChartData['timeseriesData'] {
  const {aggregate} = detector.dataSources[0].queryObj.snubaQuery;
  const field = SESSION_AGGREGATE_TO_FIELD[aggregate];

  return [
    {
      seriesName:
        AlertWizardAlertNames[
          getAlertTypeFromAggregateDataset({aggregate, dataset: Dataset.SESSIONS})
        ],
      data: field
        ? getCrashFreeRateSeries(response?.groups, response?.intervals, field)
        : [],
    },
  ];
}
