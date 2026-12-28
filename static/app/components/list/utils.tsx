import type {Theme} from '@emotion/react';
import {css} from '@emotion/react';

const bulletStyle = (theme: Theme) => css`
  padding-left: ${theme.space['2xl']};
  list-style-type: circle;
  & > li::marker {
    color: ${theme.tokens.content.secondary};
  }
`;

type Options = {isSolid?: boolean};

const numericStyle = (theme: Theme, {isSolid = false}: Options) => css`
  /* Registered so 1lh resolves against the li, not the :before (which has its own font) */
  @property --list-item-line-height {
    syntax: '<length>';
    inherits: true;
    initial-value: 24px;
  }

  & > li {
    --list-item-line-height: 1lh;
    padding-left: ${theme.space['3xl']};
    :before {
      border-radius: 50%;
      position: absolute;
      counter-increment: numberedList;
      content: counter(numberedList);
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
      left: 0;
      line-height: ${theme.font.lineHeight.compressed};
      ${
        isSolid
          ? css`
              top: calc((var(--list-item-line-height) - 24px) / 2);
              width: 24px;
              height: 24px;
              font-weight: ${theme.font.weight.sans.regular};
              font-size: ${theme.font.size.sm};
              background-color: ${theme.tokens.background.warning.vibrant};
              color: ${theme.tokens.content.onVibrant.dark};
            `
          : css`
              top: 3px;
              width: 18px;
              height: 18px;
              font-weight: ${theme.font.weight.sans.medium};
              font-size: 10px;
              border: 1px solid ${theme.tokens.border.primary};
            `
      }
    }
  }
  counter-reset: numberedList 0;
`;

export const listSymbol = {
  numeric: 'numeric',
  'colored-numeric': 'colored-numeric',
  bullet: 'bullet',
};

export function getListSymbolStyle(theme: Theme, symbol: keyof typeof listSymbol) {
  switch (symbol) {
    case 'numeric':
      return numericStyle(theme, {});
    case 'colored-numeric':
      return numericStyle(theme, {isSolid: true});
    default:
      return bulletStyle(theme);
  }
}
