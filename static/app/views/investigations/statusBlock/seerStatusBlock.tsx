import {useState, type ReactNode} from 'react';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconCircleDashed} from '@sentry/icons/circleDashed';
import {IconFatal} from '@sentry/icons/fatal';
import {IconSeer} from '@sentry/icons/seer';
import {IconWarning} from '@sentry/icons/warning';

import {ThinkingBlock, type ToolCallStatus} from '@sentry/scraps/chat';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {SeerMarkdown} from 'sentry/components/seer/markdown';
import {t} from 'sentry/locale';
import {ToolCallGroup} from 'sentry/views/investigations/toolCallGroup';
import type {InvestigationToolActivity} from 'sentry/views/investigations/types';
import {ThinkingProse} from 'sentry/views/seerExplorer/components/chat/responseGroup';
import {CompactToolCall} from 'sentry/views/seerExplorer/components/chat/toolUse';

import {
  isCall,
  isThought,
  type SeerStatusActivity,
  type SeerStatusThought,
} from './statusActivity';

/**
 * Where an agentic run has got to, as one line the viewer can read without
 * opening anything.
 *
 * `running` covers every phase the agent moves through on its own — gathering
 * context, forming hypotheses, checking evidence, composing the report. They
 * differ in what they *say*, not in how they look, so they share one variant
 * and the caller supplies the sentence.
 *
 * The other three have all stopped. `awaitingInput` has stopped recoverably and
 * is the only one that asks for something back, which is why it is the only one
 * that renders an action.
 */
export type SeerStatusBlockVariant =
  | 'running'
  | 'awaitingInput'
  | 'failed'
  | 'complete'
  // Not one of the designed states. A cancelled run still has to render, and
  // falling through to `failed` would report a decision someone made as an
  // error, so it gets the neutral treatment instead of a red one.
  | 'cancelled';

/**
 * Only a state that has stopped and needs attention colours its title. A run
 * that is simply working, or has finished cleanly, leaves the sentence in the
 * ordinary heading colour and lets the header badge carry the state — otherwise every
 * status block on the page shouts.
 */
const TITLE_VARIANT = {
  running: undefined,
  awaitingInput: 'warning',
  failed: 'danger',
  complete: undefined,
  cancelled: 'muted',
} as const;

function StatusIcon({variant}: {variant: SeerStatusBlockVariant}) {
  switch (variant) {
    case 'running':
      // The same spinning Seer the agent's thinking block shows while it works,
      // so a running investigation reads as Seer at work wherever it appears.
      return <IconSeer size="sm" animation="loading" />;
    case 'awaitingInput':
      return <IconWarning size="sm" variant="warning" />;
    case 'failed':
      return <IconFatal size="sm" variant="danger" />;
    case 'complete':
      return <IconCircleCheckmark size="sm" variant="success" />;
    // A stopped run that is nobody's problem. A dashed ring reads as "this one
    // is not going anywhere" without claiming anything went wrong.
    case 'cancelled':
      return <IconCircleDashed size="sm" variant="muted" />;
    default:
      return null;
  }
}

/**
 * An investigation call's status in the chat's tool-call vocabulary, so it gets
 * the same glyph and label as a call in the Seer agent. The agent works its
 * statuses out from its own blocks and call records, so this projection's
 * statuses have no other mapping to reuse. A queued call, or a status Seer adds
 * before this code knows the name, is shown as waiting: the call exists but
 * nothing has come of it yet.
 */
function getToolCallStatus(status: InvestigationToolActivity['status']): ToolCallStatus {
  switch (status) {
    case 'running':
      return 'loading';
    case 'completed':
      return 'success';
    case 'failed':
      return 'failure';
    default:
      return 'pending';
  }
}

/**
 * Whether there is a call on both sides of the entry at `index`. Reasoning
 * between calls is set apart with extra space, as in the agent's thinking block;
 * reasoning at either end stays tight against the edge.
 */
function isBetweenCalls(toolActivity: SeerStatusActivity[], index: number) {
  return (
    toolActivity.slice(0, index).some(isCall) &&
    toolActivity.slice(index + 1).some(isCall)
  );
}

type ActivitySegment =
  | {index: number; kind: 'thought'; thought: SeerStatusThought}
  | {calls: InvestigationToolActivity[]; kind: 'calls'};

/**
 * The agent's reasoning, with each run of calls between two thoughts gathered
 * into one segment. A thought keeps its place in the full list, for spacing.
 */
function segmentActivity(toolActivity: SeerStatusActivity[]): ActivitySegment[] {
  const segments: ActivitySegment[] = [];
  toolActivity.forEach((activity, index) => {
    const last = segments.at(-1);
    if (isThought(activity)) {
      segments.push({kind: 'thought', thought: activity, index});
    } else if (last?.kind === 'calls') {
      last.calls.push(activity);
    } else {
      segments.push({kind: 'calls', calls: [activity]});
    }
  });
  return segments;
}

/**
 * What the agent is doing, drawn as the Seer agent's own thinking block: the
 * latest call is the live title, the agent's reasoning behind the current phase
 * is listed inside in the order it happened, and the run's clock sits on the
 * right. Each run of calls between two thoughts folds into its own line that
 * counts them. Unlike the agent's, the block starts closed even while the run
 * works, and so does each run of calls: the status line above already says
 * what the agent is doing, and the viewer opens either to see how.
 *
 * Before any call has landed the title is "Thinking", as the agent's is before
 * its first tool runs, so the block holds its place through phases that make no
 * calls instead of appearing and disappearing between them.
 *
 * It leaves out the agent's spinning Seer: the status block's icon already
 * spins beside it, and a second would show one loading state twice.
 */
function SeerThinking({
  startTime,
  toolActivity,
}: {
  startTime?: Date;
  toolActivity?: SeerStatusActivity[];
}) {
  // Without the run's own start, the clock counts from when the block appeared,
  // as the agent's does for a response that has only just begun.
  const [appearedAt] = useState(() => new Date());
  // Reasoning never titles the block, as in the agent's: the title says what the
  // agent is doing, and stays a call.
  const latestCall = toolActivity?.findLast(isCall);

  return (
    <Container data-test-id="seer-status-block-thinking">
      <ThinkingBlock
        title={latestCall?.title ?? t('Thinking')}
        startTime={startTime ?? appearedAt}
        showIcon={false}
        defaultExpanded={false}
      >
        {toolActivity?.length
          ? segmentActivity(toolActivity).map(segment =>
              segment.kind === 'thought' ? (
                <ThinkingProse
                  key={segment.thought.id}
                  data-spaced={isBetweenCalls(toolActivity, segment.index)}
                >
                  <SeerMarkdown raw={segment.thought.text} />
                </ThinkingProse>
              ) : (
                // Keyed by its first call, which stays put as later calls join it.
                <ToolCallGroup key={segment.calls[0]!.id} calls={segment.calls.length}>
                  {segment.calls.map(call => (
                    <CompactToolCall
                      key={call.id}
                      title={call.title}
                      status={getToolCallStatus(call.status)}
                    />
                  ))}
                </ToolCallGroup>
              )
            )
          : null}
      </ThinkingBlock>
    </Container>
  );
}

type SeerStatusBlockProps = {
  /** The sentence the block leads with, in the agent's voice. */
  title: string;
  variant: SeerStatusBlockVariant;
  /**
   * What the viewer can do about it. Only `awaitingInput` should supply one —
   * every other state is the agent's to advance, and an action would imply
   * otherwise.
   */
  action?: ReactNode;
  /**
   * Content under the description that a plain sentence can't carry, such as
   * the conclusion of a finished investigation.
   */
  children?: ReactNode;
  className?: string;
  /** The paragraph under the title. */
  description?: string;
  /**
   * How long the run has been going, already formatted (e.g. "101.5s"), shown
   * beside the title. The wired block leaves it out: a running block's live
   * clock is in its thinking block (see `startTime`), and the page header
   * carries the run's active time.
   */
  elapsed?: string;
  /**
   * A tally between the title and the description, e.g.
   * "4 possible causes · 9 checks completed". Only worth showing once there is
   * something to count.
   */
  meta?: string;
  /** The worker has not started the queued run yet. */
  showThinking?: boolean;
  /**
   * When the run started working, on this browser's clock. A running block's
   * thinking block counts up from it, so its clock is the run's rather than how
   * long the page has been open. Left out when the projection can't say, and
   * the clock then starts when the block appears.
   */
  startTime?: Date;
  /**
   * The tool calls behind the current phase, and the agent's reasoning between
   * them, latest last. A running block shows them in a closed thinking block
   * like the Seer agent's, with the latest call as its title and each run of
   * calls folded behind a line that counts them. Only a running block draws
   * them — once a run stops they are history, not status.
   */
  toolActivity?: SeerStatusActivity[];
  /**
   * A control on the right edge of the block, such as a link to open the
   * investigation. Unlike `action`, it is not a request for input.
   */
  trailing?: ReactNode;
};

/**
 * The status line above an agentic investigation's hypotheses.
 *
 * One component covers the whole run lifecycle because the shape never changes
 * — icon, sentence, elapsed time — only the words and the colour do. That
 * is deliberate: the block sits in a fixed spot above the hypotheses panel, and a
 * reader who has learned where to look for "what is Seer doing" should not have
 * to relearn it when the run changes state.
 *
 * It is presentational and knows nothing about the projection, so it can be
 * driven from a story, a fixture, or the live run.
 */
export function SeerStatusBlock({
  action,
  children,
  className,
  description,
  elapsed,
  meta,
  startTime,
  showThinking = true,
  title,
  toolActivity,
  trailing,
  variant,
}: SeerStatusBlockProps) {
  return (
    <Container
      className={className}
      borderColor="primary"
      radius="md"
      background="primary"
      padding="lg"
      data-test-id="seer-status-block"
      data-variant={variant}
    >
      {/*
       * The content and the trailing control centre against each other, so a
       * one-line status sits level with a button taller than it.
       */}
      <Flex gap="md" align="center">
        <Flex gap="md" align="start" flex="1 1 auto" minWidth="0">
          {/*
           * A fixed column so the title, the description and the action all line
           * up on the same left edge regardless of which icon is showing. `16px`
           * is the title's line height, which centres the icon against the first
           * line rather than the block.
           */}
          <Flex height="16px" align="center" justify="center" flex="0 0 auto">
            <StatusIcon variant={variant} />
          </Flex>

          <Stack gap="xs" flex="1 1 auto" minWidth="0">
            {/* The text lines sit `md` apart, so 8px between one line and the next. */}
            <Stack gap="md" minWidth="0">
              <Flex justify="between" align="center" gap="md">
                <Text size="md" bold variant={TITLE_VARIANT[variant]}>
                  {title}
                </Text>
                {elapsed ? (
                  <Text size="sm" variant="muted" monospace tabular wrap="nowrap">
                    {elapsed}
                  </Text>
                ) : null}
              </Flex>

              {meta ? (
                <Text size="sm" variant="muted">
                  {meta}
                </Text>
              ) : null}

              {description ? (
                <Text size="sm" density="comfortable">
                  {description}
                </Text>
              ) : null}

              {variant === 'running' && showThinking ? (
                <SeerThinking startTime={startTime} toolActivity={toolActivity} />
              ) : null}
            </Stack>

            {children}

            {action ? (
              <Container
                background="secondary"
                radius="md"
                padding="lg"

                data-test-id="seer-status-block-action"
              >
                {action}
              </Container>
            ) : null}
          </Stack>
        </Flex>

        {trailing ? <Flex flex="0 0 auto">{trailing}</Flex> : null}
      </Flex>
    </Container>
  );
}
