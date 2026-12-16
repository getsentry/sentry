import {useMemo} from 'react';

import {getDuration} from '@sentry/scraps/duration';
import type {SelectValue} from '@sentry/scraps/select';

import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

import type {MetricDetectorFormData} from './metricFormFields';

interface UseIntervalChoicesParams {
  dataset: DetectorDataset;
  detectionType: MetricDetectorFormData['detectionType'];
}

export function useIntervalChoices({dataset, detectionType}: UseIntervalChoicesParams) {
  const intervalChoices = useMemo((): Array<SelectValue<number>> => {
    if (!dataset) {
      return [];
    }

    const datasetConfig = getDatasetConfig(dataset);
    const intervals = datasetConfig.getIntervals({detectionType});
    return intervals.map(minutes => {
      const seconds = minutes * 60;
      return {value: seconds, label: getDuration(seconds)};
    });
  }, [dataset, detectionType]);

  return intervalChoices;
}
