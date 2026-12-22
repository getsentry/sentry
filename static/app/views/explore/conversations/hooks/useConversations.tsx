import {skipToken, useQuery} from '@tanstack/react-query';
import {parseAsStringLiteral, useQueryState} from 'nuqs';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {parseCursor} from 'sentry/utils/cursor';
import {FieldValueType} from 'sentry/utils/fields';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {ClassifierOutputType} from 'sentry/views/classifiers/types';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {useTableCursor} from 'sentry/views/insights/pages/agents/hooks/useTableCursor';

import {useErrorsOnlyFilter} from './useErrorsOnlyFilter';

export interface ConversationUser {
  email: string | null;
  id: string | null;
  ip_address: string | null;
  username: string | null;
}

export interface ConversationClassifier {
  classifierId: string;
  // The classifier's result: "true" or "false" for a binary classifier.
  label: string;
  name: string;
  outputType: ClassifierOutputType;
  resultAttribute: string;
}

export interface Conversation {
  conversationId: string;
  endTimestamp: number;
  errors: number;
  firstInput: string | null;
  // Summed duration (ms) of the conversation's generation (ai_client) spans.
  generationDuration: number;
  inputTokens: number;
  lastOutput: string | null;
  llmCalls: number;
  outputTokens: number;
  // A conversation can span several projects, but the API exposes only one of
  // them (null when unknown).
  projectId: number | null;
  startTimestamp: number;
  // Elapsed time (ms) between the conversation's first and last AI span.
  timeSpan: number;
  // AI-generated summary of the conversation. Not always available (title
  // generation is gated and asynchronous), so consumers must fall back to the
  // first input message.
  title: string | null;
  toolCalls: number;
  toolErrors: number;
  toolNames: string[];
  totalCost: number | null;
  totalTokens: number;
  traceCount: number;
  traceIds: string[];
  user: ConversationUser | null;
  // Only returned with the classifiers-ui feature.
  classifiers?: ConversationClassifier[];
}

export function getMatchedClassifiers(classifiers: ConversationClassifier[] = []) {
  return classifiers.filter(
    ({outputType, label}) => outputType === 'binary' && label === 'true'
  );
}

const CONVERSATION_LIST_PER_PAGE = 50;

export const CONVERSATION_FIELDS = {
  age: {
    key: 'conversation.age',
    valueType: FieldValueType.DATE,
    description: t("Time of the conversation's latest span."),
    sortable: true,
  },
  timeSpan: {
    key: 'conversation.timeSpan',
    valueType: FieldValueType.DURATION,
    description: t('Elapsed time between the first and last conversation span.'),
    sortable: true,
  },
  generationDuration: {
    key: 'conversation.generationDuration',
    valueType: FieldValueType.DURATION,
    description: t('Combined duration of all LLM calls.'),
    sortable: true,
  },
  errors: {
    key: 'conversation.errors',
    valueType: FieldValueType.INTEGER,
    description: t('Number of failed spans.'),
    sortable: true,
  },
  messages: {
    key: 'conversation.messages',
    valueType: FieldValueType.INTEGER,
    description: t('Number of LLM calls.'),
    sortable: true,
  },
  toolCalls: {
    key: 'conversation.toolCalls',
    valueType: FieldValueType.INTEGER,
    description: t('Number of tool calls.'),
  },
  totalTokens: {
    key: 'conversation.totalTokens',
    valueType: FieldValueType.INTEGER,
    description: t('Total tokens used by LLM calls.'),
  },
  inputTokens: {
    key: 'conversation.inputTokens',
    valueType: FieldValueType.INTEGER,
    description: t('Input tokens used by LLM calls.'),
  },
  outputTokens: {
    key: 'conversation.outputTokens',
    valueType: FieldValueType.INTEGER,
    description: t('Output tokens used by LLM calls.'),
  },
  totalCost: {
    key: 'conversation.totalCost',
    valueType: FieldValueType.CURRENCY,
    description: t('Total cost of LLM calls.'),
    sortable: true,
  },
  toolErrors: {
    key: 'conversation.toolErrors',
    valueType: FieldValueType.INTEGER,
    description: t('Number of failed tool calls.'),
  },
} as const;

type ConversationField = (typeof CONVERSATION_FIELDS)[keyof typeof CONVERSATION_FIELDS];
type SortableConversationField = Extract<ConversationField, {sortable: true}>;
export type ConversationSortField = SortableConversationField['key'];

const CONVERSATION_SORT_FIELDS = Object.values(CONVERSATION_FIELDS)
  .filter((field): field is SortableConversationField => 'sortable' in field)
  .map(field => field.key);

const CONVERSATION_SORTS = CONVERSATION_SORT_FIELDS.flatMap(field => [
  field,
  `-${field}`,
]);

interface UseConversationsOptions {
  /** Always applied, together with the search from the URL. */
  baseQuery?: string;
  enabled?: boolean;
  /** Used instead of the page filters selected in the URL. */
  pageFilters?: PageFilters;
  perPage?: number;
  /** Also counts every matching conversation, which can cost a second query. */
  withCount?: boolean;
}

export function useConversations({
  baseQuery = '',
  enabled = true,
  pageFilters,
  perPage = CONVERSATION_LIST_PER_PAGE,
  withCount = false,
}: UseConversationsOptions = {}) {
  const organization = useOrganization();
  const {cursor, setCursor, unsetCursor} = useTableCursor();
  const urlPageFilters = usePageFilters();
  const selection = pageFilters ?? urlPageFilters.selection;
  const {errorsOnlyQuery} = useErrorsOnlyFilter();
  const combinedQuery = useCombinedQuery(
    [baseQuery, errorsOnlyQuery].filter(Boolean).join(' ')
  );
  const [sort, setSort] = useQueryState(
    'sort',
    parseAsStringLiteral(CONVERSATION_SORTS).withDefault(
      `-${CONVERSATION_FIELDS.age.key}`
    )
  );

  const filters = {
    query: combinedQuery,
    project: selection.projects,
    environment: selection.environments,
    ...normalizeDateTimeParams(selection.datetime),
  };

  const {
    data: response,
    isFetching,
    error,
    refetch,
  } = useQuery({
    ...apiOptions.as<Conversation[]>()(
      '/organizations/$organizationIdOrSlug/agents/conversations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...filters, cursor, per_page: perPage, sort: [sort]},
        staleTime: 60_000,
      }
    ),
    enabled,
    select: selectJsonWithHeaders,
  });

  const pageLinks = response?.headers.Link;
  const isDirectHit = response?.headers['X-Sentry-Direct-Hit'] === '1';

  const data = response?.json ?? [];

  // Counting is as slow as listing, so only do it when this page can't tell the total.
  const hasCounts = withCount && organization.features.includes('agents-table-counts');
  const hasNextPage = parseLinkHeader(pageLinks ?? null).next?.results ?? false;
  const {data: countResponse} = useQuery(
    apiOptions.as<{count: number; maxCount: number}>()(
      '/organizations/$organizationIdOrSlug/agents/conversations-count/',
      {
        path:
          enabled && hasCounts && hasNextPage
            ? {organizationIdOrSlug: organization.slug}
            : skipToken,
        query: filters,
        staleTime: 60_000,
      }
    )
  );
  const lastRow = (parseCursor(cursor)?.offset ?? 0) + data.length;
  const count = hasNextPage ? countResponse?.count : lastRow;

  return {
    data,
    cursor,
    count: hasCounts ? count : undefined,
    maxCount: countResponse?.maxCount,
    isFetching,
    error,
    refetch,
    pageLinks,
    setCursor,
    unsetCursor,
    isDirectHit,
    sort,
    setSort,
  };
}
