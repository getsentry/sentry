import {useCallback} from 'react';

import {getDuration} from '@sentry/scraps/duration';
import {useStore} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {DataConditionType} from 'sentry/types/workflowEngine/dataConditions';
import {unreachable} from 'sentry/utils/unreachable';
import {useSetAutomaticName} from 'sentry/views/detectors/components/forms/scraps/common/useSetAutomaticName';
import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {getStaticDetectorThresholdSuffix} from 'sentry/views/detectors/utils/metricDetectorSuffix';

import {useMetricDetectorForm, type MetricDetectorFormData} from './metricFormFields';

/**
 * Automatically generates a name for the metric detector form based on the values:
 * - Dataset
 * - Aggregate function
 * - Detection type
 * - Direction (above or below)
 * - Threshold value
 * - Interval
 *
 * e.g. "p95(span.duration) above 100ms compared to past 1 hour"
 */
export function useAutoMetricDetectorName() {
  const form = useMetricDetectorForm();
  const generatedName = useStore(form.store, state => getAutomaticName(state.values));
  const setName = useCallback((name: string) => form.setFieldValue('name', name), [form]);

  useSetAutomaticName(generatedName, setName);
}

function getAutomaticName({
  detectionType,
  aggregateFunction: aggregate,
  interval,
  dataset,
  conditionType,
  highThreshold: conditionValue,
}: MetricDetectorFormData): string | null {
  if (!aggregate || !interval) {
    return null;
  }

  const datasetConfig = getDatasetConfig(dataset);
  const aggregateTitle = datasetConfig.formatAggregateForTitle?.(aggregate) ?? aggregate;

  switch (detectionType) {
    case 'static': {
      if (!conditionType || !conditionValue) {
        return null;
      }

      const suffix = getStaticDetectorThresholdSuffix(aggregate);
      const direction =
        conditionType === DataConditionType.GREATER ? t('above') : t('below');

      return t(
        '%(aggregate)s %(aboveOrBelow)s %(value)s%(unit)s over past %(interval)s',
        {
          aggregate: aggregateTitle,
          aboveOrBelow: direction,
          value: conditionValue,
          unit: suffix,
          interval: getDuration(interval),
        }
      );
    }
    case 'percent': {
      if (!conditionType || !conditionValue) {
        return null;
      }

      const direction =
        conditionType === DataConditionType.GREATER ? t('higher') : t('lower');

      return t(
        '%(aggregate)s %(aboveOrBelow)s by %(value)s%% compared to past %(interval)s',
        {
          aggregate: aggregateTitle,
          aboveOrBelow: direction,
          value: conditionValue,
          interval: getDuration(interval),
        }
      );
    }
    case 'dynamic':
      return t('%(aggregate)s is anomalous', {aggregate: aggregateTitle});
    default:
      unreachable(detectionType);
      return null;
  }
}
