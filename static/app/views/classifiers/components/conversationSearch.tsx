import {useMemo} from 'react';
import {parseAsString, useQueryState} from 'nuqs';

import {
  useSpanSearchQueryBuilderProps,
  type UseSpanSearchQueryBuilderProps,
} from 'sentry/components/performance/spanSearchQueryBuilder';
import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import {TraceItemSearchQueryBuilder} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {
  CONVERSATION_SEARCH_PLACEHOLDER,
  CONVERSATION_SEARCH_QUERY_BUILDER_PROPS,
  withConversationFields,
} from 'sentry/views/explore/conversations/utils/conversationSearch';
import {useTableCursor} from 'sentry/views/insights/pages/agents/hooks/useTableCursor';

export function ConversationSearch() {
  const [searchQuery, setSearchQuery] = useQueryState(
    'query',
    parseAsString.withOptions({history: 'replace'})
  );
  const {unsetCursor} = useTableCursor();

  const searchQueryBuilderProps: UseSpanSearchQueryBuilderProps = useMemo(
    () => ({
      ...CONVERSATION_SEARCH_QUERY_BUILDER_PROPS,
      initialQuery: searchQuery ?? '',
      onSearch: (newQuery, {queryIsValid}) => {
        if (queryIsValid) {
          setSearchQuery(newQuery);
          unsetCursor();
        }
      },
      searchSource: 'classifiers',
    }),
    [searchQuery, setSearchQuery, unsetCursor]
  );

  const {spanSearchQueryBuilderProviderProps, spanSearchQueryBuilderProps} =
    useSpanSearchQueryBuilderProps(searchQueryBuilderProps);

  const providerProps = useMemo(
    () => withConversationFields(spanSearchQueryBuilderProviderProps),
    [spanSearchQueryBuilderProviderProps]
  );

  return (
    <SearchQueryBuilderProvider
      {...providerProps}
      placeholder={CONVERSATION_SEARCH_PLACEHOLDER}
    >
      <TraceItemSearchQueryBuilder {...spanSearchQueryBuilderProps} />
    </SearchQueryBuilderProvider>
  );
}
