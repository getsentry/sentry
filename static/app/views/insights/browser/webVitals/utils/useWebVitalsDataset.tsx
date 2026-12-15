import type {Organization} from 'sentry/types/organization';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

export const WEB_VITALS_TRACE_METRICS_FEATURE = 'dashboards-web-vitals-trace-metrics';

export type WebVitalsDataset = DiscoverDatasets.SPANS | DiscoverDatasets.TRACEMETRICS;

/**
 * The dataset an org reads web vitals from: trace metrics while flagged,
 * spans otherwise. Every web vitals surface flips on this.
 */
export function getWebVitalsDataset(organization: Organization): WebVitalsDataset {
  return organization.features.includes(WEB_VITALS_TRACE_METRICS_FEATURE)
    ? DiscoverDatasets.TRACEMETRICS
    : DiscoverDatasets.SPANS;
}

export function useWebVitalsDataset(): WebVitalsDataset {
  return getWebVitalsDataset(useOrganization());
}
