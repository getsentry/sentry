import {parseAsArrayOf, parseAsInteger, parseAsStringLiteral} from 'nuqs';

import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {AnnotationCategory} from 'sentry/components/charts/annotations/types';

const CHART_CONTEXT_TABS = ['dropped-data', 'annotations'] as const;
const CATEGORY_ORDER = Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[];
const SORTS = ['time', 'kind'] as const;
const SORT_DIRECTIONS = ['asc', 'desc'] as const;

export type ChartContextTab = (typeof CHART_CONTEXT_TABS)[number];
export type AnnotationListSort = (typeof SORTS)[number];
export type AnnotationListSortDirection = (typeof SORT_DIRECTIONS)[number];

// The drawer's URL state. Kept apart from the drawer's UI so that charts can read the
// URL without loading the drawer.
export const CHART_CONTEXT_TAB_PARSERS = {
  contextTab: parseAsStringLiteral(CHART_CONTEXT_TABS),
};

export const ANNOTATION_LIST_PARSERS = {
  contextTypes: parseAsArrayOf(parseAsStringLiteral(CATEGORY_ORDER)),
  contextSort: parseAsStringLiteral(SORTS).withDefault('time'),
  contextSortDir: parseAsStringLiteral(SORT_DIRECTIONS).withDefault('desc'),
};

export const ANNOTATION_FOCUS_PARSERS = {
  contextStart: parseAsInteger,
  contextEnd: parseAsInteger,
};
