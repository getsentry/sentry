import type * as React from 'react';
import type {Theme} from '@emotion/react';
import styled from '@emotion/styled';

import {inlineCodeStyles} from '@sentry/scraps/code/inlineCode';
import {kbdStyles} from '@sentry/scraps/hotkey/kbd';

export type ProseProps<T extends keyof HTMLElementTagNameMap = 'article'> = {
  as?: T;
  ref?: React.Ref<HTMLElementTagNameMap[T]>;
} & React.HTMLAttributes<HTMLElementTagNameMap[T]>;

const StyledProse = styled('article', {
  shouldForwardProp: prop => prop !== 'as' && prop !== 'theme',
})`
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

// Keep Emotion's static properties, but infer refs and events from the chosen tag.
export const Prose = StyledProse as Pick<typeof StyledProse, keyof typeof StyledProse> &
  (<T extends keyof HTMLElementTagNameMap = 'article'>(
    props: ProseProps<T> & {theme?: Theme}
  ) => React.ReactElement);
