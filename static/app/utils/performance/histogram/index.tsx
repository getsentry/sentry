import type {QueryValue} from 'sentry/utils/queryString';

export function removeHistogramQueryStrings(
  currentQuery: Readonly<Record<string, QueryValue>>,
  zoomKeys: string[]
) {
  const query: Record<string, QueryValue> = {...currentQuery, cursor: undefined};

  delete query.dataFilter;
  // reset all zoom parameters
  zoomKeys.forEach(key => delete query[key]);

  return query;
}
