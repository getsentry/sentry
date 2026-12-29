import type {Theme} from '@emotion/react';
import {parseAsStringEnum} from 'nuqs';

import {pickBarColor} from 'sentry/components/performance/waterfall/utils';
import type {QueryValue} from 'sentry/utils/queryString';
import {loadQueryParams} from 'sentry/utils/url/queryParamsFromLocation';

import {decodeHistogramZoom} from './transactionOverview/latencyChart/utils';

// Make sure to update other instances like trends column fields, discover field types.
export enum SpanOperationBreakdownFilter {
  NONE = 'none',
  HTTP = 'http',
  DB = 'db',
  BROWSER = 'browser',
  RESOURCE = 'resource',
  UI = 'ui',
}

export function filterToField(option: SpanOperationBreakdownFilter) {
  switch (option) {
    case SpanOperationBreakdownFilter.NONE:
      return;
    default: {
      return `spans.${option}`;
    }
  }
}

export function filterToSearchConditions(
  option: SpanOperationBreakdownFilter,
  zoomQuery: Parameters<typeof decodeHistogramZoom>[0]
) {
  let field = filterToField(option);
  if (!field) {
    field = 'transaction.duration';
  }

  // Add duration search conditions implicitly

  const {min, max} = decodeHistogramZoom(zoomQuery);
  let query = '';
  if (typeof min === 'number') {
    query = `${query} ${field}:>${min}ms`;
  }
  if (typeof max === 'number') {
    query = `${query} ${field}:<${max}ms`;
  }
  switch (option) {
    case SpanOperationBreakdownFilter.NONE:
      return query ? query.trim() : undefined;
    default: {
      return `${query} has:${filterToField(option)}`.trim();
    }
  }
}

export function filterToColor(option: SpanOperationBreakdownFilter, theme: Theme) {
  switch (option) {
    case SpanOperationBreakdownFilter.NONE:
      return pickBarColor('', theme);
    default: {
      return pickBarColor(option, theme);
    }
  }
}

export function stringToFilter(option: string) {
  if (
    Object.values(SpanOperationBreakdownFilter).includes(
      option as SpanOperationBreakdownFilter
    )
  ) {
    return option as SpanOperationBreakdownFilter;
  }

  return SpanOperationBreakdownFilter.NONE;
}

const breakdownParsers = {
  breakdown: parseAsStringEnum(Object.values(SpanOperationBreakdownFilter)).withDefault(
    SpanOperationBreakdownFilter.NONE
  ),
};

export function decodeBreakdownFilter(breakdown: QueryValue) {
  return loadQueryParams(breakdownParsers, {breakdown}).breakdown;
}

export function filterToLocationQuery(option: SpanOperationBreakdownFilter | undefined) {
  return {breakdown: option};
}
