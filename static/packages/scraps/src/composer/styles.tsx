import type * as React from 'react';
import styled from '@emotion/styled';

import {ListBox} from '@sentry/scraps/compactSelect';
import {Input} from '@sentry/scraps/input';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {FormSize} from '@sentry/scraps/theme';

// Emotion retains Input's ref type after changing the rendered element.
const InputDiv = Input.withComponent('div') as React.ComponentType<
  React.ComponentPropsWithRef<'div'> & {size?: FormSize}
>;

export const ComposerEditor = styled(InputDiv)`
  height: auto;
  overflow: auto;
  resize: none;
  cursor: text;
  line-height: ${p => p.theme.font.lineHeight.comfortable};
  white-space: pre-wrap;
  overflow-wrap: anywhere;

  /* iOS Safari zooms the page when focusing an editable element with text
     smaller than 16px, which can push adjacent controls such as a send button
     off-screen. */
  @media (hover: none) and (pointer: coarse) {
    font-size: ${p => p.theme.font.size.lg};
  }

  & p {
    margin: 0;
  }

  .composer-text-bold {
    font-weight: ${p => p.theme.font.weight.sans.medium};
  }

  .composer-text-italic {
    font-style: italic;
  }

  .composer-text-strikethrough {
    text-decoration: line-through;
  }

  .composer-text-underline {
    color: ${p => p.theme.tokens.content.accent};
    text-decoration: underline;
    text-underline-offset: 2px;
  }

  .composer-text-code {
    border-radius: ${p => p.theme.radius.xs};
    padding: 0 ${p => p.theme.space['2xs']};
    background: ${p => p.theme.tokens.background.secondary};
    font-family: ${p => p.theme.font.family.mono};
    font-size: 0.9em;
  }

  /* Markdown syntax stays in the text; hidden markers take no space. */
  [data-composer-marker] {
    color: ${p => p.theme.tokens.content.secondary};
  }

  [data-composer-marker][data-hidden] {
    font-size: 0;
  }

  /* Hidden line markers keep their width, drawn as the rendered bullet,
     number, quote bar, or rule. */
  [data-composer-marker='line'][data-hidden] {
    position: relative;
    font-size: inherit;
    color: transparent;

    &::before {
      position: absolute;
      left: 0;
      color: ${p => p.theme.tokens.content.secondary};
      white-space: nowrap;
    }

    &[data-markdown-line='bullet']::before {
      content: '•';
    }

    &[data-markdown-line='ordered']::before {
      left: auto;
      right: 0.25em;
      content: attr(data-number);
    }

    &[data-markdown-line='quote']::before {
      content: '│';
    }

    &[data-markdown-line='rule'] {
      display: inline-block;
      width: 100%;
      height: 0;
      border-top: 1px solid ${p => p.theme.tokens.border.primary};
      vertical-align: middle;
      font-size: 0;

      &::before {
        content: none;
      }
    }

    &[data-markdown-line='code']::before,
    &[data-markdown-line='text']::before {
      content: none;
    }
  }

  /* Lexical always renders a paragraph, so the placeholder keys off the
     controlled value instead of :empty. */
  &[data-empty]::before {
    position: absolute;
    color: ${p => p.theme.tokens.content.secondary};
    content: attr(data-placeholder);
    pointer-events: none;
    white-space: pre-wrap;
  }
`;

/**
 * Wraps rendered mentions. It is inline so line wrapping, selection
 * highlighting, and caret movement treat a mention like a run of text.
 */
export const MentionChip = styled('span')`
  border-radius: ${p => p.theme.radius.xs};
  padding: 0 ${p => p.theme.space['2xs']};
  background: ${p => p.theme.tokens.background.transparent.accent.muted};
  color: ${p => p.theme.tokens.content.accent};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  box-decoration-break: clone;
  -webkit-box-decoration-break: clone;
`;

export const CaretAnchor = styled('span')`
  position: absolute;
  left: 0;
  top: 0;
  width: 1px;
  height: 1px;
  visibility: hidden;
  pointer-events: none;
`;

export const SuggestionListBox = styled(ListBox)`
  min-width: 220px;
  max-width: 360px;
  max-height: 200px;
`;

export function SuggestionHint({children}: {children: React.ReactNode}) {
  return (
    <Flex aria-hidden padding="xs md" borderTopColor="primary">
      <Text size="xs" variant="muted">
        {children}
      </Text>
    </Flex>
  );
}

export function SuggestionStatus({children}: {children: React.ReactNode}) {
  return (
    <Flex align="center" justify="center" minHeight="64px" padding="md">
      <Text as="p" size="sm" variant="muted" align="center">
        {children}
      </Text>
    </Flex>
  );
}
