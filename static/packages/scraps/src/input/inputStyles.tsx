import type * as React from 'react';
import {type Theme} from '@emotion/react';

import {type FormSize, type StrictCSSObject} from '@sentry/scraps/theme';

export interface InputStylesProps {
  monospace?: boolean;
  nativeSize?: React.InputHTMLAttributes<HTMLInputElement>['size'];
  readOnly?: React.InputHTMLAttributes<HTMLInputElement>['readOnly'];
  size?: FormSize;
  type?: React.HTMLInputTypeAttribute;
}

export const inputStyles = ({
  theme,
  monospace,
  readOnly,
  size = 'md',
}: InputStylesProps & {theme: Theme}): StrictCSSObject => {
  const boxShadow = `0px 1px 0px 0px ${theme.tokens.interactive.chonky.debossed.neutral.chonk} inset`;

  return {
    display: 'block',
    width: '100%',
    color: theme.tokens.content.primary,
    backgroundColor: theme.tokens.interactive.chonky.debossed.neutral.background,
    boxShadow,
    border: `1px solid ${theme.tokens.border.primary}`,
    fontFamily: theme.font.family[monospace ? 'mono' : 'sans'],
    fontWeight: theme.font.weight[monospace ? 'mono' : 'sans'].regular,
    resize: 'vertical',
    transition: `border ${theme.motion.smooth.fast}, box-shadow ${theme.motion.smooth.fast}`,
    ...(readOnly ? {cursor: 'default'} : {}),

    fontSize: theme.form[size].fontSize,
    // iOS Safari zooms the page when a field with text under 16px gets focus.
    '@media (hover: none) and (pointer: coarse)': {fontSize: theme.font.size.lg},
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

    '&:focus, &:focus-visible, :focus-within': {...theme.focusRing(boxShadow)},
    "&[type='number']": {
      appearance: 'textfield',
      MozAppearance: 'textfield',
      fontVariantNumeric: 'tabular-nums',
    },
    // On native date and time controls, iOS Safari forces `box-sizing: content-box`,
    // which makes them overflow their container. `appearance: none` prevents that.
    // The grid centers the value and keeps the picker icon at the end.
    "&:is([type='date'], [type='datetime-local'], [type='month'], [type='time'], [type='week'])":
      {
        appearance: 'none',
        display: 'grid',
        alignItems: 'center',
        paddingTop: 0,
        paddingBottom: 0,
      },
    // iOS Safari centers the value by default.
    '&::-webkit-date-and-time-value': {textAlign: 'start'},
    '&::-webkit-outer-spin-button, &::-webkit-inner-spin-button': {
      WebkitAppearance: 'none',
      margin: 0,
    },
  };
};
