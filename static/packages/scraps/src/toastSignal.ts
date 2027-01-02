const listeners = new Set<() => void>();
let hasToasted = false;

export function notifyToast() {
  if (hasToasted) {
    return;
  }
  hasToasted = true;
  setTimeout(() => listeners.forEach(listener => listener()), 0);
}

/** @internal */
export function subscribeToToastSignal(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** @internal */
export function getToastSignalSnapshot() {
  return hasToasted;
}
