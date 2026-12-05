import type * as React from 'react';
import {type Theme} from '@emotion/react';

import {type FormSize, type StrictCSSObject} from '@sentry/scraps/theme';

import {midnightInputInset} from '../theme/midnight';

export interface InputStylesProps {
  monospace?: boolean;
  nativeSize?: React.InputHTMLAttributes<HTMLInputElement>['size'];
  readOnly?: React.InputHTMLAttributes<HTMLInputElement>['readOnly'];
  size?: FormSize;
  type?: React.HTMLInputTypeAttribute;
}

export function getInputChrome(theme: Theme) {
  const isMidnight = theme.type === 'dark' && theme.themeDark === 'midnight';
  const border = isMidnight
    ? theme.tokens.interactive.transparent.neutral.border
    : theme.tokens.border.primary;
  const inset = isMidnight
    ? midnightInputInset
    : theme.tokens.interactive.chonky.debossed.neutral.chonk;

  return {
    border: `1px solid ${border}`,
    backgroundClip: isMidnight ? 'padding-box' : undefined,
    boxShadow: `0px 1px 0px 0px ${inset} inset`,
  } satisfies StrictCSSObject;
}

export const inputStyles = ({
  theme,
  monospace,
  readOnly,
  size = 'md',
}: InputStylesProps & {theme: Theme}): StrictCSSObject => {
  const chrome = getInputChrome(theme);

  return {
    display: 'block',
    width: '100%',
    color: theme.tokens.content.primary,
    backgroundColor: theme.tokens.interactive.chonky.debossed.neutral.background,
    ...chrome,
    fontFamily: theme.font.family[monospace ? 'mono' : 'sans'],
    fontWeight: theme.font.weight[monospace ? 'mono' : 'sans'].regular,
    resize: 'vertical',
    transition: `border ${theme.motion.smooth.fast}, box-shadow ${theme.motion.smooth.fast}`,
    ...(readOnly ? {cursor: 'default'} : {}),

    fontSize: theme.form[size].fontSize,
    height: theme.form[size].height,
    lineHeight: theme.form[size].lineHeight,
    minHeight: theme.form[size].minHeight,

    paddingBottom: theme.form[size].paddingBottom,
    paddingLeft: theme.form[size].paddingLeft,
    paddingRight: theme.form[size].paddingRight,
    paddingTop: theme.form[size].paddingTop,

    borderRadius: theme.form[size].borderRadius,

    '&::placeholder': {color: theme.tokens.content.secondary, opacity: 1},

    "&[disabled], &[aria-disabled='true']": {
      color: theme.tokens.content.disabled,
      cursor: 'not-allowed',
      opacity: '60%',

      '&::placeholder': {color: theme.tokens.content.disabled},
    },

    '&:focus, &:focus-visible, &:focus-within': theme.focusRing(chrome.boxShadow),
    "&[type='number']": {
      appearance: 'textfield',
      MozAppearance: 'textfield',
      fontVariantNumeric: 'tabular-nums',
    },
    '&::-webkit-outer-spin-button, &::-webkit-inner-spin-button': {
      WebkitAppearance: 'none',
      margin: 0,
    },
  };
};
