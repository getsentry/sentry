import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Flex, type FlexProps} from '@sentry/scraps/layout';

export const Row = styled('div', {
  shouldForwardProp: prop => prop !== 'collapsed' && prop !== 'withBorder',
})<{collapsed?: boolean; withBorder?: boolean}>`
  position: relative;
  display: flex;
  align-items: stretch;
  height: 24px;
  max-width: 100%;

  ${p =>
    p.withBorder &&
    css`
      border: 1px solid ${p.theme.tokens.border.secondary};
      border-radius: ${p.theme.radius.md};

      &:has([data-delete-token]:focus) {
        border-color: ${p.theme.tokens.focus.default};
      }
    `}

  /* Empty spacers must not consume a flex line. A wide _if function is
     max-width 100%, so even a few pixels of leading free text wrap onto
     their own row. Last-child still grows to fill leftover space.
     Mid-expression empty gaps keep a small hit target so deleting an
     operator does not leave an unclickable seam between tokens.
     Leading stays width 0 for layout, but overhangs into the grid padding
     so the start of an equation remains clickable. */
  ${p =>
    p.collapsed &&
    css`
      width: 0;
      min-width: 0;
      flex-grow: 0;
      flex-shrink: 0;
      flex-basis: 0;
      overflow: visible;

      &:first-child {
        padding-left: 9px;
        margin-left: -9px;
      }

      &:not(:first-child):not(:last-child) {
        width: 9px;
        min-width: 9px;
        flex-basis: 9px;
      }
    `}

  &:last-child {
    flex-grow: 1;
    min-width: 0;
    max-width: none;
    flex-basis: 0;
  }

  &[aria-invalid='true'] {
    input {
      color: ${p => p.theme.colors.red500};
    }
  }

  &[aria-selected='true'] {
    [data-hidden-text='true']::before {
      content: '';
      position: absolute;
      left: ${p => p.theme.space.xs};
      right: ${p => p.theme.space.xs};
      top: 0;
      bottom: 0;
      background-color: ${p => p.theme.colors.gray100};
    }
  }
`;

export function GridCell(props: FlexProps) {
  return <Flex align="center" position="relative" height="100%" {...props} />;
}

export function LeftGridCell(props: FlexProps) {
  return <GridCell paddingLeft="xs" {...props} />;
}
