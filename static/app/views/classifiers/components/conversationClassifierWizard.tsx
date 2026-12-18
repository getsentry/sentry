import {Fragment, useMemo} from 'react';
import {parseAsString, useQueryState} from 'nuqs';

import {Flex} from '@sentry/scraps/layout';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {
  useSpanSearchQueryBuilderProps,
  type UseSpanSearchQueryBuilderProps,
} from 'sentry/components/performance/spanSearchQueryBuilder';
import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import {t} from 'sentry/locale';
import {getEnvironmentsFilter} from 'sentry/views/classifiers/utils';
import {TraceItemSearchQueryBuilder} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {
  CONVERSATION_SEARCH_QUERY_BUILDER_PROPS,
  withConversationFields,
} from 'sentry/views/explore/conversations/utils/conversationSearch';
import {Referrer} from 'sentry/views/explore/conversations/utils/referrers';
import {AgentSelector} from 'sentry/views/insights/common/components/agentSelector';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {FilterUrlParams} from 'sentry/views/insights/pages/agents/utils/urlParams';

import {ClassifierWizard} from './classifierWizard';

const RESET_PARAMS_ON_PROJECT_CHANGE = [FilterUrlParams.AGENT];

function ConversationFilters() {
  const [searchQuery, setSearchQuery] = useQueryState(
    'query',
    parseAsString.withOptions({history: 'replace'})
  );

  const searchQueryBuilderProps: UseSpanSearchQueryBuilderProps = useMemo(
    () => ({
      ...CONVERSATION_SEARCH_QUERY_BUILDER_PROPS,
      initialQuery: searchQuery ?? '',
      onSearch: (newQuery, {queryIsValid}) => {
        if (queryIsValid) {
          setSearchQuery(newQuery);
        }
      },
      searchSource: 'classifiers',
    }),
    [searchQuery, setSearchQuery]
  );

  const {spanSearchQueryBuilderProviderProps, spanSearchQueryBuilderProps} =
    useSpanSearchQueryBuilderProps(searchQueryBuilderProps);

  const providerProps = useMemo(
    () => withConversationFields(spanSearchQueryBuilderProviderProps),
    [spanSearchQueryBuilderProviderProps]
  );

  return (
    <Fragment>
      {/* Design prototype: this page has no date picker, so the tooltip
          doesn't mention a date range. */}
      <AgentSelector
        referrer={Referrer.AGENT_NAMES}
        noAgentsReason={t('No agents found for the selected project and environments.')}
      />
      <SearchQueryBuilderProvider
        {...providerProps}
        placeholder={t('Filter by conversation ID, user, model, or message')}
      >
        <Flex flex={1} minWidth="300px">
          <TraceItemSearchQueryBuilder {...spanSearchQueryBuilderProps} />
        </Flex>
      </SearchQueryBuilderProvider>
    </Fragment>
  );
}

export function ConversationClassifierWizard() {
  const {selection} = usePageFilters();
  const filterQuery = useCombinedQuery(getEnvironmentsFilter(selection.environments));

  return (
    <ClassifierWizard
      dataset="conversation"
      filterQuery={filterQuery}
      filters={<ConversationFilters />}
      resetParamsOnProjectChange={RESET_PARAMS_ON_PROJECT_CHANGE}
    />
  );
}
