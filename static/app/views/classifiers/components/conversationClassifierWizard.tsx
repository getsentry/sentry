import {Fragment} from 'react';

import {Flex} from '@sentry/scraps/layout';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {getEnvironmentsFilter} from 'sentry/views/classifiers/utils';
import {Referrer} from 'sentry/views/explore/conversations/utils/referrers';
import {AgentSelector} from 'sentry/views/insights/common/components/agentSelector';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {FilterUrlParams} from 'sentry/views/insights/pages/agents/utils/urlParams';

import {ClassifierWizard} from './classifierWizard';
import {ConversationSearch} from './conversationSearch';

const RESET_PARAMS_ON_PROJECT_CHANGE = [FilterUrlParams.AGENT];

function ConversationFilters() {
  return (
    <Fragment>
      <AgentSelector referrer={Referrer.AGENT_NAMES} />
      <Flex flex={1} minWidth="300px">
        <ConversationSearch />
      </Flex>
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
