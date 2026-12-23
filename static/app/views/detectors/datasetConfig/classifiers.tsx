import {t} from 'sentry/locale';
import type {EventsStats} from 'sentry/types/organization';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {LogsConfig} from 'sentry/views/dashboards/datasetConfig/logs';

import {MetricDetectorInterval} from './utils/timePeriods';
import type {DetectorDatasetConfig} from './base';
import {createEapDetectorConfig} from './eapBase';

/**
 * Monitors on classifier results are only created from a classifier, so the monitor form doesn't
 * offer this dataset.
 */
export const DetectorClassifiersConfig: DetectorDatasetConfig<EventsStats> = {
  ...createEapDetectorConfig({
    name: t('Classifiers'),
    defaultEventTypes: [EventTypes.TRACE_ITEM_ENRICHMENT],
    defaultField: LogsConfig.defaultField,
    getAggregateOptions: LogsConfig.getTableFieldOptions,
    discoverDataset: DiscoverDatasets.ENRICHMENT_ATTRIBUTES,
    formatAggregateForTitle: aggregate => aggregate,
  }),
  // Results are written a while after the telemetry they're about, so shorter windows would miss
  // most of them.
  getIntervals: () => [
    MetricDetectorInterval.ONE_HOUR,
    MetricDetectorInterval.TWO_HOURS,
    MetricDetectorInterval.FOUR_HOURS,
    MetricDetectorInterval.ONE_DAY,
  ],
  supportedDetectionTypes: ['static'],
};
