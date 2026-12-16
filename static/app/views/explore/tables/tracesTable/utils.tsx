import moment from 'moment-timezone';

import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {getExploreUrl, type GetExploreUrlArgs} from 'sentry/views/explore/utils';

import type {Field} from './data';
import type {SpanResult} from './types';

export function getStylingSliceName(
  sliceName: string | null,
  sliceSecondaryName: string | null
) {
  if (sliceSecondaryName) {
    // Our color picking relies on the first 4 letters. Since we want to differentiate sdknames and project names we have to include part of the sdk name.
    return (sliceName ?? '').slice(0, 1) + sliceSecondaryName.slice(-4);
  }

  return sliceName;
}

export function getSecondaryNameFromSpan(span: SpanResult<Field>) {
  return span['sdk.name'];
}

export function getShortenedSdkName(sdkName: string | null) {
  if (!sdkName) {
    return '';
  }
  const sdkNameParts = sdkName.split('.');
  if (sdkNameParts.length <= 1) {
    return sdkName;
  }
  return sdkNameParts[sdkNameParts.length - 1];
}

export function isPartialSpanOrTraceData(timestamp: string | number) {
  const now = moment();
  const timestampDate = moment(timestamp);
  return now.diff(timestampDate, 'days') > 30;
}

/**
 * Explore state that similar spans and traces links keep.
 */
export type SimilarEventsQueryParams = Pick<
  GetExploreUrlArgs,
  'aggregateField' | 'field' | 'sort'
> & {
  /**
   * Used only when the row has no span name or description to match on, because
   * filtering by it hides similar spans that lack the filtered attributes.
   */
  query: string;
};

interface GetSimilarEventsUrlArgs extends Omit<SimilarEventsQueryParams, 'query'> {
  organization: Organization;
  projectIds: number[];
  queryString: string;
  selection: PageFilters;
  caseInsensitive?: GetExploreUrlArgs['caseInsensitive'];
  table?: GetExploreUrlArgs['table'];
}

export function getSimilarEventsUrl({
  queryString,
  table,
  organization,
  projectIds,
  selection,
  caseInsensitive,
  aggregateField,
  field,
  sort,
}: GetSimilarEventsUrlArgs) {
  return getExploreUrl({
    organization,
    mode: Mode.SAMPLES,
    query: queryString,
    caseInsensitive,
    table,
    aggregateField,
    field,
    sort,
    selection: {
      ...selection,
      projects: projectIds,
      datetime: {start: null, end: null, utc: null, period: '24h'},
    },
    referrer: 'partial-trace',
  });
}
