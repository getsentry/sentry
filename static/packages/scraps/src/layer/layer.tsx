import type * as React from 'react';
import {createContext, useContext} from 'react';
import {ClassNames, css, jsx} from '@emotion/react';

type LayerElement = 'div' | 'main' | 'section' | 'header' | 'nav' | 'aside' | 'footer';

export type LayerElevation = 'low' | 'medium' | 'high';

const ELEVATION_ORDER: Record<LayerElevation, number> = {low: 1, medium: 2, high: 3};

const LayerElevationContext = createContext<LayerElevation | undefined>(undefined);

/**
 * Returns the elevation of the nearest elevated Layer, which sets the shadow
 * of overlay Surfaces inside it.
 */
export function useLayerElevation(): LayerElevation | undefined {
  return useContext(LayerElevationContext);
}

interface LayerBaseProps {
  /**
   * Paints this Layer above its siblings in the parent Layer, whatever their
   * DOM order, and higher elevations above lower ones. It never lifts it
   * above a sibling of the parent Layer. Overlay Surfaces inside it take
   * their shadow from it.
   *
   * It sets `position: relative` in a cascade layer, so any `position` the
   * element sets itself, such as `sticky`, wins.
   */
  elevation?: LayerElevation;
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

function layerStyles(elevation: LayerElevation | undefined) {
  return css`
    isolation: isolate;
    ${
      elevation &&
      css`
        z-index: ${ELEVATION_ORDER[elevation]};
        @layer scraps-layer-defaults {
          position: relative;
        }
      `
    }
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
  const parentElevation = useLayerElevation();
  const elevation = props.elevation ?? parentElevation;

  if (isRenderProps(props)) {
    const {children} = props;
    return (
      <LayerElevationContext value={elevation}>
        <ClassNames>
          {({css: cx}) => children({className: cx(layerStyles(props.elevation))})}
        </ClassNames>
      </LayerElevationContext>
    );
  }

  const {as = 'div', elevation: _, ...rest} = props;
  return (
    <LayerElevationContext value={elevation}>
      {/* JSX would check `ref` against one element's instance type; the
          HTMLElement ref covers every LayerElement. */}
      {jsx(as, {...rest, css: layerStyles(props.elevation)})}
    </LayerElevationContext>
  );
}

function isRenderProps(props: LayerProps): props is LayerRenderProps {
  return typeof props.children === 'function';
}
