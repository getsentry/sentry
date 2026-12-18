import {useMemo} from 'react';
import {parseAsString, parseAsStringLiteral, useQueryState, useQueryStates} from 'nuqs';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {DataCategoryExact} from 'sentry/types/dataCategory';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';

const dataTypeParser = parseAsStringLiteral(Object.values(DataCategoryExact))
  .withDefault(DataCategoryExact.ERROR)
  .withOptions({history: 'push', clearOnDefault: false});

export function useCustomerStatsDataType() {
  return useQueryState('dataType', dataTypeParser);
}

export function useCustomerStatsDates() {
  const [query, setQuery] = useQueryStates(
    {
      start: parseAsStringArray,
      end: parseAsStringArray,
      statsPeriod: parseAsStringArray,
      utc: parseAsString,
      period: parseAsStringArray,
      pageStart: parseAsStringArray,
      pageEnd: parseAsStringArray,
      pageStatsPeriod: parseAsStringArray,
      pageUtc: parseAsString,
    },
    {history: 'push'}
  );
  const dates = useMemo(
    () =>
      normalizeDateTimeParams(query, {
        allowEmptyPeriod: true,
        allowAbsolutePageDatetime: true,
      }),
    [query]
  );
  return [dates, setQuery] as const;
}
