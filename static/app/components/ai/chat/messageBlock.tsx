import type {KeyboardEvent, MouseEvent, ReactNode} from 'react';
import {css, useTheme, type Theme} from '@emotion/react';

import {MessageRow, UserMessage} from '@sentry/scraps/chat';
import {Container, Flex} from '@sentry/scraps/layout';

/**
 * Presentational message bubbles shared across AI chat surfaces. Each wraps the
 * scraps `MessageRow` primitive to own alignment; callers pass the rendered
 * content as children. Mirrors Seer Explorer: user bubbles right-aligned,
 * assistant bubbles left-aligned.
 */

/** Max width shared by the user and assistant message bubbles. */
const AI_MESSAGE_MAX_WIDTH = '800px';

interface MessageBlockProps {
  children: ReactNode;
  className?: string;
  /** Fill the bubble to its max-width instead of shrinking to fit the content. */
  expand?: boolean;
  /** Whether this message is currently selected. */
  isSelected?: boolean;
  /** Called when the user clicks the message bubble. */
  onClick?: () => void;
}

function getBubbleProps({
  isSelected,
  onClick,
}: Pick<MessageBlockProps, 'isSelected' | 'onClick'>) {
  return {
    'data-selected': isSelected,
    ...(onClick && {
      role: 'button',
      tabIndex: 0,
      'aria-pressed': Boolean(isSelected),
      onClick: (e: MouseEvent) => {
        // Links and toggles inside the message have their own action.
        if (e.target instanceof Element && e.target.closest('a, button, summary')) {
          return;
        }
        onClick();
      },
      onKeyDown: (e: KeyboardEvent) => {
        if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onClick();
        }
      },
    }),
  };
}

const selectableCss = (theme: Theme) => css`
  &[role='button'] {
    cursor: pointer;
    &:hover {
      opacity: 0.85;
    }
  }
  &[data-selected='true'] {
    outline: 2px solid ${theme.tokens.focus.default};
    outline-offset: -2px;
  }
`;

export function UserMessageBlock({
  children,
  className,
  expand,
  isSelected,
  onClick,
}: MessageBlockProps) {
  return (
    <MessageRow from="user" density="compact" className={className}>
      {/* Placeholder for spacing as we want to keep the right aligned look even on smaller screens */}
      <Container paddingLeft="3xl" flexShrink={0} />
      <UserMessage
        maxWidth={AI_MESSAGE_MAX_WIDTH}
        width={expand ? '100%' : 'fit-content'}
        css={selectableCss}
        {...getBubbleProps({isSelected, onClick})}
      >
        {children}
      </UserMessage>
    </MessageRow>
  );
}

interface AssistantMessageBlockProps extends MessageBlockProps {
  /** Content rendered to the right of the bubble (e.g. cost/time metadata). */
  meta?: ReactNode;
}

/**
 * Assistant text output as a left-aligned accent bubble mirroring
 * `UserMessageBlock`'s width.
 */
export function AssistantMessageBlock({
  children,
  className,
  expand,
  meta,
  isSelected,
  onClick,
}: AssistantMessageBlockProps) {
  const theme = useTheme();

  // oxlint-disable-next-line react/todo
  const bubbleCss = css`
    overflow-wrap: anywhere;
    background: ${theme.tokens.background.transparent.accent.muted};
    ${selectableCss(theme)}
  `;

  return (
    <MessageRow from="assistant" density="compact" className={className}>
      <Flex justify="between" align="start" gap="md" width="100%">
        <Container
          maxWidth={AI_MESSAGE_MAX_WIDTH}
          width={expand ? '100%' : 'fit-content'}
          minWidth={0}
          padding="md"
          radius="xs"
          css={bubbleCss}
          {...getBubbleProps({isSelected, onClick})}
        >
          {children}
        </Container>
        {meta}
      </Flex>
    </MessageRow>
  );
}
