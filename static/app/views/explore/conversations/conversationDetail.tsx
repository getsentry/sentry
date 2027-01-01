import {
  Fragment,
  useCallback,
  useEffect,
  useEffectEvent,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import type {CollapsibleExpandAll} from 'sentry/components/ai/chat/collapsibleContent';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {decodeScalar} from 'sentry/utils/queryString';
import {parseAsUtcDateTime} from 'sentry/utils/url/parseAsUtcDateTime';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {ViewportConstrainedPage} from 'sentry/views/explore/components/viewportConstrainedPage';

import {ConversationsBreadcrumbs} from './components/conversationsBreadcrumbs';
import {ConversationSummary} from './components/conversationSummary';
import {
  CONVERSATION_VIEW_TABS,
  ConversationViewContent,
  type ConversationViewTab,
} from './components/conversationView';
import {ExpandAllButton} from './components/expandAllButton';
import {ExportTranscriptButton} from './components/exportTranscriptButton';
import {useConversation} from './hooks/useConversation';
import {useSubConversations} from './hooks/useSubConversations';
import {
  attachSubConversations,
  extractMessagesFromNodes,
  hasCapturedMessageContent,
  MESSAGE_BUBBLES,
  type MessageBubble,
} from './utils/conversationMessages';
import {parseConversationTree} from './utils/conversationTree';
import {getConversationsListUrl} from './utils/urlParams';

function useConversationDetailQueryState() {
  return useQueryStates(
    {
      spanId: parseAsString,
      message: parseAsStringLiteral(MESSAGE_BUBBLES),
      focusedTool: parseAsString,
      start: parseAsUtcDateTime,
      end: parseAsUtcDateTime,
      tab: parseAsStringLiteral(CONVERSATION_VIEW_TABS),
    },
    {history: 'replace'}
  );
}

export default function ConversationDetailPage() {
  const organization = useOrganization();
  const {conversationId} = useParams<{conversationId: string}>();
  const [queryState, setQueryState] = useConversationDetailQueryState();

  // Read the time window from the URL rather than the page filters: on in-app
  // navigation from the list, the page filters still hold the list's selection
  // when the first request is made.
  const {start, end} = queryState;
  const startTimestamp = start?.getTime();
  const endTimestamp = end?.getTime();
  const conversation = useMemo(
    () => ({conversationId, startTimestamp, endTimestamp}),
    [conversationId, startTimestamp, endTimestamp]
  );
  const {
    classifiers,
    conversationTree,
    stats,
    nodes,
    nodeTraceMap,
    isLoading,
    hasNextPage,
    hasReachedPageLimit,
    title,
    user,
  } = useConversation({...conversation, autoFetchAll: false});
  const tree = useMemo(
    () => parseConversationTree(conversationTree, conversationId),
    [conversationTree, conversationId]
  );
  const projectId = useMemo(
    () => nodes.find(node => node.projectId !== undefined)?.projectId,
    [nodes]
  );
  const subConversations = useSubConversations({
    tree: tree?.tree,
    projectId,
    startTimestamp: stats?.startTimestamp,
    endTimestamp: stats?.endTimestamp,
  });
  const [expandAll, setExpandAll] = useState<CollapsibleExpandAll | null>(null);
  // The page stays mounted when moving to another conversation.
  const [expandAllConversationId, setExpandAllConversationId] = useState(conversationId);
  if (conversationId !== expandAllConversationId) {
    setExpandAllConversationId(conversationId);
    setExpandAll(null);
  }
  const toggleExpandAll = () =>
    setExpandAll(previous => ({requestId: Symbol('expand-all'), open: !previous?.open}));

  const messages = useMemo(
    () =>
      attachSubConversations(
        extractMessagesFromNodes(nodes),
        subConversations.subConversations,
        nodes,
        {hasMoreSpans: hasNextPage && !hasReachedPageLimit}
      ),
    [nodes, subConversations.subConversations, hasNextPage, hasReachedPageLimit]
  );
  const isInitialLoading = isLoading && nodes.length === 0;

  // Without an explicit tab, open the transcript only when the SDK captured
  // messages; otherwise it holds just placeholders and the timeline is more
  // useful. Decided once per conversation from its first page, so loading more
  // spans never switches the tab under the user.
  const [defaultTab, setDefaultTab] = useState<{
    conversationId: string;
    tab: ConversationViewTab;
  } | null>(null);
  if (!isInitialLoading && defaultTab?.conversationId !== conversationId) {
    setDefaultTab({
      conversationId,
      tab: hasCapturedMessageContent(messages) ? 'transcript' : 'timeline',
    });
  }
  // Until the first page decides the default, show neither tab, so an
  // uncaptured conversation doesn't flash the transcript before the timeline.
  const isDefaultTabPending =
    !queryState.tab && defaultTab?.conversationId !== conversationId;
  const activeTab: ConversationViewTab =
    queryState.tab ??
    (defaultTab?.conversationId === conversationId ? defaultTab.tab : 'transcript');

  const projectSlug = useMemo(
    () => nodes.find(node => node.projectSlug)?.projectSlug,
    [nodes]
  );
  const {projects} = useProjects({slugs: projectSlug ? [projectSlug] : []});
  const project = projectSlug
    ? (projects.find(p => p.slug === projectSlug) ?? {slug: projectSlug})
    : undefined;

  const location = useLocation();
  const referrer = decodeScalar(location.query.referrer) ?? null;
  const trackPageView = useEffectEvent(() =>
    trackAnalytics('conversations.detail.page-view', {organization, referrer})
  );
  useEffect(() => {
    trackPageView();
    // Once per conversation, not again when its URL changes otherwise.
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [conversationId]);

  // Once per conversation in a tree, when its sub-conversations are known: how many
  // conversations use trees, and how deep and wide they get.
  const isTreeLoaded =
    tree !== null && !subConversations.isLoading && !subConversations.isError;
  const trackTreeView = useEffectEvent(() => {
    if (tree) {
      trackAnalytics('conversations.detail.tree-view', {
        organization,
        depth: tree.ancestorIds.length,
        child_count: subConversations.subConversations.length,
        has_more_children: subConversations.hasMore,
      });
    }
  });
  useEffect(() => {
    if (isTreeLoaded) {
      trackTreeView();
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [conversationId, isTreeLoaded]);

  const handleSelectSpan = useCallback(
    (spanId: string, message?: MessageBubble) => {
      setQueryState({spanId, message: message ?? null, focusedTool: null});
    },
    [setQueryState]
  );

  const handleDeselectSpan = useCallback(() => {
    setQueryState({spanId: null, message: null, focusedTool: null});
  }, [setQueryState]);

  const handleTabChange = useCallback(
    (tab: ConversationViewTab) => {
      if (tab !== activeTab) {
        trackAnalytics('conversations.detail.tab-switch', {
          organization,
          fromTab: activeTab,
          toTab: tab,
        });
      }
      setQueryState({tab});
    },
    [organization, activeTab, setQueryState]
  );

  const handleViewTimeline = useCallback(() => {
    handleTabChange('timeline');
  }, [handleTabChange]);

  return (
    <ViewportConstrainedPage background="secondary">
      <ConversationsBreadcrumbs
        conversationId={conversationId}
        ancestorIds={tree?.ancestorIds}
        projectId={projectId}
      />
      <ConversationSummary
        classifiers={classifiers}
        stats={stats}
        nodes={nodes}
        nodeTraceMap={nodeTraceMap}
        conversationId={conversationId}
        title={title}
        user={user}
        project={project}
        hasMoreSpans={hasNextPage}
        isLoading={isInitialLoading}
      />
      <Stack flex={1} minHeight="0" overflow="hidden" padding="xl" gap="xl">
        <Flex flexShrink={0} align="center" justify="between" gap="md">
          {isDefaultTabPending ? (
            <Placeholder width="180px" height="32px" />
          ) : (
            <Tabs
              aria-label={t('Conversation details')}
              value={activeTab}
              onChange={handleTabChange}
            >
              {({TabList}) => (
                <TabList variant="floating">
                  <TabList.Item key="transcript">{t('Transcript')}</TabList.Item>
                  <TabList.Item key="timeline">{t('Timeline')}</TabList.Item>
                </TabList>
              )}
            </Tabs>
          )}
          {activeTab === 'transcript' && messages.length > 0 && (
            <Flex align="center" gap="sm">
              {subConversations.isError && (
                <Fragment>
                  <Text size="sm" variant="muted">
                    {t('Failed to load sub-conversations.')}
                  </Text>
                  <Button size="xs" onClick={() => subConversations.refetch()}>
                    {t('Retry')}
                  </Button>
                </Fragment>
              )}
              {subConversations.hasMore && subConversations.search && (
                <LinkButton
                  size="xs"
                  to={getConversationsListUrl(organization.slug, {
                    ...subConversations.search,
                    projects: projectId === undefined ? undefined : [projectId],
                    referrer: 'conversation-tree-children',
                  })}
                >
                  {t('All sub-conversations')}
                </LinkButton>
              )}
              <ExpandAllButton
                isExpanded={expandAll?.open ?? false}
                onToggle={toggleExpandAll}
              />
              <ExportTranscriptButton
                conversation={conversation}
                subConversations={subConversations.subConversations}
              />
            </Flex>
          )}
        </Flex>
        <ConversationViewContainer>
          {isDefaultTabPending ? (
            <Flex flex={1} align="center" justify="center">
              <LoadingIndicator />
            </Flex>
          ) : (
            <ConversationViewContent
              conversation={conversation}
              messages={messages}
              activeTab={activeTab}
              selectedSpanId={queryState.spanId}
              selectedMessage={queryState.message}
              onSelectSpan={handleSelectSpan}
              onDeselectSpan={handleDeselectSpan}
              onViewTimeline={handleViewTimeline}
              focusedTool={queryState.focusedTool}
              expandAll={expandAll}
            />
          )}
        </ConversationViewContainer>
      </Stack>
    </ViewportConstrainedPage>
  );
}

function ConversationViewContainer({children}: {children: ReactNode}) {
  return (
    <Container flex={1} minHeight="0" overflow="hidden" display="flex">
      {/*
       * No explicit `height: 100%` here: the parent Container is a flex row
       * with the default `align-items: stretch`, so this pane already fills the
       * available height. A `height: 100%` would resolve against the parent's
       * height, which is indefinite when the app is in its mobile (column)
       * layout — every browser then collapses this subtree to zero height,
       * leaving the conversation detail view blank. (TET-2690)
       */}
      <Flex flex={1} minWidth="0" minHeight="0">
        {children}
      </Flex>
    </Container>
  );
}
