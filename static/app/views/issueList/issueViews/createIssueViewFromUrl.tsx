import {URL_PARAM} from 'sentry/components/pageFilters/constants';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {TAXONOMY_DEFAULT_QUERY} from 'sentry/constants';
import {defined} from 'sentry/utils/defined';
import {
  decodeBoolean,
  decodeInteger,
  decodeList,
  decodeScalar,
} from 'sentry/utils/queryString';
import * as qs from 'sentry/utils/url/qs';
import {IssueSortOptions} from 'sentry/views/issueList/utils';

import type {IssueViewParams} from './utils';

export function createIssueViewFromUrl(
  search: string,
  defaultSort = IssueSortOptions.DATE
): IssueViewParams {
  const query = qs.parse(search);
  const normalizedTimeFilters = normalizeDateTimeParams(query);

  return {
    query: defined(query.query) ? decodeScalar(query.query, '') : TAXONOMY_DEFAULT_QUERY,
    querySort: decodeScalar(query.sort, defaultSort) as IssueSortOptions,
    projects: decodeList(query[URL_PARAM.PROJECT])
      .map(project => decodeInteger(project))
      .filter(defined),
    environments: decodeList(query[URL_PARAM.ENVIRONMENT]),
    timeFilters: {
      start: decodeScalar(normalizedTimeFilters.start) ?? null,
      end: decodeScalar(normalizedTimeFilters.end) ?? null,
      period: decodeScalar(normalizedTimeFilters.statsPeriod) ?? null,
      utc: decodeBoolean(normalizedTimeFilters.utc) ?? null,
    },
  };
}
