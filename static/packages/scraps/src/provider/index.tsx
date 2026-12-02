import type {ReactNode} from 'react';

import {GlobalDrawer} from '@sentry/scraps/drawer';
import {GlobalModal} from '@sentry/scraps/modal';
import {ToastProvider} from '@sentry/scraps/toast';

export interface ScrapsProviderProps {
  children: ReactNode;
}

/**
 * Mounts the hosts that `openModal()`, `openConfirmModal()`, `toast()`, and
 * `useDrawer()` render into. Wrap the app once, inside Emotion's `ThemeProvider`.
 */
export function ScrapsProvider({children}: ScrapsProviderProps) {
  return (
    <ToastProvider>
      <GlobalDrawer>
        {children}
        <GlobalModal />
      </GlobalDrawer>
    </ToastProvider>
  );
}
