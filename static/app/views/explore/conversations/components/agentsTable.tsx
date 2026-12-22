import {useNavigate} from 'react-router';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';

import {updateProjects} from 'sentry/components/pageFilters/actions';
import {useGetPageFilterLocation} from 'sentry/components/pageFilters/useGetPageFilterLocation';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {t, tn} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';
import type {useConversations} from 'sentry/views/explore/conversations/hooks/useConversations';
import {ConversationOnboarding} from 'sentry/views/explore/conversations/onboarding';
import {useExploreSpansTable} from 'sentry/views/explore/hooks/useExploreSpansTable';
import {Tab} from 'sentry/views/explore/hooks/useTab';
import {useQueryParamsCursor} from 'sentry/views/explore/queryParams/context';
import type {ReadableQueryParamsOptions} from 'sentry/views/explore/queryParams/readableQueryParams';
import {SPANS_TABLE_LIMIT} from 'sentry/views/explore/spans/constants';
import {useValidatedSpansTabColumns} from 'sentry/views/explore/spans/hooks/useValidatedSpansTabColumns';
import {SpansQueryParamsProvider} from 'sentry/views/explore/spans/spansQueryParamsProvider';
import {SpansTable} from 'sentry/views/explore/tables/spansTable';
import {AgentTracingEmptyState} from 'sentry/views/insights/pages/agents/agentTracingEmptyState';
import {TracesTable} from 'sentry/views/insights/pages/agents/components/tracesTable';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {useSpansTableCount} from 'sentry/views/insights/pages/agents/hooks/useSpansTableCount';
import {useAgentTracingOnboardingVariant} from 'sentry/views/insights/pages/agents/useAgentTracingOnboardingVariant';
import {getAiClientSpansFilter} from 'sentry/views/insights/pages/agents/utils/query';
import {getTableCountCaption} from 'sentry/views/insights/pages/agents/utils/tableCountCaption';
import {useOnboardingProject} from 'sentry/views/insights/pages/onboardingUtils';
import {SpanFields} from 'sentry/views/insights/types';

import {ConversationsTable} from './conversationsTable';

export const AGENTS_TABLE_TABS = ['conversations', 'traces', 'spans'] as const;
export type AgentsTableTab = (typeof AGENTS_TABLE_TABS)[number];

const TRACES_TABLE_LIMIT = 20;
export const LLM_CALLS_SAVED_QUERY = {
  fields: [
    SpanFields.ID,
    SpanFields.GEN_AI_OUTPUT_MESSAGES,
    SpanFields.GEN_AI_RESPONSE_MODEL,
    SpanFields.GEN_AI_COST_TOTAL_TOKENS,
    SpanFields.TIMESTAMP,
  ],
  query: getAiClientSpansFilter(),
} satisfies Pick<ReadableQueryParamsOptions, 'fields' | 'query'>;
// Pre-filled in the search bar, so people can see and remove it.
export const LLM_CALLS_DEFAULT_SEARCH = `has:${SpanFields.GEN_AI_OUTPUT_MESSAGES}`;

interface AgentsTableProps {
  activeTab: AgentsTableTab;
  conversations: ReturnType<typeof useConversations>;
  hasAgenticSpans: boolean;
  hasConversations: boolean;
  onConversationOnboardingDismiss: () => void;
  onTabChange: (tab: AgentsTableTab) => void;
  searchBar?: React.ReactNode;
}

export function AgentsTable({
  activeTab,
  conversations,
  hasAgenticSpans,
  hasConversations,
  onConversationOnboardingDismiss,
  onTabChange,
  searchBar,
}: AgentsTableProps) {
  if (!hasAgenticSpans) {
    return (
      <Stack gap="md">
        <AgentDataInOtherProjectsAlert />
        <ConversationsOnboarding
          hasAgenticSpans={false}
          onDismiss={onConversationOnboardingDismiss}
        />
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      <Tabs
        aria-label={t('Agent data')}
        value={activeTab}
        onChange={onTabChange}
        size="sm"
      >
        {({TabList}) => (
          <TabList variant="floating">
            <TabList.Item key="conversations">{t('Conversations')}</TabList.Item>
            <TabList.Item key="traces">{t('Traces')}</TabList.Item>
            <TabList.Item key="spans">{t('LLM Calls')}</TabList.Item>
          </TabList>
        )}
      </Tabs>
      {searchBar}
      {activeTab === 'conversations' &&
        (hasConversations ? (
          <ConversationsTable conversations={conversations} />
        ) : (
          <ConversationsOnboarding
            hasAgenticSpans
            onDismiss={onConversationOnboardingDismiss}
          />
        ))}
      {activeTab === 'traces' && (
        <TracesTable agentFilterMode="page-agent" limit={TRACES_TABLE_LIMIT} />
      )}
      {activeTab === 'spans' && <AgentsSpansTable />}
    </Stack>
  );
}

function ConversationsOnboarding({
  hasAgenticSpans,
  onDismiss,
}: {
  hasAgenticSpans: boolean;
  onDismiss: () => void;
}) {
  const project = useOnboardingProject();
  const variant = useAgentTracingOnboardingVariant({page: 'conversations', project});
  return variant === 'agent_handoff' ? (
    <AgentTracingEmptyState
      surface="conversations"
      // Projects that already send agent spans only need a conversation ID.
      setup={hasAgenticSpans ? 'conversation' : 'agent_tracing'}
      onReceived={onDismiss}
    />
  ) : (
    <ConversationOnboarding onDismiss={onDismiss} />
  );
}

/**
 * The onboarding only checks the selected projects, so point people at the
 * projects that already send AI data.
 */
function AgentDataInOtherProjectsAlert() {
  const getLocation = useGetPageFilterLocation();
  const navigate = useNavigate();
  const projectIds = useOtherProjectIdsWithAgentData();

  if (projectIds.length === 0) {
    return null;
  }

  return (
    <Alert
      variant="info"
      trailingItems={
        <Button
          size="xs"
          analyticsEventKey="conversations.onboarding.interaction"
          analyticsEventName="Conversations: Onboarding Interaction"
          analyticsParams={{action: 'view_other_projects'}}
          onClick={() =>
            updateProjects(projectIds, getLocation, navigate, {environments: []})
          }
        >
          {t('View AI data')}
        </Button>
      }
    >
      {tn(
        'AI data was found in %s other project.',
        'AI data was found in %s other projects.',
        projectIds.length
      )}
    </Alert>
  );
}

export function useOtherProjectIdsWithAgentData() {
  const {projects} = useProjects();
  const {selection} = usePageFilters();
  return projects
    .filter(
      p =>
        p.hasAccess &&
        p.hasInsightsAgentMonitoring &&
        !selection.projects.includes(Number(p.id))
    )
    .map(p => Number(p.id));
}

function AgentsSpansTable() {
  return (
    <SpansQueryParamsProvider fields={LLM_CALLS_SAVED_QUERY.fields}>
      <AgentsSpansTableContent />
    </SpansQueryParamsProvider>
  );
}

function AgentsSpansTableContent() {
  const query = useCombinedQuery(LLM_CALLS_SAVED_QUERY.query, LLM_CALLS_DEFAULT_SEARCH);
  const spansTableResult = useExploreSpansTable({
    query,
    limit: SPANS_TABLE_LIMIT,
    enabled: true,
  });
  const {result} = spansTableResult;
  const cursor = useQueryParamsCursor();
  const count = useSpansTableCount({aggregate: 'count(span.duration)', query});
  const {
    attributes: {boolean: booleanTags, number: numberTags, string: stringTags},
    fieldTypes: validatedFieldTypes,
  } = useValidatedSpansTabColumns(Tab.SPAN);

  return (
    <SpansTable
      booleanTags={booleanTags}
      emptyMessage={<TableNoDataPanel />}
      numberTags={numberTags}
      paginationCaption={getTableCountCaption({
        count,
        cursor,
        // While a page loads, the result still holds the rows of the previous one
        pageLength: result.isPlaceholderData ? 0 : (result.data?.length ?? 0),
      })}
      spansTableResult={spansTableResult}
      stringTags={stringTags}
      validatedFieldTypes={validatedFieldTypes}
    />
  );
}
