import {t} from 'sentry/locale';
import type {MetricDetectorFormData} from 'sentry/views/detectors/components/forms/metric/metricFormFields';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

import {CONVERSATION_COUNT_FIELD} from './hooks/useClassifiedCounts';
import type {TelemetryClassifier} from './types';
import {getResultField} from './utils';

/** The parts of the monitor form that the classifier defines. */
export function getMonitorFormData(classifier: TelemetryClassifier) {
  return {
    classifierId: Number(classifier.id),
    projectId: classifier.projectId,
    // Monitor names can't be longer than 200 characters.
    name: t('%s: too many matches', classifier.name).slice(0, 200),
    dataset: DetectorDataset.CLASSIFIERS,
    aggregateFunction:
      classifier.dataset === 'conversation' ? CONVERSATION_COUNT_FIELD : 'count()',
    query: `${getResultField(classifier.resultAttribute)}:>=${classifier.binaryThreshold}`,
  } satisfies Partial<MetricDetectorFormData>;
}
