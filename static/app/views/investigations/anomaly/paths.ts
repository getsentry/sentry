import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

import type {Anomaly} from './types';

export function getAnomaliesPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/explore/anomalies/`);
}

export function getAnomalyPath(organizationSlug: string, anomaly: Anomaly) {
  return anomaly.eventId
    ? `${getAnomaliesPath(organizationSlug)}${anomaly.eventId}/`
    : `${getAnomaliesPath(organizationSlug)}investigation/${anomaly.investigationId}/`;
}

export function getInvestigationAnomalyPath(
  organizationSlug: string,
  investigationId: string
) {
  return `${getAnomaliesPath(organizationSlug)}investigation/${investigationId}/`;
}
