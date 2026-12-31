import {useCallback, useMemo} from 'react';

import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {MessageBubble} from 'sentry/views/explore/conversations/utils/conversationMessages';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';

import {useFocusedToolSpan} from './useFocusedToolSpan';

interface UseConversationSelectionOptions {
  isLoading: boolean;
  nodes: AITraceSpanNode[];
  focusedTool?: string | null;
  onSelectSpan?: (spanId: string, message?: MessageBubble) => void;
  selectedSpanId?: string | null;
}

/**
 * Resolves explicit span selection and handles focused-tool links and user clicks.
 */
export function useConversationSelection({
  nodes,
  selectedSpanId,
  onSelectSpan,
  focusedTool,
  isLoading,
}: UseConversationSelectionOptions) {
  const organization = useOrganization();

  const handleSpanFound = useCallback(
    (spanId: string) => {
      onSelectSpan?.(spanId);
    },
    [onSelectSpan]
  );

  useFocusedToolSpan({
    nodes,
    focusedTool: focusedTool ?? null,
    isLoading,
    onSpanFound: handleSpanFound,
  });

  // Fired here (the user-click funnel for both the transcript and timeline tabs)
  // rather than in onSelectSpan, which is also invoked by programmatic selection.
  const handleSelectNode = useCallback(
    (node: AITraceSpanNode, message?: MessageBubble) => {
      trackAnalytics('conversations.detail.select-span', {organization});
      onSelectSpan?.(node.id, message);
    },
    [onSelectSpan, organization]
  );

  const selectedNode = useMemo(
    () => nodes.find(node => node.id === selectedSpanId),
    [nodes, selectedSpanId]
  );

  return {selectedNode, handleSelectNode};
}
