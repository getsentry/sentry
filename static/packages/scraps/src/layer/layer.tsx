import type * as React from 'react';
import {ClassNames, css, jsx} from '@emotion/react';

type LayerElement = 'div' | 'main' | 'section' | 'header' | 'nav' | 'aside' | 'footer';

interface LayerBaseProps {
  /**
   * Paints this Layer above its siblings in the parent Layer, whatever their
   * DOM order. It never lifts it above a sibling of the parent Layer.
   *
   * The element must be positioned (`relative`, `sticky`, `absolute`, or
   * `fixed`) or be a flex or grid item.
   */
  raised?: boolean;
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

function layerStyles(raised: boolean | undefined) {
  return css`
    isolation: isolate;
    ${raised && 'z-index: 1;'}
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
    const {children, raised} = props;
    return (
      <ClassNames>
        {({css: cx}) => children({className: cx(layerStyles(raised))})}
      </ClassNames>
    );
  }

  const {as = 'div', raised, ...rest} = props;
  // JSX would check `ref` against one element's instance type; the
  // HTMLElement ref covers every LayerElement.
  return jsx(as, {...rest, css: layerStyles(raised)});
}

function isRenderProps(props: LayerProps): props is LayerRenderProps {
  return typeof props.children === 'function';
}
