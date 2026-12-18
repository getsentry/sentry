import {useState} from 'react';
import {keepPreviousData, skipToken, useQuery} from '@tanstack/react-query';
import {parseAsArrayOf, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {
  ANNOTATION_CATEGORIES,
  annotationKindOf,
} from 'sentry/components/charts/annotations/kinds';
import {
  annotationTypeParam,
  DATASET_SCOPES,
  enabledAnnotationCategories,
  timeseriesAnnotationToItem,
  type AnnotationListRow,
} from 'sentry/components/charts/annotations/timeseriesAnnotation';
import type {
  AnnotationCategory,
  AnnotationKind,
} from 'sentry/components/charts/annotations/types';
import {chartStaleTime} from 'sentry/components/charts/chartStaleTime';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {useOrganization} from 'sentry/utils/useOrganization';

const CATEGORY_ORDER = Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[];
const SORTS = ['time', 'kind'] as const;
const SORT_DIRECTIONS = ['asc', 'desc'] as const;

export type AnnotationListSort = (typeof SORTS)[number];
export type AnnotationListSortDirection = (typeof SORT_DIRECTIONS)[number];

const SORT_FIELDS: Record<AnnotationListSort, string> = {
  time: 'timestamp',
  kind: 'annotationType',
};

export const ANNOTATION_LIST_PARSERS = {
  contextTypes: parseAsArrayOf(parseAsStringLiteral(CATEGORY_ORDER)),
  contextSort: parseAsStringLiteral(SORTS).withDefault('time'),
  contextSortDir: parseAsStringLiteral(SORT_DIRECTIONS).withDefault('desc'),
};

const PAGE_SIZE = 15;

interface AnnotationListCursors {
  annotationCursor?: string;
  releaseCursor?: string;
}

interface AnnotationListPage extends AnnotationListCursors {
  data: AnnotationListRow[];
}

interface UseAnnotationListRowsParams {
  annotationKinds: readonly AnnotationKind[];
  dataset: DiscoverDatasets;
  focus: TimeRange | null;
  interval: string;
}

/**
 * One page of the annotations list, read from the server in its sort order
 * with pinned annotations first
 */
export function useAnnotationListRows({
  annotationKinds,
  dataset,
  focus,
  interval,
}: UseAnnotationListRowsParams) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [{contextTypes, contextSort: sort, contextSortDir: direction}, setQuery] =
    useQueryStates(ANNOTATION_LIST_PARSERS, {history: 'replace'});

  const datasetScope = DATASET_SCOPES[dataset];
  const annotationTypes = enabledAnnotationCategories(organization)
    .filter(
      category =>
        annotationKinds.includes(annotationKindOf(category)) &&
        (!contextTypes || contextTypes.includes(category))
    )
    .map(annotationTypeParam);
  const isEnabled = defined(datasetScope) && annotationTypes.length > 0;

  const query = {
    ...(focus
      ? {start: getUtcDateString(focus.start), end: getUtcDateString(focus.end)}
      : normalizeDateTimeParams(selection.datetime)),
    project: selection.projects,
    environment: selection.environments,
    scope: [datasetScope, 'global'],
    annotationType: annotationTypes,
    sort: `${direction === 'desc' ? '-' : ''}${SORT_FIELDS[sort]}`,
    pin: 'pinned',
    pageSize: PAGE_SIZE,
  };

  const queryKey = JSON.stringify(query);
  const [pages, setPages] = useState<{
    cursors: AnnotationListCursors[];
    queryKey: string;
  }>({queryKey, cursors: []});
  // Drop the cursors as soon as the query changes, so returning to an earlier
  // query starts over on the first page too
  if (pages.queryKey !== queryKey) {
    setPages({queryKey, cursors: []});
  }
  const cursorStack = pages.queryKey === queryKey ? pages.cursors : [];

  const {data, isLoading, isError, isPlaceholderData, refetch} = useQuery({
    ...apiOptions.as<AnnotationListPage>()(
      '/organizations/$organizationIdOrSlug/timeseries-annotations/',
      {
        path: isEnabled ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {...query, ...cursorStack.at(-1)},
        staleTime: chartStaleTime(selection.datetime, interval),
      }
    ),
    placeholderData: keepPreviousData,
  });
  const {data: rows, ...nextCursors}: AnnotationListPage = (isEnabled
    ? data
    : undefined) ?? {data: []};

  return {
    rows: rows.map(timeseriesAnnotationToItem),
    isLoading,
    isError,
    isUpdating: isEnabled && isPlaceholderData,
    refetch,
    page: cursorStack.length + 1,
    hasPrevious: cursorStack.length > 0,
    hasNext:
      !isPlaceholderData &&
      (defined(nextCursors.annotationCursor) || defined(nextCursors.releaseCursor)),
    goToPage: (delta: -1 | 1) =>
      setPages({
        queryKey,
        cursors: delta === 1 ? [...cursorStack, nextCursors] : cursorStack.slice(0, -1),
      }),
    selectedTypes: contextTypes,
    sort,
    direction,
    setTypes: (types: AnnotationCategory[] | null) =>
      void setQuery({contextTypes: types}),
    setSort: (nextSort: AnnotationListSort, nextDirection: AnnotationListSortDirection) =>
      void setQuery({contextSort: nextSort, contextSortDir: nextDirection}),
  };
}
