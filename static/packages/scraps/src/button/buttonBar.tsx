import type * as React from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Grid, type GridProps} from '@sentry/scraps/layout';
import {SizeProvider} from '@sentry/scraps/sizeContext';

export interface ButtonBarProps extends Omit<GridProps, 'gap'> {
  children: NonNullable<React.ReactNode>;
  orientation?: 'horizontal' | 'vertical';
  size?: 'xs' | 'sm' | 'md';
}

export const ButtonBar = styled(
  ({children, orientation = 'horizontal', size, ...props}: ButtonBarProps) => {
    const content = (
      <Grid
        flow={orientation === 'horizontal' ? 'column' : 'row'}
        align="center"
        gap="0"
        {...props}
      >
        {children}
      </Grid>
    );

    if (size) {
      return <SizeProvider size={size}>{content}</SizeProvider>;
    }

    return content;
  }
)<ButtonBarProps>`
  /* Raised buttons show borders on both sides. Useful to create pill bars */
  & > .active {
    z-index: 2;
  }

  & > [role='presentation'],
  & > .dropdown,
  & > button,
  & > input,
  & > a {
    /* Dropdown menu wrappers use display: contents, so they never form a
       containing block. Positioning them anyway makes Floating UI clamp the
       menu's max-height to clipping ancestors it can actually escape, such as
       table header cells. */
    &:not([role='presentation']) {
      position: relative;
    }

    /* A bar can mix element types. Skip inline Emotion style tags when
       checking whether an item has a preceding sibling. */
    ${p =>
      p.orientation === 'vertical'
        ? css`
            /* First button is square on the bottom side */
            &:not(:not(style) ~ *):not(:last-child) {
              border-bottom-left-radius: 0;
              border-bottom-right-radius: 0;

              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-bottom-left-radius: 0;
                border-bottom-right-radius: 0;
              }
            }

            /* Middle buttons are square */
            &:not(:last-child):is(:not(style) ~ *),
            &:not(:last-child):is(:not(style) ~ *)[role='presentation'] > button,
            &:not(:last-child):is(:not(style) ~ *)[role='presentation'] > a {
              border-radius: 0;

              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-radius: 0;
              }
            }

            /* Middle buttons only need one border so we don't get a double line */
            & + [role='presentation'] > button,
            & + [role='presentation'] > a,
            & + .dropdown:not(:last-child),
            & + a:not(:last-child),
            & + input:not(:last-child),
            & + button:not(:last-child) {
              margin-top: -1px;
            }

            /* Last button is square on the top side */
            &:last-child:is(:not(style) ~ *) {
              border-top-left-radius: 0;
              border-top-right-radius: 0;
              margin-top: -1px;

              &[role='presentation'] > button,
              &[role='presentation'] > a,
              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-top-left-radius: 0;
                border-top-right-radius: 0;
                margin-top: -1px;
              }
            }
          `
        : css`
            /* First button is square on the right side */
            &:not(:not(style) ~ *):not(:last-child) {
              border-top-right-radius: 0;
              border-bottom-right-radius: 0;

              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-top-right-radius: 0;
                border-bottom-right-radius: 0;
              }
            }

            /* Middle buttons are square */
            &:not(:last-child):is(:not(style) ~ *),
            &:not(:last-child):is(:not(style) ~ *)[role='presentation'] > button,
            &:not(:last-child):is(:not(style) ~ *)[role='presentation'] > a {
              border-radius: 0;

              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-radius: 0;
              }
            }

            /* Middle buttons only need one border so we don't get a double line */
            & + [role='presentation'] > button,
            & + [role='presentation'] > a,
            & + .dropdown:not(:last-child),
            & + a:not(:last-child),
            & + input:not(:last-child),
            & + button:not(:last-child) {
              margin-left: -1px;
            }

            /* Last button is square on the left side */
            &:last-child:is(:not(style) ~ *) {
              border-top-left-radius: 0;
              border-bottom-left-radius: 0;
              margin-left: -1px;

              &[role='presentation'] > button,
              &[role='presentation'] > a,
              & > .dropdown-actor > button,
              & > .dropdown-actor > a {
                border-top-left-radius: 0;
                border-bottom-left-radius: 0;
                margin-left: -1px;
              }
            }
          `}
  }
`;
