import type * as React from 'react';
import {useId, useLayoutEffect, useRef, useSyncExternalStore} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';

import {useExitAnimation} from '@sentry/scraps/presence';
import {useResolvedTheme} from '@sentry/scraps/theme';

export interface BackdropProps extends Omit<
  React.DetailedHTMLProps<React.HTMLAttributes<HTMLDivElement>, HTMLDivElement>,
  'style' | 'className' | `on${string}`
> {
  zIndex: 'widgetBuilderDrawer' | 'drawer' | 'modal';
  'data-drawer-backdrop'?: string;
  'data-test-id'?: string;
  onClick?: (e: React.MouseEvent<HTMLDivElement>) => void;
}

// Backdrops in mount order. Hosts like GlobalModal and GlobalDrawer render in
// separate React trees, so stacking is tracked here instead of in context.
let mountedBackdrops: readonly string[] = [];
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getMountedBackdrops() {
  return mountedBackdrops;
}

function setMountedBackdrops(next: readonly string[]) {
  mountedBackdrops = next;
  listeners.forEach(listener => listener());
}

/**
 * Only the topmost backdrop dims, so everything below it is dimmed exactly once.
 * A backdrop leaves the stack when its exit animation starts, so the one below
 * fades back in while it fades out.
 */
function useDimsPage(isPresent: boolean) {
  const id = useId();
  const backdrops = useSyncExternalStore(
    subscribe,
    getMountedBackdrops,
    getMountedBackdrops
  );

  useLayoutEffect(() => {
    if (!isPresent) {
      return;
    }
    setMountedBackdrops([...mountedBackdrops, id]);
    return () => setMountedBackdrops(mountedBackdrops.filter(other => other !== id));
  }, [id, isPresent]);

  return backdrops.includes(id) ? backdrops.at(-1) === id : backdrops.length === 0;
}

/**
 * Fades in on mount. Render it inside a `<Presence>` from
 * `@sentry/scraps/presence` to also fade it out.
 */
export function Backdrop({onClick, zIndex, ...props}: BackdropProps) {
  const theme = useResolvedTheme();
  const ref = useRef<HTMLDivElement>(null);
  const isPresent = useExitAnimation(ref);
  const dimsPage = useDimsPage(isPresent);
  const dim = theme.tokens.background.backdrop;
  // The same color with zero alpha, so fading between them doesn't shift the hue.
  const clear = `${dim.slice(0, 7)}00`;

  return (
    <BackdropLayer
      ref={ref}
      onClick={onClick}
      data-overlay
      data-exiting={isPresent ? undefined : ''}
      {...props}
      style={{backgroundColor: dimsPage ? dim : clear, zIndex: theme.zIndex[zIndex]}}
    />
  );
}

const backdropEnter = keyframes`
  from {
    opacity: 0;
  }
`;

const backdropExit = keyframes`
  to {
    opacity: 0;
  }
`;

const BackdropLayer = styled('div')`
  position: fixed;
  inset: 0;
  animation: ${backdropEnter} ${p => p.theme.motion.smooth.slow};
  transition: background-color ${p => p.theme.motion.smooth.slow};

  &[data-exiting] {
    animation: ${backdropExit} ${p => p.theme.motion.smooth.slow} forwards;
  }

  @media (prefers-reduced-motion: reduce) {
    &,
    &[data-exiting] {
      animation: none;
      transition: none;
    }
  }
`;
