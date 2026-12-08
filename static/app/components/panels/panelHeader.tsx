import {css, type Theme} from '@emotion/react';
import styled from '@emotion/styled';

type Props = {
  /**
   * Do not add padding to left and right of the header
   */
  disablePadding?: boolean;
  /**
   * Usually we place controls at the right of a panel header, to make the
   * spacing between the edges correct we will want less padding on the right.
   * Use this when the panel has something such as buttons living there.
   */
  hasButtons?: boolean;
  /**
   * Use light text
   */
  lightText?: boolean;
};

const getPadding = ({disablePadding, hasButtons, theme}: Props & {theme: Theme}) => css`
  padding: ${hasButtons ? theme.space.md : theme.space.xl}
    ${disablePadding ? 0 : theme.space.xl};
`;

export const PanelHeader = styled('div')<Props>`
  display: flex;
  align-items: center;
  justify-content: space-between;

  /* Do not apply text styles to overlay elements such as dropdowns */
  > *:not(:has([data-overlay], button, a[role='button']), button, a[role='button']),
  &:not(:has(> *)) {
    color: ${p =>
      p.lightText ? p.theme.tokens.content.secondary : p.theme.tokens.content.primary};
    font-size: ${p => p.theme.font.size.sm};
    font-weight: ${p => p.theme.font.weight.sans.medium};
    text-transform: uppercase;
    line-height: ${p => p.theme.font.lineHeight.compressed};
  }

  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  /* Fit the inside edge of the panel's 1px border. */
  border-radius: calc(${p => p.theme.radius.md} - 1px)
    calc(${p => p.theme.radius.md} - 1px) 0 0;
  background: ${p => p.theme.tokens.background.secondary};
  position: relative;
  ${getPadding};
`;
