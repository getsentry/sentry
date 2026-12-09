type Sonner = typeof import('./sonnerToaster');
type SonnerToast = Sonner['toast'];

let sonner: Sonner | undefined;
let pending: Promise<void> | undefined;
// Sonner drops toasts created before its <Toaster> has subscribed, so calls made
// while it is still loading wait here until the provider has rendered it.
let queue: Array<(toast: SonnerToast) => void> | undefined = [];
const listeners = new Set<() => void>();

const MAX_IMPORT_RETRIES = 2;

// A toast is often the only sign that something failed, so a failed fetch is
// tried again instead of leaving the queued toasts waiting for the next call.
function importSonner(retries = MAX_IMPORT_RETRIES): Promise<Sonner> {
  return import('./sonnerToaster').catch((error: unknown) => {
    if (retries === 0) {
      throw error;
    }
    return new Promise(resolve => setTimeout(resolve, 1000)).then(() =>
      importSonner(retries - 1)
    );
  });
}

function loadSonner() {
  pending ??= importSonner().then(
    module => {
      sonner = module;
      for (const listener of listeners) {
        listener();
      }
    },
    () => {
      pending = undefined;
    }
  );
}

/**
 * Runs `run` with sonner's `toast`, fetching sonner on first use. Calls keep
 * their order.
 */
export function withSonnerToast(run: (toast: SonnerToast) => void) {
  if (sonner && !queue) {
    run(sonner.toast);
    return;
  }
  queue?.push(run);
  loadSonner();
}

/**
 * Whether any toast call has been made, so there may be something to dismiss.
 * Calls stay queued when the fetch fails, so a non-empty queue counts: a dismiss
 * has to follow them or they would show up with the next toast.
 */
export function hasRequestedSonner() {
  return sonner !== undefined || pending !== undefined || !!queue?.length;
}

export function subscribeToSonner(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getSonner() {
  return sonner;
}

/** Called by the provider once the <Toaster> is mounted and subscribed. */
export function flushSonnerQueue() {
  if (!sonner || !queue) {
    return;
  }
  const queued = queue;
  queue = undefined;
  for (const run of queued) {
    run(sonner.toast);
  }
}
