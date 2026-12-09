import {parseAsArrayOf, parseAsInteger, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';

const CATEGORY_ORDER = Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[];
const SORTS = ['time', 'kind'] as const;
const SORT_DIRECTIONS = ['asc', 'desc'] as const;

export type AnnotationListSort = (typeof SORTS)[number];
export type AnnotationListSortDirection = (typeof SORT_DIRECTIONS)[number];

export const ANNOTATION_LIST_PARSERS = {
  contextPage: parseAsInteger,
  contextTypes: parseAsArrayOf(parseAsStringLiteral(CATEGORY_ORDER)),
  contextSort: parseAsStringLiteral(SORTS).withDefault('time'),
  contextSortDir: parseAsStringLiteral(SORT_DIRECTIONS).withDefault('desc'),
};

const PER_PAGE = 15;

function compareAnnotations(
  a: AnnotationItem,
  b: AnnotationItem,
  sort: AnnotationListSort,
  direction: AnnotationListSortDirection
) {
  const byKind =
    sort === 'kind'
      ? CATEGORY_ORDER.indexOf(a.category) - CATEGORY_ORDER.indexOf(b.category)
      : 0;
  const order = byKind || b.start - a.start;
  return direction === 'desc' ? order : -order;
}

export function useAnnotationListRows(
  items: readonly AnnotationItem[],
  isSelected?: (item: AnnotationItem) => boolean
) {
  const [
    {contextPage: pageParam, contextTypes, contextSort: sort, contextSortDir: direction},
    setQuery,
  ] = useQueryStates(ANNOTATION_LIST_PARSERS, {history: 'replace'});

  const matchesTypes = (item: AnnotationItem) =>
    !contextTypes || contextTypes.includes(item.category);
  const listedItems = isSelected ? items.filter(isSelected) : items;

  // Keep filtered types listed when none are in range, so the menu shows the filter.
  const categoryCounts = CATEGORY_ORDER.filter(
    category =>
      contextTypes?.includes(category) ||
      listedItems.some(item => item.category === category)
  ).map(category => ({
    category,
    count: listedItems.filter(item => item.category === category).length,
  }));
  const filtered = listedItems.filter(matchesTypes);

  const sorted = filtered.toSorted(
    (a, b) =>
      Number(b.pinned ?? false) - Number(a.pinned ?? false) ||
      compareAnnotations(a, b, sort, direction)
  );

  const pageCount = Math.ceil(filtered.length / PER_PAGE);
  const page = Math.min(Math.max(pageParam ?? 0, 0), Math.max(pageCount - 1, 0));
  const rows = sorted.slice(page * PER_PAGE, (page + 1) * PER_PAGE);

  return {
    chartItems: items.filter(matchesTypes),
    rows,
    page,
    pageCount,
    total: filtered.length,
    categoryCounts,
    selectedTypes: contextTypes,
    sort,
    direction,
    setPage: (nextPage: number) => void setQuery({contextPage: nextPage}),
    setTypes: (types: AnnotationCategory[] | null) =>
      void setQuery({contextTypes: types, contextPage: null}),
    setSort: (nextSort: AnnotationListSort, nextDirection: AnnotationListSortDirection) =>
      void setQuery({
        contextSort: nextSort,
        contextSortDir: nextDirection,
        contextPage: null,
      }),
  };
}
