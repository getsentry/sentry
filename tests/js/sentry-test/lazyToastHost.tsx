import {useSyncExternalStore} from 'react';

import {getToastSignalSnapshot, subscribeToToastSignal} from '@sentry/scraps/toastSignal';

export function LazyToastHost() {
  const hasToasted = useSyncExternalStore(subscribeToToastSignal, getToastSignalSnapshot);

  if (!hasToasted) {
    return null;
  }

  const {
    ToastProvider,
  }: typeof import('@sentry/scraps/toast') = require('@sentry/scraps/toast');
  return <ToastProvider />;
}
