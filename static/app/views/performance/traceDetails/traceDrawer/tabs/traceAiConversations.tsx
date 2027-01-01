import {Fragment, useCallback, useMemo, useState} from 'react';

import {LinkButton} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tabs} from '@sentry/scraps/tabs';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  ConversationLeftPanel,
  ConversationSplitLayout,
} from 'sentry/views/explore/conversations/components/conversationLayout';
import {
  ConversationSpanDetail,
  type DetailTab,
  MESSAGE_DETAIL_TAB,
} from 'sentry/views/explore/conversations/components/conversationSpanDetail';
import {ConversationAggregatesBar} from 'sentry/views/explore/conversations/components/conversationSummary';
import {
  MessagesPanel,
  MessagesPanelSkeleton,
} from 'sentry/views/explore/conversations/components/messagesPanel';
import {useConversation} from 'sentry/views/explore/conversations/hooks/useConversation';
import {useConversationSelection} from 'sentry/views/explore/conversations/hooks/useConversationSelection';
import {getConversationDisplayId} from 'sentry/views/explore/conversations/utils/conversationDisplayId';
import type {MessageBubble} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {getTimeBoundsFromNodes} from 'sentry/views/explore/conversations/utils/timeBounds';
import {getConversationDetailUrl} from 'sentry/views/explore/conversations/utils/urlParams';
import {getStringAttr} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {SpanFields} from 'sentry/views/insights/types';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import {AiSpansSplitView} from './traceAiSpans';

interface TraceAiConversationsProps {
  allAiNodes: AITraceSpanNode[];
  conversationIds: string[];
  traceSlug: string;
}

type SubTab = 'timeline' | 'transcript';

interface TranscriptSelection {
  spanId: string;
  message?: MessageBubble;
}

export function TraceAiConversations(props: TraceAiConversationsProps) {
  return <TraceAiConversationsContent key={props.traceSlug} {...props} />;
}

function TraceAiConversationsContent({
  conversationIds,
  allAiNodes,
  traceSlug,
}: TraceAiConversationsProps) {
  const organization = useOrganization();
  const [activeSubTab, setActiveSubTab] = useState<SubTab>('timeline');
  const [selectedConversationId, setSelectedConversationId] = useState<string>(
    () => conversationIds[0] ?? ''
  );
  const [showAllAiSpans, setShowAllAiSpans] = useState(true);
  const [selection, setSelection] = useState<TranscriptSelection | null>(null);

  // Fall back to the first conversation if the selection is stale (e.g. the
  // trace changed and no longer contains the previously selected conversation).
  const activeConversationId = conversationIds.includes(selectedConversationId)
    ? selectedConversationId
    : (conversationIds[0] ?? '');
  const isSingleConversationTrace =
    conversationIds.length === 1 &&
    allAiNodes.every(node => getStringAttr(node, SpanFields.GEN_AI_CONVERSATION_ID));
  const isTimelineScoped =
    isSingleConversationTrace ||
    (!showAllAiSpans && conversationIds.includes(selectedConversationId));
  const activeTimelineConversationId = isTimelineScoped ? activeConversationId : null;
  const isConversationScoped =
    activeSubTab === 'transcript'
      ? Boolean(activeConversationId)
      : Boolean(activeTimelineConversationId);
  const isSelectDisabled = activeSubTab === 'transcript' && conversationIds.length === 1;

  const handleTabChange = (key: SubTab) => {
    setActiveSubTab(key);
    setSelection(null);
  };

  const handleConversationChange = (id: string) => {
    setSelectedConversationId(id);
    setSelection(null);
  };

  const handleSelectSpan = useCallback((spanId: string, message?: MessageBubble) => {
    setSelection({spanId, message});
  }, []);

  const traceTimeBounds = useMemo(() => getTimeBoundsFromNodes(allAiNodes), [allAiNodes]);

  const selectedTraceAiNodes = useMemo(
    () =>
      activeTimelineConversationId
        ? allAiNodes.filter(
            node =>
              getStringAttr(node, SpanFields.GEN_AI_CONVERSATION_ID) ===
              activeTimelineConversationId
          )
        : allAiNodes,
    [allAiNodes, activeTimelineConversationId]
  );

  const {
    nodes: conversationNodes,
    nodeTraceMap: conversationNodeTraceMap,
    isLoading: isConversationLoading,
    error,
  } = useConversation({conversationId: activeConversationId, ...traceTimeBounds});

  const localNodeTraceMap = useMemo(
    () => new Map(allAiNodes.map(node => [node.id, traceSlug])),
    [allAiNodes, traceSlug]
  );
  const hasActiveConversation = Boolean(activeConversationId);
  const traceNodes = useMemo(
    () =>
      hasActiveConversation
        ? conversationNodes.filter(
            node => conversationNodeTraceMap.get(node.id) === traceSlug
          )
        : allAiNodes,
    [
      allAiNodes,
      conversationNodes,
      conversationNodeTraceMap,
      hasActiveConversation,
      traceSlug,
    ]
  );
  const nodeTraceMap = hasActiveConversation
    ? conversationNodeTraceMap
    : localNodeTraceMap;
  const isLoading = hasActiveConversation && isConversationLoading;

  const conversationOptions = useMemo(
    () => conversationIds.map(id => ({value: id, label: getConversationDisplayId(id)})),
    [conversationIds]
  );
  // A numeric select key represents the scope, not a synthetic conversation ID.
  const timelineOptions = [{value: 0, label: t('All AI spans')}, ...conversationOptions];

  const conversationUrl = isConversationScoped
    ? getConversationDetailUrl(organization.slug, {
        conversationId: activeConversationId,
        referrer: 'trace-view',
        ...(selection && activeSubTab === 'transcript'
          ? {
              ...selection,
              detailTab: selection.message && MESSAGE_DETAIL_TAB[selection.message],
            }
          : {}),
      })
    : null;

  return (
    <Flex flex="1" minHeight="0" borderColor="primary" radius="md" overflow="hidden">
      <Stack flex="1" minWidth="0">
        <Stack minHeight="0" flex="1">
          {tabsRootProps => (
            <Tabs
              aria-label={t('AI conversation spans')}
              value={activeSubTab}
              onChange={handleTabChange}
              {...tabsRootProps}
            >
              {({TabList, TabPanels}) => (
                <Fragment>
                  <Flex
                    direction="row"
                    justify="between"
                    align="center"
                    gap="md"
                    padding="0 lg"
                    borderBottomColor="primary"
                  >
                    <Flex align="center" gap="md" minWidth="0" flex="1">
                      {conversationIds.length > 0 && !isSingleConversationTrace && (
                        <CompactSelect<string | number>
                          size="xs"
                          disabled={isSelectDisabled}
                          value={
                            activeSubTab === 'timeline'
                              ? (activeTimelineConversationId ?? 0)
                              : activeConversationId
                          }
                          options={
                            activeSubTab === 'timeline'
                              ? timelineOptions
                              : conversationOptions
                          }
                          onChange={option => {
                            if (typeof option.value === 'string') {
                              if (activeSubTab === 'timeline') {
                                setShowAllAiSpans(false);
                              }
                              handleConversationChange(option.value);
                            } else {
                              setShowAllAiSpans(true);
                              setSelection(null);
                            }
                          }}
                          trigger={triggerProps => (
                            <OverlayTrigger.Button
                              {...triggerProps}
                              size="xs"
                              prefix={
                                activeSubTab === 'timeline'
                                  ? t('Scope')
                                  : t('Conversation')
                              }
                              tooltipProps={{
                                title: isSelectDisabled
                                  ? t(
                                      'This trace has only one conversation. AI spans outside it are shown in the Timeline.'
                                    )
                                  : undefined,
                              }}
                            />
                          )}
                        />
                      )}
                      <TabList outerWrapStyles={{flex: 1}}>
                        <TabList.Item key="transcript">{t('Transcript')}</TabList.Item>
                        <TabList.Item key="timeline">{t('Timeline')}</TabList.Item>
                      </TabList>
                    </Flex>
                    {conversationUrl && (
                      <LinkButton size="xs" to={conversationUrl}>
                        {t('Show full conversation')}
                      </LinkButton>
                    )}
                  </Flex>
                  {isConversationScoped && (
                    <TraceConversationHeader
                      conversationId={activeConversationId}
                      nodes={traceNodes}
                      isLoading={isLoading}
                    />
                  )}
                  <Stack flex="1" minHeight="0" padding="0">
                    {layoutProps => (
                      <TabPanels {...layoutProps}>
                        <TabPanels.Item key="transcript">
                          <TraceConversationTranscript
                            nodes={traceNodes}
                            nodeTraceMap={nodeTraceMap}
                            isLoading={isLoading}
                            error={error}
                            selectedSpanId={selection?.spanId ?? null}
                            selectedMessage={selection?.message ?? null}
                            onSelectSpan={handleSelectSpan}
                            onDeselectSpan={() => setSelection(null)}
                          />
                        </TabPanels.Item>
                        <TabPanels.Item key="timeline">
                          <AiSpansSplitView
                            nodes={selectedTraceAiNodes}
                            traceSlug={traceSlug}
                          />
                        </TabPanels.Item>
                      </TabPanels>
                    )}
                  </Stack>
                </Fragment>
              )}
            </Tabs>
          )}
        </Stack>
      </Stack>
    </Flex>
  );
}

function TraceConversationHeader({
  conversationId,
  nodes,
  isLoading,
}: {
  conversationId: string;
  isLoading: boolean;
  nodes: AITraceSpanNode[];
}) {
  return (
    <Container padding="md lg" borderBottomColor="primary">
      <ConversationAggregatesBar
        nodes={nodes}
        conversationId={conversationId}
        isLoading={isLoading}
      />
    </Container>
  );
}

function TraceConversationTranscript({
  nodes,
  nodeTraceMap,
  isLoading,
  error,
  selectedSpanId,
  selectedMessage,
  onSelectSpan,
  onDeselectSpan,
}: {
  error: boolean;
  isLoading: boolean;
  nodeTraceMap: Map<string, string>;
  nodes: AITraceSpanNode[];
  onDeselectSpan: () => void;
  onSelectSpan: (spanId: string, message?: MessageBubble) => void;
  selectedMessage: MessageBubble | null;
  selectedSpanId: string | null;
}) {
  const [detailTab, setDetailTab] = useState<DetailTab>('input');

  const handleSelectSpan = useCallback(
    (spanId: string, message?: MessageBubble) => {
      onSelectSpan(spanId, message);
      if (message) {
        setDetailTab(MESSAGE_DETAIL_TAB[message]);
      }
    },
    [onSelectSpan]
  );

  const {selectedNode, handleSelectNode} = useConversationSelection({
    nodes,
    selectedSpanId,
    onSelectSpan: handleSelectSpan,
    isLoading,
  });

  if (isLoading) {
    return <MessagesPanelSkeleton />;
  }

  if (error) {
    return <EmptyState title={t('Failed to load conversation')} padding="3xl" />;
  }

  if (nodes.length === 0) {
    return (
      <EmptyState
        title={t('No chat messages in this portion of the conversation')}
        padding="3xl"
      />
    );
  }

  return (
    <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
      <ConversationSplitLayout
        sizeStorageKey="trace-conversation-split-size"
        left={
          <ConversationLeftPanel>
            <Flex flex="1" minHeight="0" overflowY="auto">
              <MessagesPanel
                nodes={nodes}
                selectedNodeId={selectedNode?.id ?? null}
                selectedMessage={selectedMessage}
                onSelectNode={handleSelectNode}
              />
            </Flex>
          </ConversationLeftPanel>
        }
        isDetailOpen={Boolean(selectedNode)}
        onCloseDetail={onDeselectSpan}
        right={isSheet =>
          selectedNode ? (
            <ConversationSpanDetail
              node={selectedNode}
              traceId={nodeTraceMap.get(selectedNode.id) ?? ''}
              activeTab={detailTab}
              onTabChange={setDetailTab}
              onClose={isSheet ? onDeselectSpan : undefined}
              embedded
            />
          ) : (
            <EmptyState title={t('Select a span to see its details')} padding="3xl" />
          )
        }
      />
    </TraceStateProvider>
  );
}
