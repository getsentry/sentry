import {z} from 'zod';

import {
  draftDescription,
  draftField,
  draftNumericString,
  type DetectorDraftSchema,
} from 'sentry/views/detectors/components/forms/common/detectorDraft';

import type {SessionHealthFormData} from './sessionHealthFormData';

/**
 * What a link may prefill: the marker editor and the Sessions page open the
 * monitor form with `?detectorType=session_health&draft={"markerId":"12",...}`.
 */
export const SESSION_HEALTH_DRAFT_SCHEMA: DetectorDraftSchema<SessionHealthFormData> =
  z.object({
    alertOn: draftField(z.enum(['burn_rate', 'budget_consumed'])),
    classifier: draftField(z.string()),
    description: draftField(draftDescription),
    groupBy: draftField(z.string()),
    highThreshold: draftField(draftNumericString),
    lowThreshold: draftField(draftNumericString),
    markerId: draftField(z.string()),
    metric: draftField(
      z.enum(['marker_rate', 'healthy_rate', 'crash_free_rate', 'classifier_rate'])
    ),
    minSessions: draftField(draftNumericString),
    mode: draftField(z.enum(['threshold', 'anomaly', 'slo'])),
    name: draftField(z.string()),
    objective: draftField(draftNumericString),
    owner: draftField(z.string()),
    projectId: draftField(z.string()),
    query: draftField(z.string()),
    sloWindowDays: draftField(draftNumericString),
    timeWindow: draftField(draftNumericString),
    workflowIds: draftField(z.array(z.string())),
  });
