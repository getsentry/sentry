type HotkeyBindings = typeof import('./hotkeyBindings');
type Replay = (event: KeyboardEvent, bindings: HotkeyBindings) => void;

let bindings: HotkeyBindings | undefined;
let pending: Promise<void> | undefined;
// Key presses that arrive while the manager is loading, replayed once it has.
let missed: KeyboardEvent[] = [];
const listeners = new Set<() => void>();
const replays = new Set<Replay>();

const FIRST_INPUT_EVENTS = ['keydown', 'pointerdown', 'pointermove'] as const;

function recordMissedKeyDown(event: KeyboardEvent) {
  missed.push(event);
}

/**
 * The hotkey manager is only needed once the user starts interacting, so it is
 * fetched on the first key press or pointer movement instead of at boot.
 */
export function loadHotkeyBindings(): Promise<void> {
  pending ??= import('./hotkeyBindings').then(
    module => {
      window.removeEventListener('keydown', recordMissedKeyDown, true);
      for (const event of missed) {
        for (const replay of replays) {
          replay(event, module);
        }
      }
      missed = [];
      bindings = module;
      for (const listener of listeners) {
        listener();
      }
    },
    () => {
      // Arm again so the next input retries a failed fetch.
      pending = undefined;
      armFirstInputListeners();
    }
  );
  return pending;
}

function handleFirstInput(event: Event) {
  for (const type of FIRST_INPUT_EVENTS) {
    window.removeEventListener(type, handleFirstInput, true);
  }
  if (event instanceof KeyboardEvent) {
    missed.push(event);
  }
  window.addEventListener('keydown', recordMissedKeyDown, true);
  void loadHotkeyBindings();
}

function armFirstInputListeners() {
  for (const type of FIRST_INPUT_EVENTS) {
    window.addEventListener(type, handleFirstInput, true);
  }
}

export function subscribeToHotkeyBindings(listener: () => void) {
  if (!bindings && !pending && listeners.size === 0) {
    armFirstInputListeners();
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getHotkeyBindings() {
  return bindings;
}

/**
 * Registers a hook's handler for key presses missed while loading. Returns the
 * unsubscribe function.
 */
export function onMissedKeyDown(replay: Replay) {
  replays.add(replay);
  return () => {
    replays.delete(replay);
  };
}
