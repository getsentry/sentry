import type {PageFilters} from 'sentry/types/core';

export const ALL_RESULTS = 'all';

export const CLASSIFIER_DATASETS = ['conversation', 'trace_spans'] as const;

export const CLASSIFIER_DETAIL_DEFAULT_SELECTION = {
  datetime: {period: '24h', start: null, end: null, utc: null},
} satisfies Partial<PageFilters>;

// Classifier results are only retained for 30 days.
export const CLASSIFIER_MAX_PICKABLE_DAYS = 30;

export const CLASSIFIER_LIST_STATS_INTERVAL = '1h';

export const CLASSIFIER_LIST_STATS_PERIOD = '24h';

export const ENRICHMENT_ATTRIBUTE_PREFIX = 'sentry.enrichment.';

export enum Referrer {
  DETAIL_CONVERSATIONS = 'api.classifiers.detail.conversations',
  DETAIL_CONVERSATION_COUNT = 'api.classifiers.detail.conversation-count',
  DETAIL_INSTANCES_CHART = 'api.classifiers.detail.instances-chart',
  LIST_CLASSIFIED = 'api.classifiers.list.classified-chart',
  LIST_MATCHES = 'api.classifiers.list.matches-chart',
}
