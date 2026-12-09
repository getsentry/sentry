import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {DOMAIN_VIEW_BASE_URL} from 'sentry/views/insights/pages/settings';
import type {DomainView} from 'sentry/views/insights/pages/useFilters';

export function getPerformanceBaseUrl(
  orgSlug: string,
  view: DomainView = 'backend',
  bare = false
) {
  const url = `${DOMAIN_VIEW_BASE_URL}/${view}`;

  return bare ? url : normalizeUrl(`/organizations/${orgSlug}/${url}`);
}
