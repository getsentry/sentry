import type * as React from 'react';
import {createContext, useContext} from 'react';
import {ClassNames, css, jsx} from '@emotion/react';

type LayerElement = 'div' | 'main' | 'section' | 'header' | 'nav' | 'aside' | 'footer';

export type LayerElevation = 'low' | 'medium' | 'high';

export type LayerPlacement = 'behind' | 'raised';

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

const ELEVATION_ORDER: Record<LayerElevation, number> = {low: 1, medium: 2, high: 3};

const LayerElevationContext = createContext<LayerElevation | undefined>(undefined);

/**
 * Returns the elevation of the nearest Layer that sets one, which sets the
 * shadow of overlay Surfaces inside it.
 */
export function useLayerElevation(): LayerElevation | undefined {
  return useContext(LayerElevationContext);
}

interface LayerBaseProps {
  /**
   * How deep this Layer is. Overlay Surfaces inside it take their shadow from
   * it, and Layers inside it without their own elevation inherit it for their
   * Surfaces. A `raised` Layer paints above `raised` siblings with a lower
   * elevation, using only the elevation set on it, so changing a parent's
   * shadow never reorders its children.
   */
  elevation?: LayerElevation;
  /**
   * Moves this Layer out of DOM order within its parent Layer. `raised` paints
   * it above its siblings, and `behind` paints it under the rest of its
   * parent's content, such as a decorative background. It never moves it past
   * a sibling of the parent Layer.
   *
   * Pass a value for each interaction state to change it on hover or focus,
   * such as `{hover: 'raised'}`.
   *
   * It sets `position: relative` in a cascade layer, so any `position` the
   * element sets itself, such as `sticky`, wins.
   */
  placement?: Interactive<LayerPlacement>;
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

function zIndexFor(placement: LayerPlacement, elevation: LayerElevation | undefined) {
  return placement === 'behind' ? -1 : ELEVATION_ORDER[elevation ?? 'low'];
}

function layerStyles(
  placement: Interactive<LayerPlacement> | undefined,
  elevation: LayerElevation | undefined
) {
  const placements = typeof placement === 'object' ? placement : {rest: placement};
  return css`
    isolation: isolate;
    ${
      Object.values(placements).some(Boolean) &&
      css`
        @layer scraps-layer-defaults {
          position: relative;
        }
      `
    }
    ${STATE_SELECTORS.map(([state, selector]) => {
      const statePlacement = placements[state];
      return statePlacement
        ? css`
            ${selector} {
              z-index: ${zIndexFor(statePlacement, elevation)};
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
  const parentElevation = useLayerElevation();
  const elevation = props.elevation ?? parentElevation;
  const styles = layerStyles(props.placement, props.elevation);

  if (isRenderProps(props)) {
    const {children} = props;
    return (
      <LayerElevationContext value={elevation}>
        <ClassNames>{({css: cx}) => children({className: cx(styles)})}</ClassNames>
      </LayerElevationContext>
    );
  }

  const {as = 'div', elevation: _, placement: __, ...rest} = props;
  return (
    <LayerElevationContext value={elevation}>
      {/* JSX would check `ref` against one element's instance type; the
          HTMLElement ref covers every LayerElement. */}
      {jsx(as, {...rest, css: styles})}
    </LayerElevationContext>
  );
}

function isRenderProps(props: LayerProps): props is LayerRenderProps {
  return typeof props.children === 'function';
}
