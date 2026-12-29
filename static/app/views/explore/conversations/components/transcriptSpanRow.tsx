import type {ReactNode} from 'react';
import {css, useTheme} from '@emotion/react';

import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {AiSpanStatusIcon} from 'sentry/views/insights/pages/agents/components/aiSpanStatusIcon';
import {ScrubbedText} from 'sentry/views/insights/pages/agents/components/scrubbedText';
import type {AITraceSpanNode} from 'sentry/views/insights/pages/agents/utils/types';

interface TranscriptSpanRowProps {
  ariaLabel: string;
  isSelected: boolean;
  /** Right-aligned metadata, e.g. a `TurnMeta`. */
  meta: ReactNode;
  tag: ReactNode;
  node?: AITraceSpanNode;
  /** Omitted in a read-only transcript, where the row can't be selected. */
  onSelect?: () => void;
  /** One-line summary after the tag, e.g. a tool call's arguments. */
  preview?: string | null;
}

/**
 * A selectable one-line transcript row for a span that isn't a message, like a
 * tool call or an evaluation: status icon, tag and a monospace preview, with
 * the metadata right-aligned. Selection shows an outline.
 */
export function TranscriptSpanRow({
  ariaLabel,
  isSelected,
  meta,
  onSelect,
  tag,
  node,
  preview,
}: TranscriptSpanRowProps) {
  const theme = useTheme();
  // A read-only row doesn't react to hover.
  const hoverBackground = onSelect
    ? theme.tokens.interactive.transparent.neutral.background.hover
    : 'transparent';

  // Widen past the content so the outline clears the icon/duration, then pull
  // back with a negative margin to keep them message-aligned (no scraps prop
  // for negative margins or hover).
  // oxlint-disable-next-line react/todo
  const rowCss = css`
    width: calc(100% + ${theme.space.sm} * 2);
    margin: 0 -${theme.space.sm};
    &:hover {
      background: ${hoverBackground};
    }
  `;

  const selectProps = onSelect
    ? {
        role: 'button',
        tabIndex: 0,
        'aria-pressed': isSelected,
        'aria-label': ariaLabel,
        cursor: 'pointer' as const,
        onClick: (e: React.MouseEvent) => {
          e.stopPropagation();
          onSelect();
        },
        onKeyDown: (e: React.KeyboardEvent) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            e.stopPropagation();
            onSelect();
          }
        },
      }
    : {};

  return (
    <Container
      {...selectProps}
      radius="sm"
      padding="sm sm"
      css={rowCss}
      data-selected={isSelected}
      data-node-id={node?.id}
      style={
        isSelected
          ? {outline: `2px solid ${theme.tokens.focus.default}`, outlineOffset: '-2px'}
          : undefined
      }
    >
      <Flex align="center" justify="between" gap="md" width="100%">
        <Flex align="center" gap="sm" minWidth={0}>
          {node && <AiSpanStatusIcon node={node} />}
          {tag}
          {preview ? (
            <Text size="xs" monospace variant="muted" ellipsis>
              <ScrubbedText>{preview}</ScrubbedText>
            </Text>
          ) : null}
        </Flex>
        {meta}
      </Flex>
    </Container>
  );
}
