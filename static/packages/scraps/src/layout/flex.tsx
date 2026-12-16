import type * as React from 'react';
import styled from '@emotion/styled';

import type {CSS} from '@sentry/scraps/cssTypes';
import type {SpaceSize} from '@sentry/scraps/theme';

import {
  Container,
  type ContainerElement,
  type ContainerProps,
  type ContainerPropsWithRenderFunction,
} from './container';
import {
  FLEX_JUSTIFY_CONTENT,
  type FlexJustify,
  getSpacing,
  rc,
  type Responsive,
} from './styles';

const omitFlexProps = new Set<keyof FlexLayoutProps | 'as'>([
  'as',
  'direction',
  'flex',
  'gap',
  'display',
  'align',
  'justify',
  'wrap',
]);

interface FlexLayoutProps {
  /**
   * Aligns flex items along the cross axis of the current line of flex items.
   * Uses CSS align-items property.
   */
  align?: Responsive<'start' | 'end' | 'center' | 'baseline' | 'stretch'>;
  /**
   * Specifies the direction of the flex items.
   */
  direction?: Responsive<'row' | 'row-reverse' | 'column' | 'column-reverse'>;
  /**
   * Specifies the display type of the flex container.
   */
  display?: Responsive<'flex' | 'inline-flex' | 'none'>;
  /**
   * Shorthand for the flex property.
   */
  flex?: Responsive<CSS['flex']>;
  /**
   * Specifies the spacing between flex items.
   */
  gap?: Responsive<SpaceSize | `${SpaceSize} ${SpaceSize}`>;
  /**
   * Aligns flex items along the block axis of the current line of flex items.
   * Uses CSS justify-content property.
   */
  justify?: Responsive<FlexJustify>;
  /**
   * Specifies the wrapping behavior of the flex items.
   */
  wrap?: Responsive<'nowrap' | 'wrap' | 'wrap-reverse'>;
}

export interface FlexProps<T extends ContainerElement = 'div'>
  extends ContainerProps<T>, FlexLayoutProps {
  display?: FlexLayoutProps['display'];
}

export interface FlexPropsWithRenderFunction<T extends ContainerElement = 'div'>
  extends ContainerPropsWithRenderFunction<T>, FlexLayoutProps {
  display?: FlexLayoutProps['display'];
}

export const Flex = styled(Container, {
  shouldForwardProp: prop => {
    return !omitFlexProps.has(prop as keyof FlexLayoutProps | 'as');
  },
})<FlexLayoutProps>`
  ${p => rc('display', p.display ?? 'flex', p.theme)};
  ${p => rc('order', p.order, p.theme)};
  ${p => rc('gap', p.gap, p.theme, getSpacing)};

  ${p => rc('flex-direction', p.direction, p.theme)};
  ${p => rc('flex-wrap', p.wrap, p.theme)};
  ${p => rc('flex', p.flex, p.theme)};
  ${p =>
    rc('justify-content', p.justify, p.theme, value =>
      value === undefined ? undefined : FLEX_JUSTIFY_CONTENT[value]
    )};

  ${p =>
    rc('align-items', p.align, p.theme, value => {
      switch (value) {
        case 'start':
          return 'flex-start';
        case 'end':
          return 'flex-end';
        default:
          return value;
      }
    })};
` as <T extends ContainerElement = 'div'>(
  props: FlexProps<T> | FlexPropsWithRenderFunction
) => React.ReactElement;
