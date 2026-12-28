import type {Path} from 'react-router';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';

import type {IssueViewParams} from './utils';

export function getIssueViewQueryParams({view}: {view: IssueViewParams}) {
  return {
    query: view.query,
    sort: view.querySort,
    project: view.projects.length > 0 ? view.projects.map(String) : undefined,
    environment: view.environments.length > 0 ? view.environments : undefined,
    ...normalizeDateTimeParams(view.timeFilters),
  };
}

export function makeIssueViewLocation({
  orgSlug,
  view,
  queryOverrides,
}: {
  orgSlug: string;
  view: IssueViewParams & {id: string};
  queryOverrides?: qs.ParsedQuery;
}): Pick<Path, 'pathname' | 'search'> {
  return {
    pathname: normalizeUrl(`/organizations/${orgSlug}/issues/views/${view.id}/`),
    search: `?${qs.stringify({...getIssueViewQueryParams({view}), ...queryOverrides})}`,
  };
}
