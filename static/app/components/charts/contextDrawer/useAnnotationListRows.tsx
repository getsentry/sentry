import {parseAsInteger, useQueryState} from 'nuqs';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';

export const ANNOTATION_LIST_PAGE = 'contextPage';

const PER_PAGE = 15;

export function useAnnotationListRows(items: readonly AnnotationItem[]) {
  const [pageParam, setPage] = useQueryState(
    ANNOTATION_LIST_PAGE,
    parseAsInteger.withDefault(0).withOptions({history: 'push'})
  );

  const pageCount = Math.ceil(items.length / PER_PAGE);
  const page = Math.min(Math.max(pageParam, 0), Math.max(pageCount - 1, 0));
  const rows = items
    .toSorted(
      (a, b) => Number(b.pinned ?? false) - Number(a.pinned ?? false) || b.start - a.start
    )
    .slice(page * PER_PAGE, (page + 1) * PER_PAGE);

  return {rows, page, pageCount, total: items.length, setPage};
}
