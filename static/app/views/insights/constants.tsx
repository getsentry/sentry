import type {FilterKeySection} from 'sentry/components/searchQueryBuilder/types';
import type {AggregationOutputType} from 'sentry/utils/discover/fields';

import {SpanFields, SpanFunction} from './types';

export const STARFISH_AGGREGATION_FIELDS: Record<
  string,
  {defaultOutputType: AggregationOutputType}
> = {
  [SpanFunction.EPM]: {defaultOutputType: 'number'},
  [SpanFunction.TPM]: {defaultOutputType: 'number'},
  [SpanFunction.TIME_SPENT_PERCENTAGE]: {defaultOutputType: 'percentage'},
  [SpanFunction.HTTP_RESPONSE_COUNT]: {defaultOutputType: 'integer'},
  [SpanFunction.HTTP_RESPONSE_RATE]: {defaultOutputType: 'percentage'},
  [SpanFunction.CACHE_HIT_RATE]: {defaultOutputType: 'percentage'},
  [SpanFunction.CACHE_MISS_RATE]: {defaultOutputType: 'percentage'},
  [SpanFunction.COUNT_OP]: {defaultOutputType: 'integer'},
  [SpanFunction.TRACE_STATUS_RATE]: {defaultOutputType: 'percentage'},
  [SpanFunction.FAILURE_RATE_IF]: {defaultOutputType: 'percentage'},
  [SpanFunction.COUNT]: {defaultOutputType: 'integer'},
} satisfies Partial<Record<SpanFunction, {defaultOutputType: AggregationOutputType}>>;

const RELEASE_FILTERS: FilterKeySection = {
  value: 'release_filters',
  label: 'Release',
  children: [SpanFields.RELEASE],
};

const TRANSACTION_FILTERS: FilterKeySection = {
  value: 'transaction_filters',
  label: 'Transaction',
  children: [
    SpanFields.TRANSACTION_METHOD,
    SpanFields.TRANSACTION_OP,
    SpanFields.TRANSACTION,
    SpanFields.TRANSACTION_SPAN_ID,
  ],
};

const USER_CONTEXT_FILTERS: FilterKeySection = {
  value: 'user_context_filters',
  label: 'User',
  children: [
    SpanFields.USER,
    SpanFields.USER_ID,
    SpanFields.USER_IP,
    SpanFields.USER_EMAIL,
    SpanFields.USER_USERNAME,
    SpanFields.USER_GEO_SUBREGION,
  ],
};

const SPAN_FILTERS: FilterKeySection = {
  value: 'span_filters',
  label: 'Span',
  children: [
    SpanFields.SPAN_OP,
    SpanFields.SPAN_DURATION,
    SpanFields.SPAN_SELF_TIME,
    SpanFields.SPAN_DESCRIPTION,
    SpanFields.SPAN_STATUS,
    SpanFields.SPAN_ACTION,
    SpanFields.SPAN_DOMAIN,
    SpanFields.SPAN_CATEGORY,
  ],
};

const EVENT_FILTERS: FilterKeySection = {
  value: 'event_filters',
  label: 'Event',
  children: [
    ...SPAN_FILTERS.children,
    ...TRANSACTION_FILTERS.children,
    ...RELEASE_FILTERS.children,
  ],
};

export const SPANS_FILTER_KEY_SECTIONS: FilterKeySection[] = [
  EVENT_FILTERS,
  USER_CONTEXT_FILTERS,
];
