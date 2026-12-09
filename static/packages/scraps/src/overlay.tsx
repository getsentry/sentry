import type * as React from 'react';
import {useRef} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';
import type {Placement} from '@floating-ui/react-dom';

import type {OverlayArrowProps} from '@sentry/scraps/overlayArrow';
import {OverlayArrow} from '@sentry/scraps/overlayArrow';
import {PanelProvider} from '@sentry/scraps/panelProvider';
import {useExitAnimation, useIsPresent} from '@sentry/scraps/presence';
import {useStableMergeRef} from '@sentry/scraps/useStableMergeRef';

type OriginPoint = Partial<{x: number; y: number}>;

export interface OverlayProps
  extends React.HTMLAttributes<HTMLDivElement>, React.RefAttributes<HTMLDivElement> {
  /**
   * Whether the overlay should animate in/out. If true, we'll also need
   * the `placement` and `originPoint` props.
   */
  animated?: boolean;
  /**
   * Props to be passed into <OverlayArrow />. If undefined, the overlay will
   * render with no arrow.
   */
  arrowProps?: OverlayArrowProps;
  children?: React.ReactNode;
  /**
   * The CSS styles for the "origin point" over the overlay. Typically this
   * would be the arrow (or tip).
   */
  originPoint?: OriginPoint;
  /**
   * Indicates where the overlay is placed. This is useful for the animation to
   * be animated 'towards' the placment origin, giving it a pleasing effect.
   */
  placement?: Placement;
}

/**
 * Used to compute the transform origin to give the scale-down micro-animation
 * a pleasant feeling. Without this the animation can feel somewhat 'wrong'
 * since the direction of the scale isn't towards the reference element
 */
function computeOriginFromArrow(placement?: Placement, originPoint?: OriginPoint) {
  const simplePlacement = placement?.split('-')[0];
  const {y, x} = originPoint ?? {};

  // XXX: Bottom means the arrow will be pointing up.
  switch (simplePlacement) {
    case 'top':
      return `${x ? `${x}px` : '50%'} 100%`;
    case 'bottom':
      return `${x ? `${x}px` : '50%'} 0`;
    case 'left':
      return `100% ${y ? `${y}px` : '50%'}`;
    case 'right':
      return `0 ${y ? `${y}px` : '50%'}`;
    default:
      return '50% 50%';
  }
}

/**
 * A overlay component that has an optional nice ease in animation along with
 * a scale-down animation that animates towards an origin (think a tooltip
 * pointing at something).
 *
 * If animated (`animated` prop is true), should be used within a
 * `<Presence />` from `@sentry/scraps/presence` to also animate out.
 */
export function Overlay({
  ref,
  children,
  arrowProps,
  animated,
  placement,
  originPoint,
  style,
  ...props
}: OverlayProps) {
  const innerRef = useRef<HTMLDivElement>(null);
  const mergeRef = useStableMergeRef<HTMLDivElement>(innerRef);
  const isPresent = useExitAnimation(innerRef);

  return (
    <OverlayInner
      {...props}
      style={
        animated
          ? {...style, transformOrigin: computeOriginFromArrow(placement, originPoint)}
          : style
      }
      data-overlay
      data-animated={animated ? '' : undefined}
      data-exiting={animated && !isPresent ? '' : undefined}
      ref={mergeRef(ref)}
      placement={placement}
    >
      {arrowProps != null && <OverlayArrow {...arrowProps} />}
      <PanelProvider>{children}</PanelProvider>
    </OverlayInner>
  );
}

const overlayEnter = keyframes`
  from {
    opacity: 0;
  }
`;

const overlayExit = keyframes`
  to {
    opacity: 0;
    transform: scale(0.95);
  }
`;

const OverlayInner = styled('div')<{placement?: OverlayProps['placement']}>`
  position: relative;
  background: ${p => p.theme.tokens.background.overlay};
  border-radius: ${p => p.theme.radius.md};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  box-shadow: 0 2px 0 ${p => p.theme.tokens.border.primary};
  font-size: ${p => p.theme.font.size.md};

  /* Override z-index from useOverlayPosition */
  z-index: ${p => p.theme.zIndex.dropdown} !important;
  will-change: transform, opacity;

  &[data-animated] {
    animation: ${overlayEnter} 200ms ease-out;
  }

  &[data-animated][data-exiting] {
    animation: ${overlayExit} 200ms ease-in 100ms forwards;
  }

  @media (prefers-reduced-motion: reduce) {
    &[data-animated],
    &[data-animated][data-exiting] {
      animation: none;
    }
  }
`;

interface PositionWrapperProps extends React.HTMLAttributes<HTMLDivElement> {
  /**
   * Determines the zindex over the position wrapper
   */
  zIndex: number;
  ref?: React.Ref<HTMLDivElement>;
}

/**
 * The PositionWrapper should be used when you're using the AnimatedOverlay as
 * part of dynamically positioned component (useOverlayPosition). Generally
 * this component will receive the `overlayProps`.
 *
 * This component ensures the wrapped AnimatedOverlay will not receive pointer
 * events while it is being animated out. Especially useful since the
 * `overlayProps` includes a onMouseEnter to allow the overlay to be hovered,
 * which we would not want while its fading away.
 */
export function PositionWrapper({ref, zIndex, style, ...props}: PositionWrapperProps) {
  const isPresent = useIsPresent();
  return (
    <div
      {...props}
      ref={ref}
      style={{...style, zIndex, pointerEvents: isPresent ? 'auto' : 'none'}}
    />
  );
}
