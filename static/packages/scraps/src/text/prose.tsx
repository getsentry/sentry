import type * as React from 'react';
import type {Theme} from '@emotion/react';
import styled, {type StyledComponent} from '@emotion/styled';

import {inlineCodeStyles} from '@sentry/scraps/code/inlineCode';
import {kbdStyles} from '@sentry/scraps/hotkey/kbd';

export type ProseProps<T extends keyof HTMLElementTagNameMap = 'div'> = {
  as?: T;
  children?: React.ReactNode;
  ref?: React.Ref<HTMLElementTagNameMap[T] | null>;
} & React.HTMLAttributes<HTMLElementTagNameMap[T]>;

export const Prose: StyledComponent<
  ProseProps<keyof HTMLElementTagNameMap> & {theme?: Theme}
> = styled('article', {shouldForwardProp: prop => prop !== 'as' && prop !== 'theme'})`
  /* stylelint-disable no-descending-specificity */
  h1,
  h2,
  h3,
  h4,
  h5,
  h6,
  p,
  /* Exclude ol/ul elements inside interactive selectors/menus */
  ul:not([role='listbox'], [role='grid'], [role='menu']),
  ol:not([role='listbox'], [role='grid'], [role='menu']),
  table,
  dl,
  blockquote,
  form,
  pre,
  .auto-select-text,
  .section,
  [class^='highlight-'] {
    margin-bottom: ${p => p.theme.space['2xl']};

    &:last-child {
      margin-bottom: 0;
    }
  }
  code:not(pre code) {
    ${p => inlineCodeStyles(p.theme)};
  }
  kbd {
    ${p => kbdStyles(p.theme)};
  }
  /* stylelint-enable */
`;
