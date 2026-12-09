import type {ReactNode} from 'react';
import {Fragment, useSyncExternalStore} from 'react';

import {useRegisterOverlayHost} from '../overlayHosts';

import {flushSonnerQueue, getSonner, subscribeToSonner} from './sonnerRuntime';

export function ToastProvider({children}: {children?: ReactNode}) {
  useRegisterOverlayHost('ToastProvider');
  // Sonner is fetched on the first toast; there is nothing to render before that.
  const sonner = useSyncExternalStore(subscribeToSonner, getSonner, getSonner);

  return (
    <Fragment>
      {children}
      {sonner ? <sonner.SonnerToaster onReady={flushSonnerQueue} /> : null}
    </Fragment>
  );
}
