import type * as React from 'react';
import {useId, useLayoutEffect, useSyncExternalStore} from 'react';
import {useTheme} from '@emotion/react';
import {motion, useIsPresent} from 'framer-motion';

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
function useDimsPage() {
  const id = useId();
  const isPresent = useIsPresent();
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

export function Backdrop({onClick, zIndex, ...props}: BackdropProps) {
  const theme = useTheme();
  const dimsPage = useDimsPage();
  // TODO(design-engineering): These should be exposed as `theme.tokens`
  const dim = theme.type === 'light' ? '#10082845' : '#10082080';
  const clear = theme.type === 'light' ? '#10082800' : '#10082000';
  const backgroundColor = dimsPage ? dim : clear;

  return (
    <motion.div
      id="backdrop"
      onClick={onClick}
      data-overlay
      {...props}
      transition={theme.motion.framer.smooth.slow}
      initial={{
        opacity: 0,
        backgroundColor,
        position: 'fixed',
        inset: '0',
        zIndex: theme.zIndex[zIndex],
      }}
      animate={{opacity: 1, backgroundColor}}
      exit={{opacity: 0}}
    />
  );
}
