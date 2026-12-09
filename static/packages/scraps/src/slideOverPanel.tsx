import type * as React from 'react';
import {useEffect, useId, useRef, useState, useTransition} from 'react';
import isPropValid from '@emotion/is-prop-valid';
import {css, keyframes} from '@emotion/react';
import styled from '@emotion/styled';

import {BoundaryContextProvider} from '@sentry/scraps/boundaryContext';
import {useOverlayContext} from '@sentry/scraps/overlayContext';
import {useExitAnimation} from '@sentry/scraps/presence';
import {useStableMergeRef} from '@sentry/scraps/useStableMergeRef';

const RIGHT_SIDE_PANEL_WIDTH = '50vw';
const LEFT_SIDE_PANEL_WIDTH = '40vw';
const PANEL_HEIGHT = '50vh';

// Percentages resolve against the panel's own width, so it starts fully
// off-screen whatever width it ends up at.
const COLLAPSED_TRANSFORMS = {
  bottom: `translateY(${PANEL_HEIGHT})`,
  right: 'translateX(100%)',
  left: 'translateX(-100%)',
};

interface ChildRenderProps {
  isOpening: boolean;
}

type ChildRenderFunction = (renderPropProps: ChildRenderProps) => React.ReactNode;

export type SlideOverPanelProps = {
  children: React.ReactNode | ChildRenderFunction;
  ariaLabel?: string;
  className?: string;
  'data-test-id'?: string;
  height?: string;
  mode?: 'blocking' | 'passive';
  panelWidth?: string;
  position?: 'right' | 'bottom' | 'left';
  ref?: React.Ref<HTMLDivElement>;
  tabIndex?: number;
  /** Override placement to clear banners above the panel. */
  topOffset?: string;
};

export function SlideOverPanel({
  'data-test-id': testId,
  mode = 'blocking',
  ariaLabel,
  children,
  className,
  height,
  position,
  panelWidth,
  ref,
  tabIndex,
  topOffset,
}: SlideOverPanelProps) {
  const {contentTop = '0px'} = useOverlayContext();
  const panelRef = useRef<HTMLDivElement>(null);
  const mergeRef = useStableMergeRef<HTMLDivElement>(panelRef);
  const isPresent = useExitAnimation(panelRef);

  const [isTransitioning, startTransition] = useTransition();

  // Defer rendering the children on initial mount. Here's how the flow works:
  //
  // 1. On mount (the first render), `isContentVisible` is set to `false` and
  // `isTransitioning` set to `false`. We render the children and pass
  // `isOpening: true`. The children may choose to show a fast-to-render
  // skeleton UI, or nothing.
  // 2. Immediately after mount, `useEffect` runs and schedules a transition
  // that will update `isContentVisible` state to `true`.
  // 3. The "transition" starts. This component renders with `isContentVisible`
  // set to `false` but `isTransitioning` set to `true`, since the transition is
  // running.
  // 4. The transition makes the state update. This component re-renders with
  // `isTransitioning` set to `false` and `isContentVisible` set to `true`. We
  // render the children with `isOpening: false`. The children render their full
  // contents in a lower priority lane. When the render is complete, the content
  // is displayed.
  // Subsequent updates of the `children` are not deferred.
  const [isContentVisible, setIsContentVisible] = useState(false);
  useEffect(() => {
    startTransition(() => {
      setIsContentVisible(true);
    });
  }, []);

  const id = useId();

  const renderFunctionProps: ChildRenderProps = {
    isOpening: isTransitioning || !isContentVisible,
  };

  return (
    <BoundaryContextProvider value={id}>
      <_SlideOverPanel
        ref={mergeRef(ref)}
        tabIndex={tabIndex}
        id={id}
        mode={mode}
        top={contentTop}
        topOffset={topOffset}
        height={height}
        position={position}
        data-exiting={isPresent ? undefined : ''}
        role="complementary"
        aria-hidden={false}
        aria-label={ariaLabel ?? 'slide out drawer'}
        className={className}
        data-test-id={testId}
        panelWidth={panelWidth}
      >
        {/* Render the child content. If it's a render prop, pass the `isOpening`
      prop. We expect the render prop to render a skeleton UI if `isOpening` is
      true. If `children` is not a render prop, render nothing while
      transitioning. */}
        {typeof children === 'function'
          ? children(renderFunctionProps)
          : renderFunctionProps.isOpening
            ? null
            : children}
      </_SlideOverPanel>
    </BoundaryContextProvider>
  );
}

const slideIn = keyframes`
  from {
    transform: var(--slide-over-collapsed);
    opacity: 0;
  }
`;

const slideOut = keyframes`
  to {
    transform: var(--slide-over-collapsed);
    opacity: 0;
  }
`;

/**
 * Slides in on mount. Inside a `<Presence>` from `@sentry/scraps/presence` it
 * also slides out before it unmounts.
 */
const _SlideOverPanel = styled('div', {
  shouldForwardProp: prop => prop !== 'height' && isPropValid(prop),
})<{
  height?: string;
  mode?: 'blocking' | 'passive';
  panelWidth?: string;
  position?: 'right' | 'bottom' | 'left';
  top?: string;
  topOffset?: string;
}>`
  position: fixed;

  top: ${p =>
    p.topOffset ??
    (p.position === 'left' || p.mode === 'passive' ? p.top : p.theme.space.xl)};
  height: ${p => p.height ?? 'auto'};
  right: ${p => (p.position === 'left' ? p.theme.space.xl : 0)};
  bottom: ${p => p.theme.space.xl};
  left: ${p => (p.position === 'left' ? 0 : p.theme.space.xl)};

  overflow: auto;
  pointer-events: auto;
  overscroll-behavior: contain;

  z-index: ${p => p.theme.zIndex.modal - 1};
  background: ${p => p.theme.tokens.background.overlay};
  box-shadow: ${p => p.theme.shadow.high};
  color: ${p => p.theme.tokens.content.primary};

  text-align: left;

  --slide-over-collapsed: ${p => COLLAPSED_TRANSFORMS[p.position ?? 'right']};
  /* Kept while open too, so the panel stays the containing block of
     fixed-position content inside it. */
  transform: translateX(0) translateY(0);
  animation: ${slideIn} ${p => p.theme.motion.spring.moderate};

  &[data-exiting] {
    animation: ${slideOut} ${p => p.theme.motion.spring.moderate} forwards;
  }

  @media (prefers-reduced-motion: reduce) {
    &,
    &[data-exiting] {
      animation: none;
    }
  }

  @media (min-width: ${p => p.theme.breakpoints.sm}) {
    ${p =>
      p.position === 'bottom'
        ? css`
            position: sticky;

            width: 100%;
            height: ${p.height ?? PANEL_HEIGHT};

            right: 0;
            bottom: 0;
            left: 0;
          `
        : p.position === 'right'
          ? css`
              position: fixed;

              width: ${p.panelWidth ?? RIGHT_SIDE_PANEL_WIDTH};
              height: ${
                p.height ?? (p.mode === 'passive' ? `calc(100% - ${p.top})` : '100%')
              };

              top: ${p.topOffset ?? (p.mode === 'passive' ? p.top : 0)};
              right: 0;
              bottom: 0;
              left: auto;
            `
          : css`
              position: relative;

              width: ${p.panelWidth ?? LEFT_SIDE_PANEL_WIDTH};
              min-width: 450px;
              height: ${
                p.height ?? (p.mode === 'passive' ? `calc(100% - ${p.top})` : '100%')
              };

              top: ${p.topOffset ?? (p.mode === 'passive' ? p.top : 0)};
              right: auto;
              bottom: 0;
              left: auto;
            `}
  }
`;
