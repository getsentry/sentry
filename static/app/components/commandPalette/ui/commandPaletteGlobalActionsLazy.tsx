import {lazy, Suspense, useState} from 'react';

import {ErrorBoundary} from 'sentry/components/errorBoundary';

import {useCommandPaletteState} from './commandPaletteStateContext';

/**
 * Starts fetching the global actions. Callers that are about to open the
 * palette use it so the actions load alongside the palette itself.
 */
export function preloadGlobalCommandPaletteActions() {
  return import('./commandPaletteGlobalActions');
}

const GlobalCommandPaletteActions = lazy(() =>
  preloadGlobalCommandPaletteActions().then(m => ({
    default: m.GlobalCommandPaletteActions,
  }))
);

/**
 * The global actions only register entries into the palette, so their code is
 * fetched the first time the palette opens and stays mounted afterwards.
 */
export function DeferredGlobalCommandPaletteActions() {
  const {open} = useCommandPaletteState();
  const [hasOpened, setHasOpened] = useState(open);

  if (open && !hasOpened) {
    setHasOpened(true);
  }

  if (!hasOpened) {
    return null;
  }

  return (
    // If the chunk fails to load, the palette opens without the global actions
    // instead of the error reaching the page's boundary.
    <ErrorBoundary customComponent={null}>
      <Suspense fallback={null}>
        <GlobalCommandPaletteActions />
      </Suspense>
    </ErrorBoundary>
  );
}
