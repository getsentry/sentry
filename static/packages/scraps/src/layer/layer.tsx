import type * as React from 'react';
import {ClassNames, css, jsx} from '@emotion/react';

type LayerElement = 'div' | 'main' | 'section' | 'header' | 'nav' | 'aside' | 'footer';

export type LayerOrder = 'below' | 'default' | 'above';

type LayerState = 'rest' | 'hover' | 'focusWithin' | 'focusVisible' | 'active';

/**
 * The selector of each interaction state, in the order their styles apply, so
 * a later state wins when several match.
 */
const STATE_SELECTORS: Array<[LayerState, string]> = [
  ['rest', '&'],
  ['hover', '&:hover'],
  ['focusWithin', '&:focus-within'],
  ['focusVisible', '&:focus-visible'],
  ['active', '&:active'],
];

/**
 * One value, or a value for each interaction state, the way responsive props
 * take a value for each breakpoint.
 */
export type Interactive<T> = T | Partial<Record<LayerState, T>>;

const Z_INDEX: Record<LayerOrder, string> = {below: '-1', default: 'auto', above: '1'};

interface LayerBaseProps {
  /**
   * Moves this Layer out of DOM order within its parent Layer. `above` paints
   * it over its siblings, and `below` paints it under the rest of its parent's
   * content, such as a decorative background. `default` keeps DOM order, so a
   * state can undo another one. It never moves a Layer past a sibling of its
   * parent Layer, and siblings with the same order paint in DOM order.
   *
   * Pass a value for each interaction state to change it on hover or focus,
   * such as `{hover: 'above'}`.
   *
   * It sets `position: relative` in a cascade layer, so any `position` the
   * element sets itself, such as `sticky`, wins.
   */
  order?: Interactive<LayerOrder>;
}

interface LayerElementProps
  extends
    LayerBaseProps,
    Omit<React.HTMLAttributes<HTMLElement>, 'children' | 'className' | 'style'> {
  as?: LayerElement;
  children?: React.ReactNode;
  ref?: React.Ref<HTMLElement>;
}

interface LayerRenderProps extends LayerBaseProps {
  /**
   * Applies the Layer to an element you render, without a wrapper element.
   */
  children: (props: {className: string}) => React.ReactNode;
}

export type LayerProps = LayerElementProps | LayerRenderProps;

function layerStyles(order: Interactive<LayerOrder> | undefined) {
  const orders = typeof order === 'object' ? order : {rest: order};
  return css`
    isolation: isolate;
    ${
      Object.values(orders).some(value => value && value !== 'default') &&
      css`
        @layer scraps-layer-defaults {
          position: relative;
        }
      `
    }
    ${STATE_SELECTORS.map(([state, selector]) => {
      const stateOrder = orders[state];
      return stateOrder
        ? css`
            ${selector} {
              z-index: ${Z_INDEX[stateOrder]};
            }
          `
        : null;
    })}
  `;
}

/**
 * Creates a stacking context. Nothing inside a Layer can paint above a later
 * sibling Layer, whatever its `z-index`, so sibling Layers paint in DOM order.
 *
 * Floating UI such as tooltips, dropdowns, and modals belongs in the browser's
 * top layer, not in a Layer.
 */
export function Layer(props: LayerProps) {
  if (isRenderProps(props)) {
    const {children, order} = props;
    return (
      <ClassNames>
        {({css: cx}) => children({className: cx(layerStyles(order))})}
      </ClassNames>
    );
  }

  const {as = 'div', order, ...rest} = props;
  // JSX would check `ref` against one element's instance type; the HTMLElement
  // ref covers every LayerElement.
  return jsx(as, {...rest, css: layerStyles(order)});
}

function isRenderProps(props: LayerProps): props is LayerRenderProps {
  return typeof props.children === 'function';
}
