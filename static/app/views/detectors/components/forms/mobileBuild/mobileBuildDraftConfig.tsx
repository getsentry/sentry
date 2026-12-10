import {z} from 'zod';

import {
  draftDescription,
  draftField,
  draftNumericString,
  type DetectorDraftSchema,
} from 'sentry/views/detectors/components/forms/common/detectorDraft';
import {
  ALL_MEASUREMENTS,
  ALL_METRIC_TYPES,
} from 'sentry/views/settings/project/preprod/types';

import type {PreprodDetectorFormData} from './mobileBuildFormData';

export const PREPROD_DETECTOR_DRAFT_SCHEMA: DetectorDraftSchema<PreprodDetectorFormData> =
  z
    .object({
      description: draftField(draftDescription),
      highThreshold: draftField(draftNumericString),
      lowThreshold: draftField(draftNumericString),
      measurement: draftField(z.enum(ALL_METRIC_TYPES)),
      name: draftField(z.string()),
      owner: draftField(z.string()),
      projectId: draftField(z.string()),
      query: draftField(z.string()),
      thresholdType: draftField(z.enum(ALL_MEASUREMENTS)),
      workflowIds: draftField(z.array(z.string())),
    })
    .transform(values => {
      if (values.thresholdType !== undefined) {
        return values;
      }
      const {
        highThreshold: _highThreshold,
        lowThreshold: _lowThreshold,
        ...rest
      } = values;
      return rest;
    });
