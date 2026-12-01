import {parseAsArrayOf, parseAsInteger, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';

/**
 * URL state for the annotations list. A missing `contextTypes` shows every
 * category; it's comma-separated so an empty selection survives in the URL.
 */
export const ANNOTATION_LIST_PARSERS = {
  contextPage: parseAsInteger.withDefault(0),
  contextTypes: parseAsArrayOf(
    parseAsStringLiteral(Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[])
  ),
};

const PER_PAGE = 15;

export function useAnnotationListRows(items: readonly AnnotationItem[]) {
  const [{contextPage: pageParam, contextTypes}, setQuery] = useQueryStates(
    ANNOTATION_LIST_PARSERS,
    {history: 'push'}
  );

  const categoryCounts = annotationCategoriesIn(items).map(category => ({
    category,
    count: items.filter(item => item.category === category).length,
  }));
  const filtered = contextTypes
    ? items.filter(item => contextTypes.includes(item.category))
    : items;

  const pageCount = Math.ceil(filtered.length / PER_PAGE);
  const page = Math.min(Math.max(pageParam, 0), Math.max(pageCount - 1, 0));
  const rows = filtered
    .toSorted(
      (a, b) => Number(b.pinned ?? false) - Number(a.pinned ?? false) || b.start - a.start
    )
    .slice(page * PER_PAGE, (page + 1) * PER_PAGE);

  return {
    rows,
    page,
    pageCount,
    total: filtered.length,
    categoryCounts,
    selectedTypes: contextTypes,
    setPage: (nextPage: number) => void setQuery({contextPage: nextPage}),
    setTypes: (types: AnnotationCategory[] | null) =>
      void setQuery({contextTypes: types, contextPage: null}),
  };
}
