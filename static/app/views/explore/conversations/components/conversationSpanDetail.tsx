import {Fragment, useEffect, useMemo, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {getDuration} from '@sentry/scraps/duration';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {stripAnnotations} from '@sentry/scraps/markdown/annotation';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {CodeModeDetails} from 'sentry/components/ai/toolDetails/codeModeDetails';
import {ToolOutput} from 'sentry/components/ai/toolDetails/toolOutput';
import {parseToolOutput} from 'sentry/components/ai/toolDetails/toolOutputData';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {capitalize} from 'sentry/utils/string/capitalize';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import type {MessageBubble} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {useTraceItemDetails} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {getNodeTimeBounds} from 'sentry/views/insights/pages/agents/components/aiSpanList';
import {AiSpanStatusIcon} from 'sentry/views/insights/pages/agents/components/aiSpanStatusIcon';
import {EvaluationResultSummary} from 'sentry/views/insights/pages/agents/components/evaluationContent';
import {ExtractionResultSummary} from 'sentry/views/insights/pages/agents/components/extractionContent';
import {
  markScrubbedAttributes,
  splitScrubbedJson,
} from 'sentry/views/insights/pages/agents/components/scrubbedText';
import {getTraceNodeAttribute} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {
  getCodeModeInput,
  isCodeModeNode,
} from 'sentry/views/insights/pages/agents/utils/codeMode';
import {
  getAnswerLabels,
  getNodeEvaluation,
  type Evaluation,
} from 'sentry/views/insights/pages/agents/utils/evaluation';
import {
  getNodeExtraction,
  hasValue,
  type Extraction,
} from 'sentry/views/insights/pages/agents/utils/extraction';
import {getNodeMemory} from 'sentry/views/insights/pages/agents/utils/memory';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';
import {useInvalidEvaluationDetection} from 'sentry/views/insights/pages/agents/utils/useInvalidEvaluationDetection';
import {
  getDurationComparison,
  MIN_PCT_DURATION_DIFFERENCE,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/durationComparison';
import {getHighlightedSpanAttributes} from 'sentry/views/performance/traceDetails/traceDrawer/details/highlightedAttributes';
import {IssueList} from 'sentry/views/performance/traceDetails/traceDrawer/details/issues/issues';
import {AIContentRenderer} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiContentRenderer';
import {
  getAIInputMessages,
  getAIToolInput,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiInput';
import {
  getAIOutputData,
  getAIToolOutput,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiOutput';
import {AttributesContent} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/attributes';
import {AISpanErrorCard} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/sections/aiSpanErrorCard';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';
import {traceGridCssVariables} from 'sentry/views/performance/traceDetails/traceWaterfallStyles';

import {SpanDetailCard} from './conversationLayout';
import {EvaluationTab} from './evaluationSpanTab';
import {ExtractionTab} from './extractionSpanTab';
import {MemoryInputTab, MemoryOutputTab} from './memorySpanTabs';
import {
  EmptySpanTab,
  SPAN_TAB_JSON_AUTO_COLLAPSE_LIMIT,
  SpanTabContent,
  SpanTabJson,
} from './spanTabContent';

const AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH = 100;

export type DetailTab = 'input' | 'output' | 'decision' | 'extraction' | 'attributes';

type CombinedTab = Extract<DetailTab, 'decision' | 'extraction'>;

export const CONVERSATION_SPAN_DETAIL_TABS: readonly DetailTab[] = [
  'input',
  'output',
  'decision',
  'extraction',
  'attributes',
];

export const MESSAGE_DETAIL_TAB: Record<MessageBubble, DetailTab> = {
  user: 'input',
  assistant: 'output',
};

/**
 * Decision and extraction spans show a single tab in place of Input and Output.
 * The selected tab is mapped rather than changed, so it carries over when
 * moving between these and other spans.
 */
function getVisibleTab(tab: DetailTab, combinedTab: CombinedTab | null): DetailTab {
  if (tab === 'attributes') {
    return tab;
  }
  if (combinedTab) {
    return combinedTab;
  }
  return tab === 'decision' || tab === 'extraction' ? 'input' : tab;
}

function getCombinedTab(
  evaluation: Evaluation | null,
  extraction: Extraction | null
): CombinedTab | null {
  if (evaluation) {
    return 'decision';
  }
  if (extraction) {
    return 'extraction';
  }
  return null;
}

/** The fetched attribute list, or undefined while it's still loading. */
type SpanAttributes = Parameters<typeof getAIInputMessages>[1];

interface ConversationSpanDetailProps {
  activeTab: DetailTab;
  onTabChange: (tab: DetailTab) => void;
  traceId: string;
  /**
   * Average duration (in seconds) to compare this span against. When provided,
   * a "faster/slower than avg" pill is shown next to the duration.
   */
  avgDuration?: number;
  /**
   * Embeds the panel flush inside another surface (trace views), dropping the
   * border and radius. Off, it renders as a standalone bordered card.
   */
  embedded?: boolean;
  /** Renders the loading skeleton while the conversation is still fetching. */
  isLoading?: boolean;
  /** The span to show. May be undefined while loading. */
  node?: AITraceSpanNode;
  /** When provided, a close button is shown in the header. */
  onClose?: () => void;
  /** Scrolls the panel back to the top whenever this value changes. */
  scrollResetKey?: string;
}

export function ConversationSpanDetail({
  node,
  traceId,
  activeTab,
  onTabChange,
  onClose,
  avgDuration,
  embedded,
  isLoading,
  scrollResetKey,
}: ConversationSpanDetailProps) {
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const organization = useOrganization();

  useEffect(() => {
    scrollContainerRef.current?.scrollTo({top: 0});
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [scrollResetKey]);

  // Full attributes (tool inputs/results, the complete attribute list) aren't
  // returned by the conversation list endpoint, so they're fetched per span.
  const eapValue = node && isEAPSpanNode(node) ? node.value : null;
  const {
    data,
    isLoading: isAttributesLoading,
    isError,
  } = useTraceItemDetails({
    traceItemId: eapValue?.event_id ?? '',
    projectId: eapValue ? eapValue.project_id.toString() : '',
    traceId,
    traceItemType: TraceItemDataset.SPANS,
    referrer: 'api.explore.span-item-details',
    timestamp: eapValue?.start_timestamp,
    enabled: Boolean(eapValue),
  });
  const attributes = data?.attributes;
  // Only the input and output show where PII scrubbing changed values.
  const scrubbedAttributes = useMemo(
    () => markScrubbedAttributes(attributes, data?.meta, node?.projectSlug),
    [attributes, data?.meta, node?.projectSlug]
  );

  // Memoized so the invalid-evaluation report fires once per span.
  const evaluation = useMemo(
    () => (node && !isAttributesLoading ? getNodeEvaluation(node, attributes) : null),
    [node, attributes, isAttributesLoading]
  );
  useInvalidEvaluationDetection(evaluation);

  const extraction = useMemo(
    () => (node && !isAttributesLoading ? getNodeExtraction(node, attributes) : null),
    [node, attributes, isAttributesLoading]
  );

  const memory = useMemo(
    () => (node && !isAttributesLoading ? getNodeMemory(node, attributes) : null),
    [node, attributes, isAttributesLoading]
  );

  if (isLoading || !node) {
    return <SpanDetailSkeleton embedded={embedded} />;
  }

  // Memory spans share a generic span op in the trace waterfall, so name the
  // heading after the operation to distinguish search, create, update, etc.
  const combinedTab = getCombinedTab(evaluation, extraction);

  const title = memory?.operation || node.op || node.description || t('Span');
  const duration = getNodeTimeBounds(node).duration;
  const comparison = getDurationComparison(
    avgDuration,
    duration,
    t('Average duration for this span over the last 24 hours')
  );

  return (
    <SpanDetailCard ref={scrollContainerRef} embedded={embedded}>
      <Container flexShrink={0}>
        <Flex align="center" gap="lg">
          <Flex flex="1" minWidth="0" align="center" gap="md">
            <AiSpanStatusIcon node={node} />
            <InfoText title={title} mode="overflowOnly" size="lg" bold>
              {title}
            </InfoText>
          </Flex>
          {onClose ? (
            <Button
              size="sm"
              variant="transparent"
              icon={<IconClose />}
              aria-label={t('Close')}
              onClick={onClose}
            />
          ) : null}
        </Flex>
        <TraceDrawerComponents.SubtitleWithCopyButton
          subTitle={`ID: ${node.id}`}
          clipboardText={node.id}
        />
      </Container>

      <Stack gap="lg" flexShrink={0}>
        <Flex align="center" gap="sm" wrap="wrap">
          <Text size="lg">{getDuration(duration, {precision: 2, style: 'narrow'})}</Text>
          {duration > 0 &&
          comparison &&
          comparison.deltaPct >= MIN_PCT_DURATION_DIFFERENCE ? (
            <Tag variant={comparison.variant}>{comparison.deltaText}</Tag>
          ) : null}
        </Flex>
        {isAttributesLoading ? (
          <SpanMetadataSkeleton />
        ) : (
          <SpanMetadata
            node={node}
            attributes={attributes}
            evaluation={evaluation}
            extraction={extraction}
          />
        )}
      </Stack>

      <StyledIssueList
        node={node}
        issues={node.uniqueIssues}
        organization={organization}
        traceSlug={traceId}
      />
      {/* AI span errors (e.g. tool failures) aren't always application errors, so
       * they rarely have an issue. Show them in the issue slot when there isn't one. */}
      {node.uniqueIssues.length === 0 ? (
        <AISpanErrorCard node={node} attributes={attributes} />
      ) : null}

      {/*
       * The per-span fetch backs both the metadata and the tab content, and it
       * isn't returned by the conversation list endpoint. Rather than let each
       * piece pop in on its own — which shifts the layout as the user clicks
       * between spans — show a skeleton until the fetch resolves, then reveal
       * the whole detail at once.
       */}
      {isAttributesLoading ? (
        <SpanTabsSkeleton />
      ) : isError ? (
        <EmptySpanTab message={t('Failed to load span details')} />
      ) : (
        <Container display="contents">
          {tabsRootProps => (
            <Tabs
              aria-label={t('Span details')}
              value={getVisibleTab(activeTab, combinedTab)}
              onChange={onTabChange}
              {...tabsRootProps}
            >
              {({TabList, TabPanels}) => (
                <Fragment>
                  <TabList>
                    <TabList.Item key="input" hidden={combinedTab !== null}>
                      {t('Input')}
                    </TabList.Item>
                    <TabList.Item key="output" hidden={combinedTab !== null}>
                      {t('Output')}
                    </TabList.Item>
                    <TabList.Item key="decision" hidden={combinedTab !== 'decision'}>
                      {t('Decision')}
                    </TabList.Item>
                    <TabList.Item key="extraction" hidden={combinedTab !== 'extraction'}>
                      {t('Extraction')}
                    </TabList.Item>
                    <TabList.Item key="attributes">{t('Attributes')}</TabList.Item>
                  </TabList>

                  <Container
                    flex="0 0 auto"
                    minHeight="0"
                    width="100%"
                    overflowX="visible"
                    overflowY="visible"
                    // Gutter so the scroll container doesn't clip a focused input's focus ring.
                    padding="xs"
                  >
                    <TabPanels
                      css={css`
                        padding-top: 0;
                      `}
                    >
                      <TabPanels.Item key="input">
                        {memory ? (
                          <MemoryInputTab memory={memory} />
                        ) : (
                          <InputTab node={node} attributes={scrubbedAttributes} />
                        )}
                      </TabPanels.Item>
                      <TabPanels.Item key="output">
                        {memory ? (
                          <MemoryOutputTab memory={memory} />
                        ) : (
                          <OutputTab node={node} attributes={scrubbedAttributes} />
                        )}
                      </TabPanels.Item>
                      <TabPanels.Item key="decision">
                        {evaluation ? <EvaluationTab evaluation={evaluation} /> : null}
                      </TabPanels.Item>
                      <TabPanels.Item key="extraction">
                        {extraction ? <ExtractionTab extraction={extraction} /> : null}
                      </TabPanels.Item>
                      <TabPanels.Item key="attributes">
                        <AttributesTab node={node} attributes={attributes} />
                      </TabPanels.Item>
                    </TabPanels>
                  </Container>
                </Fragment>
              )}
            </Tabs>
          )}
        </Container>
      )}
    </SpanDetailCard>
  );
}

function SpanMetadata({
  node,
  attributes,
  evaluation,
  extraction,
}: {
  attributes: SpanAttributes;
  evaluation: Evaluation | null;
  extraction: Extraction | null;
  node: AITraceSpanNode;
}) {
  const rows = getHighlightedSpanAttributes({
    op: node.op,
    spanId: node.id,
    attributes: attributes ?? node.attributes,
    projectId: node.value.project_id,
    description: node.description,
  });

  // Skip the row when no answer has a short label to show.
  if (evaluation?.answers && getAnswerLabels(evaluation.answers).length > 0) {
    rows.push({
      name: t('Result'),
      value: (
        <EvaluationResultSummary
          answers={evaluation.answers}
          questions={evaluation.input?.questions}
        />
      ),
    });
  }

  if (extraction?.answers?.some(answer => answer.kind === 'answer' && hasValue(answer))) {
    rows.push({
      name: t('Result'),
      value: <ExtractionResultSummary answers={extraction.answers} />,
    });
  }

  if (rows.length === 0) {
    return null;
  }

  return (
    <Grid columns="max-content minmax(0, 1fr)" gap="lg" align="center">
      {rows.map(row => (
        <Fragment key={row.name}>
          <Text size="md" variant="muted">
            {row.name}
          </Text>
          <Container minWidth="0">
            {typeof row.value === 'string' ? (
              <Text size="md" as="div" ellipsis>
                {row.value}
              </Text>
            ) : (
              <Text size="md" as="div">
                {row.value}
              </Text>
            )}
          </Container>
        </Fragment>
      ))}
    </Grid>
  );
}

function InputTab({
  node,
  attributes,
}: {
  attributes: SpanAttributes;
  node: AITraceSpanNode;
}) {
  const {messages} = getAIInputMessages(node, attributes);
  const toolArgs = getAIToolInput(node, attributes);
  const codeInput = isCodeModeNode(node, attributes)
    ? getCodeModeInput(
        typeof toolArgs === 'string' ? stripAnnotations(toolArgs) : toolArgs
      )
    : null;

  if (codeInput) {
    return (
      <CodeModeDetails key={node.id} projectId={node.value.project_id} {...codeInput} />
    );
  }
  const embeddingsInput = getTraceNodeAttribute(
    'gen_ai.embeddings.input',
    node,
    undefined,
    attributes
  );

  const hasContent = (messages && messages.length > 0) || toolArgs || embeddingsInput;
  if (!hasContent) {
    return <EmptySpanTab message={t('No input for this span')} />;
  }

  return (
    <Fragment>
      {messages && messages.length > 0 ? (
        <InputMessages key={node.id} nodeId={node.id} messages={messages} />
      ) : null}
      {toolArgs ? <SpanTabJson key={`${node.id}:tool-input`} value={toolArgs} /> : null}
      {embeddingsInput ? (
        <TraceDrawerComponents.MultilineText clip={false}>
          {embeddingsInput.toString()}
        </TraceDrawerComponents.MultilineText>
      ) : null}
    </Fragment>
  );
}

type InputMessage = NonNullable<
  ReturnType<typeof getAIInputMessages>['messages']
>[number];

/** Hiding fewer messages than this isn't worth the extra click. */
const MIN_HIDDEN_MESSAGES = 2;

/**
 * Finds the messages to hide behind "Show previous messages": everything
 * between the leading system prompts and the assistant reply the latest user
 * message answers. Long conversations resend the whole history on every call,
 * so the new input starts at the latest user message; the reply before it is
 * kept for context.
 */
function getHiddenInputMessages(
  messages: InputMessage[]
): {end: number; start: number} | null {
  let start = 0;
  while (messages[start]?.role === 'system') {
    start++;
  }

  const latestUser = messages.findLastIndex(message => message.role === 'user');
  const previousAssistant = messages
    .slice(0, Math.max(latestUser, 0))
    .findLastIndex(message => message.role === 'assistant');
  const end = previousAssistant === -1 ? latestUser : previousAssistant;
  if (end - start < MIN_HIDDEN_MESSAGES) {
    return null;
  }
  return {start, end};
}

function InputMessages({nodeId, messages}: {messages: InputMessage[]; nodeId: string}) {
  const [isExpanded, setIsExpanded] = useState(false);
  const hidden = isExpanded ? null : getHiddenInputMessages(messages);

  if (!hidden) {
    return (
      <Fragment>
        {messages.map((message, index) => (
          <InputMessageItem key={`${nodeId}:message:${index}`} message={message} />
        ))}
      </Fragment>
    );
  }

  return (
    <Fragment>
      {messages.slice(0, hidden.start).map((message, index) => (
        <InputMessageItem key={`${nodeId}:message:${index}`} message={message} />
      ))}
      <PreviousMessagesDivider justify="center" align="center">
        <Button size="xs" onClick={() => setIsExpanded(true)}>
          {tn(
            'Show %s previous message',
            'Show %s previous messages',
            hidden.end - hidden.start
          )}
        </Button>
      </PreviousMessagesDivider>
      {messages.slice(hidden.end).map((message, index) => (
        <InputMessageItem
          key={`${nodeId}:message:${hidden.end + index}`}
          message={message}
        />
      ))}
    </Fragment>
  );
}

function InputMessageItem({message}: {message: InputMessage}) {
  return (
    <Fragment>
      <TraceDrawerComponents.MultilineTextLabel>
        {capitalize(message.role)}
      </TraceDrawerComponents.MultilineTextLabel>
      {/* System prompts are usually long, repetitive, and sit on top, so keep them clipped */}
      <SpanTabContent content={message.content} clip={message.role === 'system'} />
    </Fragment>
  );
}

// A dashed rule with the button centered on it. Primitives have no dashed border.
const PreviousMessagesDivider = styled(Flex)`
  height: 1px;
  border-bottom: 1px dashed ${p => p.theme.tokens.border.primary};
  margin: ${p => p.theme.space.xl} 0;
`;

function OutputTab({
  node,
  attributes,
}: {
  attributes: SpanAttributes;
  node: AITraceSpanNode;
}) {
  const {
    otherParts,
    reasoningText,
    responseText,
    responseObject,
    toolCalls,
    toolResults,
  } = getAIOutputData(node, attributes);
  const markedToolOutput = getAIToolOutput(node, attributes);
  const hasToolOutput = markedToolOutput !== undefined;
  // Parsed here, like `ToolOutput` does, so the meta matches the parsed output.
  const toolOutput = useMemo(
    () => splitScrubbedJson(parseToolOutput(markedToolOutput).value),
    [markedToolOutput]
  );

  // Reasoning is supplementary to the actual output, so clip it when there is
  // other content; when it is the only output, show it in full.
  const clipReasoning = Boolean(
    responseText ||
    responseObject ||
    toolCalls ||
    toolResults ||
    otherParts ||
    hasToolOutput
  );

  if (
    !reasoningText &&
    !responseText &&
    !responseObject &&
    !toolCalls &&
    !toolResults &&
    !otherParts &&
    !hasToolOutput
  ) {
    return <EmptySpanTab message={t('No output for this span')} />;
  }

  return (
    <Fragment>
      {reasoningText ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Thinking')}
          </TraceDrawerComponents.MultilineTextLabel>
          <AIContentRenderer
            key={`${node.id}:reasoning-text`}
            text={reasoningText}
            maxJsonDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
            autoCollapseLimit={SPAN_TAB_JSON_AUTO_COLLAPSE_LIMIT}
            clip={clipReasoning}
          />
        </Fragment>
      ) : null}
      {responseText ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Response')}
          </TraceDrawerComponents.MultilineTextLabel>
          <AIContentRenderer
            key={`${node.id}:response-text`}
            text={responseText}
            maxJsonDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
            autoCollapseLimit={SPAN_TAB_JSON_AUTO_COLLAPSE_LIMIT}
            clip={false}
          />
        </Fragment>
      ) : null}
      {responseObject ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Response Object')}
          </TraceDrawerComponents.MultilineTextLabel>
          <AIContentRenderer
            key={`${node.id}:response-object`}
            text={responseObject}
            maxJsonDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
            autoCollapseLimit={SPAN_TAB_JSON_AUTO_COLLAPSE_LIMIT}
            clip={false}
          />
        </Fragment>
      ) : null}
      {toolCalls ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Tool Calls')}
          </TraceDrawerComponents.MultilineTextLabel>
          <SpanTabJson
            key={`${node.id}:tool-calls`}
            value={toolCalls}
            maxDefaultDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
          />
        </Fragment>
      ) : null}
      {toolResults ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Tool Results')}
          </TraceDrawerComponents.MultilineTextLabel>
          <SpanTabJson
            key={`${node.id}:tool-results`}
            value={toolResults}
            maxDefaultDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
          />
        </Fragment>
      ) : null}
      {otherParts ? (
        <Fragment>
          <TraceDrawerComponents.MultilineTextLabel>
            {t('Other Parts')}
          </TraceDrawerComponents.MultilineTextLabel>
          <SpanTabJson
            key={`${node.id}:other-parts`}
            value={otherParts}
            maxDefaultDepth={AI_SPAN_OUTPUT_JSON_MAX_DEFAULT_DEPTH}
          />
        </Fragment>
      ) : null}
      {hasToolOutput ? (
        <ToolOutput
          key={`${node.id}:tool-output`}
          value={toolOutput.value}
          meta={toolOutput.meta}
        />
      ) : null}
    </Fragment>
  );
}

function AttributesTab({
  node,
  attributes,
}: {
  attributes: SpanAttributes;
  node: AITraceSpanNode;
}) {
  const theme = useTheme();
  const location = useLocation();
  const organization = useOrganization();
  const projectSlug = node.projectSlug;
  const {projects} = useProjects({slugs: projectSlug ? [projectSlug] : []});
  const project = projectSlug ? projects.find(p => p.slug === projectSlug) : undefined;

  if (!isEAPSpanNode(node) || !attributes) {
    return <EmptySpanTab message={t('No attributes for this span')} />;
  }

  return (
    <AttributesContent
      node={node}
      attributes={attributes}
      theme={theme}
      location={location}
      organization={organization}
      project={project}
    />
  );
}

// IssueList colors its severity icons from the trace grid CSS variables, which
// the trace waterfall normally provides via an ancestor. This panel isn't nested
// under the waterfall, so scope those variables here.
const StyledIssueList = styled(IssueList)`
  ${traceGridCssVariables}
  flex-shrink: 0;
`;

function SpanDetailSkeleton({embedded}: {embedded?: boolean}) {
  return (
    <SpanDetailCard embedded={embedded}>
      <Stack gap="sm" flexShrink={0}>
        <Flex align="center" gap="lg">
          <Placeholder height="16px" width="16px" />
          <Placeholder height="16px" width="180px" />
        </Flex>
        <Placeholder height="14px" width="160px" />
      </Stack>
      <Stack gap="md" flexShrink={0}>
        <Placeholder height="16px" width="60px" />
        <SpanMetadataSkeleton />
      </Stack>
      <SpanTabsSkeleton />
    </SpanDetailCard>
  );
}

function SpanMetadataSkeleton() {
  return (
    <Grid columns="max-content minmax(0, 1fr)" gap="md lg" align="center">
      <Placeholder height="14px" width="80px" />
      <Placeholder height="14px" width="200px" />
      <Placeholder height="14px" width="60px" />
      <Placeholder height="14px" width="160px" />
    </Grid>
  );
}

function SpanTabsSkeleton() {
  return (
    <Fragment>
      <Flex gap="lg" flexShrink={0}>
        <Placeholder height="16px" width="44px" />
        <Placeholder height="16px" width="56px" />
        <Placeholder height="16px" width="96px" />
      </Flex>
      <Placeholder height="240px" width="100%" />
    </Fragment>
  );
}
