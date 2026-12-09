import {Fragment, lazy, Suspense} from 'react';

import {useXRayModeEnabled} from './xrayModeStore';

const SeerXRayOverlay = lazy(() =>
  import('./seerXRayOverlay').then(module => ({default: module.SeerXRayOverlay}))
);

interface SeerXRayOverlayProviderProps {
  children: NonNullable<React.ReactNode>;
}

/**
 * Slots `SeerXRayOverlay` alongside the app tree — matching the `{children}`
 * shape `AppProviders` composes, even though this doesn't provide a context
 * itself. Must render inside `LLMContextProvider`, since the overlay reads
 * from it via `useLLMContextRegistry`.
 *
 * The overlay is only fetched once XRay mode is switched on.
 */
export function SeerXRayOverlayProvider({children}: SeerXRayOverlayProviderProps) {
  const enabled = useXRayModeEnabled();

  return (
    <Fragment>
      {children}
      {enabled ? (
        <Suspense fallback={null}>
          <SeerXRayOverlay />
        </Suspense>
      ) : null}
    </Fragment>
  );
}
