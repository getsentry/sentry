import {createContext, memo, useCallback, useContext, useEffect, useMemo} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import * as Sentry from '@sentry/react';

import {Button} from '@sentry/scraps/button';
import {MessageRow} from '@sentry/scraps/chat';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {CollapsibleChatRow} from 'sentry/components/ai/chat/collapsibleContent';
import {
  AssistantMessageBlock,
  UserMessageBlock,
} from 'sentry/components/ai/chat/messageBlock';
import {
  TURN_META_WIDTH,
  TurnMeta,
  TurnMetaValue,
} from 'sentry/components/ai/chat/turnMeta';
import {Count} from 'sentry/components/count';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {formatBytesBase10} from 'sentry/utils/bytes/formatBytesBase10';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useSelectionOpenState} from 'sentry/views/explore/conversations/hooks/useSelectionOpenState';
import {
  callContainsNode,
  type ConversationMessage,
  extractMessagesFromNodes,
  getConversationSystemPrompt,
  isSubAgentCall,
  isSubConversationCall,
  type MessageBubble,
  messageContainsNode,
  NOT_REPORTED,
  someMessageDeep,
} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {getConversationTraceUrl} from 'sentry/views/explore/conversations/utils/conversationTraceUrl';
import {LLMCosts} from 'sentry/views/insights/pages/agents/components/llmCosts';
import {ScrubbedText} from 'sentry/views/insights/pages/agents/components/scrubbedText';
import {EMPTY_TEXT_CONTENT} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {
  getNumberAttr,
  getStringAttr,
  hasError,
} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {getAiInstrumentationDocsLink} from 'sentry/views/insights/pages/agents/utils/docsLinks';
import {getEvaluationPreview} from 'sentry/views/insights/pages/agents/utils/evaluation';
import {getExtractionPreview} from 'sentry/views/insights/pages/agents/utils/extraction';
import {getToolOutputBytes} from 'sentry/views/insights/pages/agents/utils/getToolOutputBytes';
import {getMemoryPreview} from 'sentry/views/insights/pages/agents/utils/memory';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {SpanFields} from 'sentry/views/insights/types';
import {detectAIContentType} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiContentDetection';
import {AIContentRenderer} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiContentRenderer';

import {ConversationMissingMessagesAlert} from './conversationMissingMessagesAlert';
import {MessageToolCalls} from './messageToolCalls';
import {SubAgentRow, type RenderTranscriptMessages} from './subAgentRow';
import {SubConversationRow} from './subConversationRow';
import {ToolTag} from './toolTag';
import {TranscriptSpanRow} from './transcriptSpanRow';

type SelectNode = (node: AITraceSpanNode, message?: MessageBubble) => void;

// A context so sub-agent transcripts get it without breaking the turns' memoization.
const SelectedBubbleContext = createContext<MessageBubble | null>(null);

interface MessagesPanelProps {
  nodes: AITraceSpanNode[];
  onSelectNode: SelectNode;
  selectedNodeId: string | null;
  isLoading?: boolean;
  /**
   * The transcript of `nodes`, for a caller that already built it. Built here
   * when omitted.
   */
  messages?: ConversationMessage[];
  /**
   * The trace of each node, by node id. When the conversation spans several
   * traces, the transcript marks where each one starts and links to it.
   */
  nodeTraceMap?: Map<string, string>;
  /**
   * Switches the conversation view to the Timeline tab. Surfaced from the
   * empty transcript state when a conversation has no inference spans.
   */
  onViewTimeline?: () => void;
  selectedMessage?: MessageBubble | null;
}

/**
 * Seer Explorer-styled conversation transcript.
 */
export function MessagesPanel({
  nodes,
  selectedNodeId,
  selectedMessage = null,
  onSelectNode,
  onViewTimeline,
  isLoading,
  messages: messagesProp,
  nodeTraceMap,
}: MessagesPanelProps) {
  const messages = useMemo(
    () => messagesProp ?? extractMessagesFromNodes(nodes),
    [messagesProp, nodes]
  );
  const systemPrompt = useMemo(() => getConversationSystemPrompt(nodes), [nodes]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, AITraceSpanNode>();
    for (const node of nodes) {
      map.set(node.id, node);
    }
    return map;
  }, [nodes]);

  const selectedBubble = useMemo(
    () =>
      [selectedMessage, 'assistant' as const, 'user' as const].find(role =>
        someMessageDeep(
          messages,
          message => message.role === role && message.nodeId === selectedNodeId
        )
      ) ?? null,
    [messages, selectedMessage, selectedNodeId]
  );

  if (isLoading) {
    return <MessagesPanelSkeleton />;
  }

  // Inference spans always produce a transcript, with placeholders when their
  // content wasn't captured, so an empty one means there are none.
  if (messages.length === 0) {
    return (
      <PanelContainer>
        <NoInferenceSpansNotice onViewTimeline={onViewTimeline} />
      </PanelContainer>
    );
  }

  const hasNotReportedContent = someMessageDeep(
    messages,
    message => message.content === NOT_REPORTED
  );

  return (
    <PanelContainer>
      {hasNotReportedContent && <NotReportedAlert nodes={nodes} />}
      {systemPrompt && (
        <MessageRow from="assistant" density="line" data-node-id={systemPrompt.node.id}>
          <SystemPromptSection systemPrompt={systemPrompt.prompt} />
        </MessageRow>
      )}
      <SelectedBubbleContext value={selectedBubble}>
        <TranscriptMessages
          messages={messages}
          nodeMap={nodeMap}
          nodeTraceMap={nodeTraceMap}
          selectedNodeId={selectedNodeId}
          onSelectNode={onSelectNode}
        />
      </SelectedBubbleContext>
    </PanelContainer>
  );
}

interface TranscriptMessagesProps {
  messages: ConversationMessage[];
  nodeMap: Map<string, AITraceSpanNode>;
  selectedNodeId: string | null;
  /** Rendered inside a sub-agent row, which already provides the row gutter. */
  nested?: boolean;
  /** See `MessagesPanelProps.nodeTraceMap`. */
  nodeTraceMap?: Map<string, string>;
  /** Omitted for a read-only transcript, such as a sub-conversation's. */
  onSelectNode?: SelectNode;
}

/**
 * The transcript's message list. Also renders a sub-agent's own transcript
 * inside its expanded row.
 */
function TranscriptMessages({
  messages,
  nodeMap,
  selectedNodeId,
  onSelectNode,
  nested = false,
  nodeTraceMap,
}: TranscriptMessagesProps) {
  const selectedBubble = useContext(SelectedBubbleContext);

  // Detect XML once per list so selection re-renders don't re-parse every message.
  const hasXmlByMessageId = useMemo(() => {
    const map = new Map<string, boolean>();
    for (const message of messages) {
      map.set(
        message.id,
        detectAIContentType(message.content).type === 'markdown-with-xml'
      );
    }
    return map;
  }, [messages]);

  const {blocks, hasInterleavedTraces} = useMemo(
    () => groupEventRuns(messages, nodeTraceMap),
    [messages, nodeTraceMap]
  );

  // Interleaved traces get a boundary each time the trace changes, so a trace
  // can start more than once. Report them to learn how common they are.
  useEffect(() => {
    if (hasInterleavedTraces) {
      Sentry.captureMessage('Interleaved traces detected in conversation transcript', {
        level: 'warning',
      });
    }
  }, [hasInterleavedTraces]);

  // Depends only on stable props: callers pass the selection scoped to them, so
  // memoized turns keep bailing out when the selection moves elsewhere.
  const renderNestedMessages = useCallback<RenderTranscriptMessages>(
    (nestedMessages, nestedSelectedNodeId, otherNodeMap) =>
      // Another conversation's spans can't be selected in this one.
      otherNodeMap ? (
        <TranscriptMessages
          nested
          messages={nestedMessages}
          nodeMap={otherNodeMap}
          selectedNodeId={null}
        />
      ) : (
        <TranscriptMessages
          nested
          messages={nestedMessages}
          nodeMap={nodeMap}
          selectedNodeId={nestedSelectedNodeId}
          onSelectNode={onSelectNode}
        />
      ),
    [nodeMap, onSelectNode]
  );

  const List = nested ? NestedMessageList : Stack;

  return (
    // A nested list has no fixed width, so its negative margins widen it on both
    // sides and the rows' meta column lines up with the rows around it.
    <List gap="0" width={nested ? undefined : '100%'}>
      {blocks.map(block => {
        if (block.type === 'trace') {
          return (
            <TraceBoundary
              key={block.key}
              traceId={block.traceId}
              spanId={block.nodeId}
              timestamp={nodeMap.get(block.nodeId)?.startTimestamp}
            />
          );
        }
        const rows = block.items.map(({message, part}) => {
          const key = part ? `${message.id}-${part}` : message.id;
          const hasXmlTags = hasXmlByMessageId.get(message.id) ?? false;

          if (message.role === 'user') {
            return (
              <UserTurn
                key={key}
                message={message}
                node={nodeMap.get(message.nodeId)}
                hasXmlTags={hasXmlTags}
                isSelected={
                  message.nodeId === selectedNodeId && selectedBubble === 'user'
                }
                onSelectNode={onSelectNode}
              />
            );
          }

          if (message.role === 'embedding') {
            return (
              <EmbeddingTurn
                key={key}
                message={message}
                isSelected={message.nodeId === selectedNodeId}
              />
            );
          }

          if (message.role === 'evaluation') {
            return (
              <EvaluationTurn
                key={key}
                message={message}
                node={nodeMap.get(message.nodeId)}
                isSelected={message.nodeId === selectedNodeId}
                onSelectNode={onSelectNode}
              />
            );
          }

          if (message.role === 'extraction') {
            return (
              <ExtractionTurn
                key={key}
                message={message}
                node={nodeMap.get(message.nodeId)}
                isSelected={message.nodeId === selectedNodeId}
                onSelectNode={onSelectNode}
              />
            );
          }

          if (message.role === 'memory') {
            return (
              <MemoryTurn
                key={key}
                message={message}
                node={nodeMap.get(message.nodeId)}
                isSelected={message.nodeId === selectedNodeId}
                onSelectNode={onSelectNode}
              />
            );
          }

          if (message.subAgent) {
            return (
              <MessageRow
                key={key}
                from="assistant"
                density="line"
                data-node-id={message.nodeId}
              >
                <SubAgentRow
                  call={message.subAgent}
                  nodeMap={nodeMap}
                  selectedNodeId={selectedNodeId}
                  renderMessages={renderNestedMessages}
                />
              </MessageRow>
            );
          }

          if (message.subConversation) {
            return (
              <MessageRow key={key} from="assistant" density="line">
                <SubConversationRow
                  call={message.subConversation}
                  renderMessages={renderNestedMessages}
                />
              </MessageRow>
            );
          }

          // Pass each turn only the selection state that concerns it, rather
          // than the shared `selectedNodeId`. A turn's props stay referentially
          // stable when the selection moves to an unrelated turn, so once these
          // rows are memoized only the turns that gain/lose selection re-render.
          const isSelected =
            message.nodeId === selectedNodeId && selectedBubble === 'assistant';
          const selectedToolCallId =
            selectedNodeId !== null &&
            message.toolCalls?.some(call => callContainsNode(call, selectedNodeId))
              ? selectedNodeId
              : null;

          return (
            <AssistantTurn
              key={key}
              message={message}
              hasXmlTags={hasXmlTags}
              isSelected={isSelected}
              selectedToolCallId={selectedToolCallId}
              nodeMap={nodeMap}
              onSelectNode={onSelectNode}
              renderMessages={renderNestedMessages}
              part={part}
            />
          );
        });
        return block.collapse ? (
          <EventRunGroup
            key={block.key}
            items={block.items}
            nodeMap={nodeMap}
            selectedNodeId={selectedNodeId}
          >
            {rows}
          </EventRunGroup>
        ) : (
          rows
        );
      })}
    </List>
  );
}

type TurnPart = 'events' | 'bubble';

interface TranscriptItem {
  message: ConversationMessage;
  /** Set when a turn with text is split around the end of an event run. */
  part?: TurnPart;
}

type TranscriptBlock =
  | {
      /** Set for an event run long enough to collapse. */
      collapse: boolean;
      items: TranscriptItem[];
      key: string;
      type: 'items';
    }
  | {
      key: string;
      /** The first node of the trace in the transcript, for the trace link. */
      nodeId: string;
      traceId: string;
      type: 'trace';
    };

/**
 * Runs with fewer events than this read fine as a plain list; longer runs
 * bury the surrounding messages, so they collapse.
 */
const EVENT_RUN_COLLAPSE_THRESHOLD = 5;

function countEvents({message}: TranscriptItem): number {
  return message.role === 'assistant'
    ? (message.toolCalls?.length ?? 0) + (message.reasoning ? 1 : 0)
    : 1;
}

/**
 * Groups everything between bubbles (tool calls, sub-agents, thinking and
 * standalone spans) into runs. A turn with text is split: its tool calls and
 * thinking end the run, and its bubble follows it.
 *
 * When the messages span several traces, a trace boundary precedes the first
 * message of each trace and ends the run, so a run never crosses traces.
 */
function groupEventRuns(
  messages: ConversationMessage[],
  nodeTraceMap: Map<string, string> | undefined
): {blocks: TranscriptBlock[]; hasInterleavedTraces: boolean} {
  const blocks: TranscriptBlock[] = [];
  let run: TranscriptItem[] = [];
  const pushBlock = (items: TranscriptItem[], collapse: boolean) => {
    const [first] = items;
    if (first) {
      blocks.push({
        type: 'items',
        key: `${first.message.id}-${first.part}`,
        items,
        collapse,
      });
    }
  };
  const endRun = () => {
    const eventCount = run.reduce((count, item) => count + countEvents(item), 0);
    pushBlock(run, eventCount >= EVENT_RUN_COLLAPSE_THRESHOLD);
    run = [];
  };

  const traceIds = new Set(
    messages.map(message => nodeTraceMap?.get(message.nodeId)).filter(Boolean)
  );
  const showTraces = traceIds.size > 1;
  const startedTraces = new Set<string>();
  let currentTrace: string | undefined;
  let hasInterleavedTraces = false;

  for (const message of messages) {
    // A message without a known trace stays with the one before it.
    const traceId = showTraces ? nodeTraceMap?.get(message.nodeId) : undefined;
    if (traceId && traceId !== currentTrace) {
      endRun();
      hasInterleavedTraces ||= startedTraces.has(traceId);
      startedTraces.add(traceId);
      currentTrace = traceId;
      blocks.push({
        type: 'trace',
        key: `trace-${message.id}`,
        nodeId: message.nodeId,
        traceId,
      });
    }

    if (message.role === 'user') {
      endRun();
      pushBlock([{message}], false);
    } else if (message.role !== 'assistant' || message.content === '') {
      run.push({message});
    } else {
      if (message.reasoning || message.toolCalls?.length) {
        run.push({message, part: 'events'});
      }
      endRun();
      pushBlock([{message, part: 'bubble'}], false);
    }
  }
  endRun();
  return {blocks, hasInterleavedTraces};
}

/**
 * Marks where the transcript moves into another trace, with a link to the
 * trace view focused on the trace's first span in the transcript.
 */
function TraceBoundary({
  traceId,
  spanId,
  timestamp,
}: {
  spanId: string;
  traceId: string;
  timestamp?: number;
}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const traceUrl = getConversationTraceUrl(
    organization.slug,
    {traceId, spanId, timestamp},
    normalizeDateTimeParams(selection.datetime)
  );

  return (
    <MessageRow from="assistant" density="compact">
      <Flex align="center" gap="md" width="100%">
        <Container flex="1">
          <Separator orientation="horizontal" />
        </Container>
        <Flex align="center" gap="xs">
          {props => (
            <Link
              {...props}
              to={traceUrl}
              aria-label={t('Trace %s', traceId)}
              onClick={() =>
                trackAnalytics('conversations.detail.click-trace-link', {
                  organization,
                  source: 'transcript',
                })
              }
            >
              <Text size="sm" variant="accent" bold>
                {t('Trace')}
              </Text>
              <Text size="sm" variant="accent" bold monospace>
                {getShortEventId(traceId)}
              </Text>
            </Link>
          )}
        </Flex>
        <Container flex="1">
          <Separator orientation="horizontal" />
        </Container>
      </Flex>
    </MessageRow>
  );
}

function itemContainsNode(
  {message, part}: TranscriptItem,
  nodeId: string,
  selectedBubble: MessageBubble | null
): boolean {
  const isBubbleElsewhere =
    part === 'events' || (message.role === 'assistant' && selectedBubble === 'user');
  return isBubbleElsewhere
    ? (message.toolCalls?.some(call => callContainsNode(call, nodeId)) ?? false)
    : messageContainsNode(message, nodeId);
}

/**
 * A long event run collapsed behind a summary that counts each kind of event
 * and the errors, with the combined tool output size and time on the right.
 * Opens when the selected span is inside it.
 */
function EventRunGroup({
  children,
  items,
  nodeMap,
  selectedNodeId,
}: {
  children: React.ReactNode;
  items: TranscriptItem[];
  nodeMap: Map<string, AITraceSpanNode>;
  selectedNodeId: string | null;
}) {
  const organization = useOrganization();
  const selectedBubble = useContext(SelectedBubbleContext);
  const [isOpen, setIsOpen] = useSelectionOpenState(
    selectedNodeId !== null &&
      items.some(item => itemContainsNode(item, selectedNodeId, selectedBubble))
      ? selectedNodeId
      : null
  );

  let tools = 0;
  let subAgents = 0;
  let subConversations = 0;
  let thinking = 0;
  let spans = 0;
  let errors = 0;
  let duration = 0;
  let bytes = 0;
  for (const {message} of items) {
    if (message.role !== 'assistant') {
      const node = nodeMap.get(message.nodeId);
      errors += (node && hasError(node)) || message.subConversation?.hasError ? 1 : 0;
      duration += message.duration ?? 0;
      if (message.subAgent) {
        subAgents++;
      } else if (message.subConversation) {
        subConversations++;
      } else {
        spans++;
      }
      continue;
    }
    thinking += message.reasoning ? 1 : 0;
    for (const call of message.toolCalls ?? []) {
      errors += call.hasError ? 1 : 0;
      duration += call.duration ?? 0;
      if (isSubAgentCall(call)) {
        subAgents++;
      } else if (isSubConversationCall(call)) {
        subConversations++;
      } else {
        tools++;
        const node = nodeMap.get(call.nodeId);
        bytes += node ? getToolOutputBytes(node) : 0;
      }
    }
  }

  const label = [
    tools && tn('%s tool call', '%s tool calls', tools),
    subAgents && tn('%s sub-agent', '%s sub-agents', subAgents),
    subConversations &&
      tn('%s sub-conversation', '%s sub-conversations', subConversations),
    thinking && tn('%s thinking step', '%s thinking steps', thinking),
    spans && tn('%s other span', '%s other spans', spans),
  ]
    .filter(Boolean)
    .join(', ');

  return (
    <MessageRow from="assistant" density="line">
      <CollapsibleChatRow
        open={isOpen}
        title={
          <Flex align="center" gap="sm" minWidth={0}>
            <Text size="sm" variant="muted">
              {label}
            </Text>
            {errors > 0 && (
              <Text size="sm" variant="danger">
                {tn('%s error', '%s errors', errors)}
              </Text>
            )}
          </Flex>
        }
        meta={
          <TurnMeta
            metric={
              bytes > 0 ? <TurnMetaValue>{formatBytesBase10(bytes)}</TurnMetaValue> : null
            }
            duration={duration}
          />
        }
        onOpenChange={open => {
          setIsOpen(open);
          trackAnalytics('conversations.detail.expand-tool-calls', {
            organization,
            expanded: open,
          });
        }}
      >
        {/* No fixed width, so the negative margins widen the list on both sides
         * and the rows' meta column lines up with the summary's. */}
        <NestedMessageList gap="0">{children}</NestedMessageList>
      </CollapsibleChatRow>
    </MessageRow>
  );
}

// Rows inside a sub-agent row cancel their own horizontal gutter (`MessageRow`'s
// `xl` padding): the sub-agent row's indent already provides it, and doubling it
// pushes nested bubbles inward and the meta column out of line with the rows
// around it. Layout props can't express a negative margin, hence the styled
// wrapper.
const NestedMessageList = styled(Stack)`
  margin: 0 -${p => p.theme.space.xl};
`;

// Memoized so a selection change only re-renders the turns that gain or lose
// selection.
const UserTurn = memo(function UserTurnImpl({
  message,
  hasXmlTags,
  isSelected,
  node,
  onSelectNode,
}: {
  hasXmlTags: boolean;
  isSelected: boolean;
  message: ConversationMessage;
  node: AITraceSpanNode | undefined;
  /** Omitted in a read-only transcript. */
  onSelectNode?: SelectNode;
}) {
  const organization = useOrganization();
  const {content} = message;

  const handleClick = onSelectNode
    ? () => {
        trackAnalytics('conversations.message.click', {organization, message: 'user'});
        if (node) {
          onSelectNode(node, 'user');
        }
      }
    : undefined;

  return (
    // Search reads data-node-id and data-message to select what a match is in.
    <Container display="contents" data-node-id={message.nodeId} data-message="user">
      {content === NOT_REPORTED ? (
        <UserMessageBlock isSelected={isSelected} onClick={handleClick}>
          <MessageText align="left" variant="muted">
            {content}
          </MessageText>
        </UserMessageBlock>
      ) : (
        <UserMessageBlock
          expand={hasXmlTags}
          isSelected={isSelected}
          onClick={handleClick}
        >
          <MessageText align="left">
            <AIContentRenderer text={content} inline autoCollapseLimit={10} />
          </MessageText>
        </UserMessageBlock>
      )}
    </Container>
  );
});

interface AssistantTurnProps {
  hasXmlTags: boolean;
  isSelected: boolean;
  message: ConversationMessage;
  nodeMap: Map<string, AITraceSpanNode>;
  renderMessages: RenderTranscriptMessages;
  /**
   * The selected node id when it belongs to one of this turn's calls (or a
   * span inside a sub-agent call), otherwise null. Scoping it to the turn keeps
   * the prop stable for turns unaffected by a selection change.
   */
  selectedToolCallId: string | null;
  /** Omitted in a read-only transcript. */
  onSelectNode?: SelectNode;
  /** Renders only the turn's tool calls and thinking, or only its bubble. */
  part?: TurnPart;
}

// Memoized so a selection change only re-renders the turns that gain or lose
// selection. This relies on every prop being referentially stable per turn,
// which is why the click handler is built here rather than passed in.
const AssistantTurn = memo(function AssistantTurnImpl({
  message,
  hasXmlTags,
  isSelected,
  selectedToolCallId,
  nodeMap,
  onSelectNode,
  renderMessages,
  part,
}: AssistantTurnProps) {
  const organization = useOrganization();
  const theme = useTheme();
  const generationNode = nodeMap.get(message.nodeId);
  // Without a bubble, the turn's first row shows the selection instead.
  const isRowSelected = isSelected && message.content === '';
  const selectedRowStyle = isRowSelected
    ? {outline: `2px solid ${theme.tokens.focus.default}`, outlineOffset: '-2px'}
    : undefined;
  // Spans often report `gen_ai.cost.total_tokens` as 0 when the API omits cost;
  // treat that as absent so we don't show `<$0.01`, matching the timeline.
  const cost = generationNode
    ? getNumberAttr(generationNode, SpanFields.GEN_AI_COST_TOTAL_TOKENS) || undefined
    : undefined;
  const hasMeta =
    cost !== undefined || (message.duration !== undefined && message.duration > 0);
  const meta = <AssistantMeta cost={cost} duration={message.duration} />;

  const handleClick = onSelectNode
    ? () => {
        trackAnalytics('conversations.message.click', {
          organization,
          message: 'assistant',
        });
        if (generationNode) {
          onSelectNode(generationNode, 'assistant');
        }
      }
    : undefined;

  return (
    <Container display="contents" data-node-id={message.nodeId} data-message="assistant">
      {part !== 'bubble' && message.toolCalls && message.toolCalls.length > 0 && (
        <MessageRow from="assistant" density="line">
          <MessageToolCalls
            toolCalls={message.toolCalls}
            selectedToolCallId={selectedToolCallId}
            nodeMap={nodeMap}
            onSelectNode={onSelectNode}
            renderMessages={renderMessages}
          />
        </MessageRow>
      )}
      {part !== 'bubble' && message.reasoning && (
        <MessageRow from="assistant" density="line">
          <Container
            width="100%"
            radius="xs"
            data-selected={isRowSelected}
            style={selectedRowStyle}
          >
            {/* A reasoning-only turn (no assistant bubble to hang meta on) surfaces
             * the turn's cost/duration in the thinking row's own meta column. */}
            <ReasoningSection
              reasoning={message.reasoning}
              meta={message.content === '' && hasMeta ? meta : undefined}
            />
          </Container>
        </MessageRow>
      )}
      {part === 'events' ? null : message.content === '' ? (
        // Tool-only turn (no reasoning row to carry it): no bubble, but still
        // surface the turn's cost and duration, right-aligned to the meta column
        // like other assistant turns. A reasoning row, when present, shows the
        // meta itself, so skip this fallback then.
        hasMeta &&
        !message.reasoning && (
          <MessageRow from="assistant" density="line">
            <Flex
              justify="end"
              width="100%"
              radius="xs"
              data-selected={isRowSelected}
              style={selectedRowStyle}
            >
              {meta}
            </Flex>
          </MessageRow>
        )
      ) : message.content === EMPTY_TEXT_CONTENT || message.content === NOT_REPORTED ? (
        <AssistantMessageBlock meta={meta} isSelected={isSelected} onClick={handleClick}>
          <MessageText align="left" variant="muted">
            {message.content}
          </MessageText>
        </AssistantMessageBlock>
      ) : (
        <AssistantMessageBlock
          expand={hasXmlTags}
          meta={meta}
          isSelected={isSelected}
          onClick={handleClick}
        >
          <MessageText align="left">
            <AIContentRenderer text={message.content} inline autoCollapseLimit={10} />
          </MessageText>
        </AssistantMessageBlock>
      )}
    </Container>
  );
});

function AssistantMeta({cost, duration}: {cost?: number; duration?: number}) {
  return (
    <TurnMeta
      metric={
        cost === undefined || cost <= 0 ? null : (
          <TurnMetaValue>
            <LLMCosts cost={cost} />
          </TurnMetaValue>
        )
      }
      duration={duration}
    />
  );
}

// Standalone row for an embeddings span — unlike tool calls and reasoning,
// embeddings aren't nested inside an assistant turn: they're positioned in the
// transcript by their own timestamp, so they render even when there's no
// generation span nearby (or at all) to attach them to.
const EmbeddingTurn = memo(function EmbeddingTurnImpl({
  message,
  isSelected,
}: {
  isSelected: boolean;
  message: ConversationMessage;
}) {
  const organization = useOrganization();
  const input = message.embeddingInput ?? '';
  const tokens = message.embeddingTokens;
  const [isOpen, setIsOpen] = useSelectionOpenState(isSelected ? message.nodeId : null);

  return (
    <MessageRow from="assistant" density="line" data-node-id={message.nodeId}>
      <CollapsibleChatRow
        open={isOpen}
        title={
          <Text
            size="sm"
            variant={message.embeddingHasError ? 'danger' : 'muted'}
            ellipsis
            monospace
          >
            {t('Creating embedding...')}
          </Text>
        }
        meta={
          <TurnMeta
            metric={
              tokens === undefined || tokens <= 0 ? null : (
                <TurnMetaValue>
                  <Count value={tokens} /> {t('tokens')}
                </TurnMetaValue>
              )
            }
            duration={message.duration}
          />
        }
        onOpenChange={open => {
          setIsOpen(open);
          trackAnalytics('conversations.detail.expand-embedding', {
            organization,
            expanded: open,
          });
        }}
      >
        <Flex>
          <Container paddingTop="xs" paddingBottom="xs" flex="1" minWidth={0}>
            <MessageText size="sm" align="left" variant="muted" monospace>
              <AIContentRenderer text={input} inline autoCollapseLimit={10} />
            </MessageText>
          </Container>
          <Container width={TURN_META_WIDTH} flexShrink={0} />
        </Flex>
      </CollapsibleChatRow>
    </MessageRow>
  );
});

// Standalone row for an evaluation span, positioned by its own timestamp like
// embeddings and styled like a tool call: the evaluator, a one-line result and
// its cost and duration. Selecting it opens the span detail with the questions,
// answers and raw messages.
const EvaluationTurn = memo(function EvaluationTurnImpl({
  message,
  node,
  isSelected,
  onSelectNode,
}: {
  isSelected: boolean;
  message: ConversationMessage;
  node: AITraceSpanNode | undefined;
  onSelectNode?: (node: AITraceSpanNode) => void;
}) {
  const organization = useOrganization();
  // Spans often report `gen_ai.cost.total_tokens` as 0 when the API omits cost;
  // treat that as absent, like assistant turns.
  const cost = node
    ? getNumberAttr(node, SpanFields.GEN_AI_COST_TOTAL_TOKENS) || undefined
    : undefined;
  const evaluator =
    (node &&
      (getStringAttr(node, SpanFields.GEN_AI_REQUEST_MODEL) ||
        getStringAttr(node, SpanFields.GEN_AI_RESPONSE_MODEL))) ||
    t('evaluate');

  const selectEvaluation = onSelectNode
    ? () => {
        trackAnalytics('conversations.message.click-evaluation', {organization});
        if (node) {
          onSelectNode(node);
        }
      }
    : undefined;

  return (
    <MessageRow from="assistant" density="line" data-node-id={message.nodeId}>
      <TranscriptSpanRow
        node={node}
        isSelected={isSelected}
        ariaLabel={t('Select evaluation %s', evaluator)}
        onSelect={selectEvaluation}
        tag={<ToolTag name={evaluator} hasError={node ? hasError(node) : false} />}
        preview={getEvaluationPreview(message.evaluation)}
        meta={<AssistantMeta cost={cost} duration={message.duration} />}
      />
    </MessageRow>
  );
});

// Standalone row for an extraction span, styled like an evaluation: the
// extractor, the values it found and its cost and duration. Selecting it opens
// the span detail with the source and every field.
const ExtractionTurn = memo(function ExtractionTurnImpl({
  message,
  node,
  isSelected,
  onSelectNode,
}: {
  isSelected: boolean;
  message: ConversationMessage;
  node: AITraceSpanNode | undefined;
  onSelectNode?: (node: AITraceSpanNode) => void;
}) {
  const organization = useOrganization();
  const cost = node
    ? getNumberAttr(node, SpanFields.GEN_AI_COST_TOTAL_TOKENS) || undefined
    : undefined;
  const extractor =
    (node &&
      (getStringAttr(node, SpanFields.GEN_AI_REQUEST_MODEL) ||
        getStringAttr(node, SpanFields.GEN_AI_RESPONSE_MODEL))) ||
    t('extract');

  const selectExtraction = onSelectNode
    ? () => {
        trackAnalytics('conversations.message.click-extraction', {organization});
        if (node) {
          onSelectNode(node);
        }
      }
    : undefined;

  return (
    <MessageRow from="assistant" density="line" data-node-id={message.nodeId}>
      <TranscriptSpanRow
        node={node}
        isSelected={isSelected}
        ariaLabel={t('Select extraction %s', extractor)}
        onSelect={selectExtraction}
        tag={<ToolTag name={extractor} hasError={node ? hasError(node) : false} />}
        preview={getExtractionPreview(message.extraction)}
        meta={<AssistantMeta cost={cost} duration={message.duration} />}
      />
    </MessageRow>
  );
});

// Standalone row for a memory operation span, positioned by its own timestamp
// like embeddings and styled like a tool call: the operation, a one-line
// preview and its duration. Selecting it opens the span detail with the full
// input and output.
const MemoryTurn = memo(function MemoryTurnImpl({
  message,
  node,
  isSelected,
  onSelectNode,
}: {
  isSelected: boolean;
  message: ConversationMessage;
  node: AITraceSpanNode | undefined;
  onSelectNode?: (node: AITraceSpanNode) => void;
}) {
  const organization = useOrganization();
  const operation = message.memory?.operation ?? t('memory');

  const selectMemory = onSelectNode
    ? () => {
        trackAnalytics('conversations.message.click-memory', {organization});
        if (node) {
          onSelectNode(node);
        }
      }
    : undefined;

  return (
    <MessageRow from="assistant" density="line" data-node-id={message.nodeId}>
      <TranscriptSpanRow
        node={node}
        isSelected={isSelected}
        ariaLabel={t('Select memory %s', operation)}
        onSelect={selectMemory}
        tag={<ToolTag name={operation} hasError={node ? hasError(node) : false} />}
        preview={getMemoryPreview(message.memory)}
        meta={<AssistantMeta duration={message.duration} />}
      />
    </MessageRow>
  );
});

function ReasoningSection({
  reasoning,
  meta,
}: {
  reasoning: string;
  meta?: React.ReactNode;
}) {
  const organization = useOrganization();

  // There is nothing to expand when the reasoning wasn't captured.
  if (reasoning === NOT_REPORTED) {
    return (
      <Flex align="center" gap="md" width="100%" minWidth={0} padding="sm 0">
        <Flex flex="1" minWidth={0}>
          <Text size="sm" variant="muted" ellipsis monospace>
            {t('Thinking...')} {reasoning}
          </Text>
        </Flex>
        <Container width={TURN_META_WIDTH} flexShrink={0}>
          {meta}
        </Container>
      </Flex>
    );
  }

  return (
    <CollapsibleChatRow
      meta={meta}
      title={isOpen => (
        <Text size="sm" variant="muted" ellipsis monospace>
          {t('Thinking...')} {isOpen ? null : <ScrubbedText>{reasoning}</ScrubbedText>}
        </Text>
      )}
      onOpenChange={open =>
        trackAnalytics('conversations.detail.expand-thinking', {
          organization,
          expanded: open,
        })
      }
    >
      <Flex>
        <Container paddingTop="xs" paddingBottom="xs" flex="1" minWidth={0}>
          <MessageText size="sm" align="left" variant="muted" monospace>
            <AIContentRenderer text={reasoning} inline autoCollapseLimit={10} />
          </MessageText>
        </Container>
        {/* Reasoning carries no metadata, but reserve the same column the tool
         * rows use so the content wraps at the same width. */}
        <Container width={TURN_META_WIDTH} flexShrink={0} />
      </Flex>
    </CollapsibleChatRow>
  );
}

// Collapsed by default: system prompts are long. Memoized since its only prop
// is a string, so selection changes never re-render the (possibly long) prompt.
const SystemPromptSection = memo(function SystemPromptSectionImpl({
  systemPrompt,
}: {
  systemPrompt: string;
}) {
  const organization = useOrganization();

  return (
    <CollapsibleChatRow
      title={isOpen => (
        <Text size="sm" variant="muted" ellipsis monospace>
          {t('System prompt')}{' '}
          {isOpen ? null : <ScrubbedText>{systemPrompt}</ScrubbedText>}
        </Text>
      )}
      onOpenChange={open =>
        trackAnalytics('conversations.detail.expand-system-prompt', {
          organization,
          expanded: open,
        })
      }
    >
      <Flex>
        <Container paddingTop="xs" paddingBottom="xs" flex="1" minWidth={0}>
          {/* Rendered like the span's Input tab: a boxed block that keeps the
           * prompt's line breaks, with a Pretty/Raw toggle. Not clipped, since
           * expanding the row already asked to see the whole prompt. */}
          <AIContentRenderer text={systemPrompt} clip={false} autoCollapseLimit={10} />
        </Container>
        <Container width={TURN_META_WIDTH} flexShrink={0} />
      </Flex>
    </CollapsibleChatRow>
  );
});

/**
 * Links to the docs for the conversation's platform, since the transcript was
 * built from placeholders because its inference spans captured no input or
 * output data.
 */
function NotReportedAlert({nodes}: {nodes: AITraceSpanNode[]}) {
  const projectSlug = useMemo(
    () => nodes.find(node => node.projectSlug)?.projectSlug,
    [nodes]
  );
  const {projects} = useProjects({slugs: projectSlug ? [projectSlug] : []});
  const platform = projectSlug
    ? projects.find(project => project.slug === projectSlug)?.platform
    : undefined;

  return (
    <ConversationMissingMessagesAlert
      dismissKey="conversation-not-reported-alert"
      docsLink={getAiInstrumentationDocsLink(platform)}
      padding="0 xl xl"
    />
  );
}

/**
 * Shown when a conversation has spans but none of them are inference spans, so
 * there is no transcript to build. Directs the user to the Timeline, where the
 * conversation's other spans are shown.
 */
function NoInferenceSpansNotice({onViewTimeline}: {onViewTimeline?: () => void}) {
  return (
    <EmptyNotice>
      <Text bold>{t("This conversation doesn't include any inference spans")}</Text>
      <Text variant="muted" align="center">
        {t('The other spans in this conversation are shown in the Timeline.')}
      </Text>
      {onViewTimeline && (
        <Button size="sm" onClick={onViewTimeline}>
          {t('View Timeline')}
        </Button>
      )}
    </EmptyNotice>
  );
}

function EmptyNotice({children}: {children: React.ReactNode}) {
  return (
    <Stack flex={1} align="center" justify="center" padding="xl" width="100%">
      <Stack align="center" gap="md" maxWidth="32rem">
        {children}
      </Stack>
    </Stack>
  );
}

/**
 * Loading state for the transcript. Mirrors the real layout — right-aligned
 * user bubbles and left-aligned assistant bubbles with a metadata column — so
 * the skeleton reads as a conversation rather than a generic list.
 */
export function MessagesPanelSkeleton() {
  const theme = useTheme();
  const invertedPlaceholderStyle = {backgroundColor: theme.tokens.background.primary};

  return (
    <PanelContainer>
      <Stack gap="0" width="100%">
        <UserMessageBlock>
          <Placeholder height="14px" width="180px" />
        </UserMessageBlock>
        <AssistantMessageBlock meta={<Placeholder height="12px" width="48px" />}>
          <Stack gap="md">
            <Placeholder style={invertedPlaceholderStyle} height="12px" width="320px" />
            <Placeholder style={invertedPlaceholderStyle} height="12px" width="260px" />
            <Placeholder style={invertedPlaceholderStyle} height="12px" width="180px" />
          </Stack>
        </AssistantMessageBlock>
        <UserMessageBlock>
          <Placeholder height="14px" width="120px" />
        </UserMessageBlock>
        <AssistantMessageBlock meta={<Placeholder height="12px" width="48px" />}>
          <Stack gap="md">
            <Placeholder style={invertedPlaceholderStyle} height="12px" width="280px" />
            <Placeholder style={invertedPlaceholderStyle} height="12px" width="200px" />
          </Stack>
        </AssistantMessageBlock>
      </Stack>
    </PanelContainer>
  );
}

function PanelContainer({children}: {children: React.ReactNode}) {
  return (
    <Stack padding="xl 0" background="primary" minHeight="100%" width="100%">
      {children}
    </Stack>
  );
}

const MessageText = styled(Text)`
  word-break: break-word;

  /* word-break: break-word is legacy for overflow-wrap: anywhere, which counts
   * toward min-content intrinsic size. Inherited into cells, it collapses them to
   * about one character: the table then fits any container, columns squish, and
   * its scroll container never overflows. Tables scroll on their own. */
  table {
    word-break: normal;
  }
`;
