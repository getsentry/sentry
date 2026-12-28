import {Fragment, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';
import {parseAsStringLiteral, useQueryStates} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';

import {
  type CollapsibleExpandAll,
  CollapsibleExpandAllContext,
} from 'sentry/components/ai/chat/collapsibleContent';
import {EmptyMessage} from 'sentry/components/emptyMessage';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {
  useConversation,
  type UseConversationsOptions,
} from 'sentry/views/explore/conversations/hooks/useConversation';
import {useConversationScrollRestoration} from 'sentry/views/explore/conversations/hooks/useConversationScrollRestoration';
import {useConversationSelection} from 'sentry/views/explore/conversations/hooks/useConversationSelection';
import type {
  ConversationMessage,
  MessageBubble,
} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {AiSpanTimeline} from 'sentry/views/insights/pages/agents/components/aiSpanTimeline';
import {getDefaultSelectedNode} from 'sentry/views/insights/pages/agents/utils/getDefaultSelectedNode';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import {ConversationContentLayout} from './conversationLayout';
import {
  CONVERSATION_SPAN_DETAIL_TABS,
  ConversationSpanDetail,
  MESSAGE_DETAIL_TAB,
} from './conversationSpanDetail';
import {JumpToEndButton} from './jumpToEndButton';
import {MessagesPanel} from './messagesPanel';
import {TranscriptSearch} from './transcriptSearch';

// The transcript fills the height below its search bar, so it always overflows by
// about the bar's height.
const AT_END_MARGIN_PX = 64;

export type ConversationViewTab = 'transcript' | 'timeline';

export const CONVERSATION_VIEW_TABS: readonly ConversationViewTab[] = [
  'transcript',
  'timeline',
];

interface ConversationViewContentProps {
  activeTab: ConversationViewTab;
  conversation: UseConversationsOptions;
  expandAll?: CollapsibleExpandAll | null;
  focusedTool?: string | null;
  /** The transcript, for a page that already built it. Passed to `MessagesPanel`. */
  messages?: ConversationMessage[];
  onDeselectSpan?: () => void;
  onSelectSpan?: (spanId: string, message?: MessageBubble) => void;
  onViewTimeline?: () => void;
  selectedMessage?: MessageBubble | null;
  selectedSpanId?: string | null;
}

export function ConversationViewContent({
  conversation,
  messages,
  activeTab,
  selectedSpanId,
  selectedMessage = null,
  onSelectSpan,
  onDeselectSpan,
  onViewTimeline,
  focusedTool,
  expandAll = null,
}: ConversationViewContentProps) {
  const isTimeline = activeTab === 'timeline';

  const {
    nodes,
    nodeTraceMap,
    canAutoFetchNextPage,
    hasNextPage,
    hasReachedPageLimit,
    isLoading,
    isFetchingNextPage,
    error,
    loadedPageCount,
    loadNextPage,
    loadRemainingPages,
    isNextPageError,
  } = useConversation({...conversation, autoFetchAll: false});

  const [detailState, setDetailState] = useQueryStates(
    {detailTab: parseAsStringLiteral(CONVERSATION_SPAN_DETAIL_TABS).withDefault('input')},
    {history: 'replace'}
  );

  const handleSelectSpan = useCallback(
    (spanId: string, message?: MessageBubble) => {
      onSelectSpan?.(spanId, message);
      if (message) {
        setDetailState({detailTab: MESSAGE_DETAIL_TAB[message]});
      }
    },
    [onSelectSpan, setDetailState]
  );

  const {selectedNode, handleSelectNode} = useConversationSelection({
    nodes,
    selectedSpanId,
    onSelectSpan: handleSelectSpan,
    focusedTool,
    isLoading,
  });
  const needsMoreSelectionData = Boolean(
    (selectedSpanId && !selectedNode) || focusedTool
  );
  const hasUnresolvedSelection = !selectedNode && needsMoreSelectionData;

  // The timeline opens on its first span by default; the transcript opens on
  // nothing. This default is view-local (never written to the URL) so returning
  // to the transcript only keeps a span open when one was selected manually.
  const defaultTimelineNode = useMemo(() => getDefaultSelectedNode(nodes), [nodes]);
  const [timelineDefaultDismissed, setTimelineDefaultDismissed] = useState(false);

  // Re-show the timeline default each time the user enters the timeline tab.
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setTimelineDefaultDismissed(false);
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [activeTab]);

  const showTimelineDefault =
    isTimeline && !timelineDefaultDismissed && !hasUnresolvedSelection;
  const displayedNode =
    selectedNode ?? (showTimelineDefault ? defaultTimelineNode : undefined);

  // Each tab keeps its own scroll position in the shared content container; a
  // selected span is scrolled into view instead when switching tabs. This keys
  // off the sticky (URL) selection, not `displayedNode`: the timeline's
  // view-local default span is not a real selection, so entering the timeline
  // restores its saved offset rather than snapping to that default.
  const {scrollContainerRef: contentRef, centerOnSelect} =
    useConversationScrollRestoration({
      activeTab,
      selectedNodeId: selectedNode?.id ?? null,
    });

  const endRef = useRef<HTMLDivElement>(null);
  // Null until the observer first reports, so the jump button doesn't flash.
  const [isAtEnd, setIsAtEnd] = useState<boolean | null>(null);

  useEffect(() => {
    const end = endRef.current;
    if (!end) {
      return;
    }

    const observer = new IntersectionObserver(
      entries => {
        // A long render can queue several entries; the last one is current.
        const isIntersecting = entries.at(-1)?.isIntersecting ?? false;
        setIsAtEnd(isIntersecting);
        if (isIntersecting && !isNextPageError) {
          loadNextPage();
        }
      },
      {root: contentRef.current, rootMargin: `0px 0px ${AT_END_MARGIN_PX}px 0px`}
    );
    observer.observe(end);
    return () => observer.disconnect();
  }, [contentRef, isNextPageError, loadNextPage]);

  useEffect(() => {
    if (!isLoading && canAutoFetchNextPage && needsMoreSelectionData) {
      loadNextPage();
    }
  }, [canAutoFetchNextPage, isLoading, loadNextPage, needsMoreSelectionData]);

  // Search selects each match as the user steps through them. A sheet would
  // cover the search bar, so it stays closed until the user taps the match.
  const [searchedSpanId, setSearchedSpanId] = useState<string | null>(null);
  const sheetNode = selectedNode?.id === searchedSpanId ? undefined : selectedNode;

  const handleSelectAndOpenDetail = useCallback(
    (node: AITraceSpanNode, message?: MessageBubble) => {
      setTimelineDefaultDismissed(false);
      setSearchedSpanId(null);
      handleSelectNode(node, message);
    },
    [handleSelectNode]
  );

  const handleCloseDetail = useCallback(() => {
    // Dismiss the timeline default and clear any sticky selection so the pane
    // closes on both tabs and does not spring back to the default.
    setTimelineDefaultDismissed(true);
    setDetailState({detailTab: null});
    onDeselectSpan?.();
  }, [onDeselectSpan, setDetailState]);

  const isEmptyConversation = !isLoading && !hasNextPage && nodes.length === 0;

  useEffect(() => {
    if (!error && isEmptyConversation) {
      Sentry.captureMessage('User landed on empty conversation detail page', {
        level: 'warning',
      });
    }
  }, [error, isEmptyConversation]);

  const isTranscript = !isTimeline;
  const isDetailLoading =
    hasUnresolvedSelection && (isLoading || canAutoFetchNextPage || isFetchingNextPage);

  if (error) {
    return <EmptyMessage>{t('Failed to load conversation')}</EmptyMessage>;
  }

  if (isEmptyConversation) {
    return <EmptyMessage>{t('No AI spans found in this conversation')}</EmptyMessage>;
  }

  return (
    <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
      <ConversationContentLayout
        contentRef={contentRef}
        leftPadding={isTranscript ? '0' : 'md'}
        left={
          <Fragment>
            {isTranscript && onSelectSpan && (
              <TranscriptSearch
                key={conversation.conversationId}
                rootRef={contentRef}
                canLoadMore={canAutoFetchNextPage}
                hasReachedPageLimit={hasReachedPageLimit}
                isLoadingMore={isLoading || isFetchingNextPage}
                loadMore={loadNextPage}
                onSelectMatch={({spanId, range, message}) => {
                  centerOnSelect(spanId, range);
                  setSearchedSpanId(spanId);
                  handleSelectSpan(spanId, message);
                }}
              />
            )}
            {isTranscript ? (
              <CollapsibleExpandAllContext value={expandAll}>
                <MessagesPanel
                  isLoading={isLoading}
                  nodes={nodes}
                  messages={messages}
                  nodeTraceMap={nodeTraceMap}
                  selectedNodeId={displayedNode?.id ?? null}
                  selectedMessage={selectedMessage}
                  onSelectNode={handleSelectAndOpenDetail}
                  onViewTimeline={onViewTimeline}
                />
              </CollapsibleExpandAllContext>
            ) : (
              <AiSpanTimeline
                isLoading={isLoading}
                nodes={nodes}
                selectedNodeKey={displayedNode?.id ?? ''}
                onSelectNode={handleSelectAndOpenDetail}
                compressGaps
              />
            )}
            <Container ref={endRef} height="1px" />
            {((hasNextPage && !hasReachedPageLimit) || isFetchingNextPage) && (
              <Flex align="center" justify="center" minHeight="120px">
                {isNextPageError ? (
                  <Button size="sm" onClick={loadNextPage}>
                    {t('Retry')}
                  </Button>
                ) : (
                  <LoadingIndicator size={24} />
                )}
              </Flex>
            )}
            {!isLoading && (
              <JumpToEndButton
                key={`jump-to-end:${conversation.conversationId}`}
                canLoadMore={canAutoFetchNextPage}
                isAtEnd={isAtEnd}
                loadedPageCount={loadedPageCount}
                loadRemainingPages={loadRemainingPages}
                scrollContainerRef={contentRef}
              />
            )}
          </Fragment>
        }
        onCloseDetail={handleCloseDetail}
        renderDetail={({isSheet}) => {
          // Show the detail once a span is resolved: a deep link or manual
          // selection (either tab), or the timeline's default span. A sheet
          // covers the timeline, so it skips the default. While loading, only
          // the deep-linked skeleton is known.
          const node = isSheet ? sheetNode : displayedNode;
          return isDetailLoading || node ? (
            <ConversationSpanDetail
              embedded={isSheet}
              isLoading={isDetailLoading}
              scrollResetKey={activeTab}
              node={node}
              traceId={node ? (nodeTraceMap.get(node.id) ?? '') : ''}
              activeTab={detailState.detailTab}
              onTabChange={detailTab => setDetailState({detailTab})}
              onClose={handleCloseDetail}
            />
          ) : null;
        }}
      />
    </TraceStateProvider>
  );
}
