import {useEffect, useRef, useSyncExternalStore} from 'react';
import type {UseHotkeyCommonOptions, UseHotkeyDefinition} from '@tanstack/react-hotkeys';

import {
  getHotkeyBindings,
  onMissedKeyDown,
  subscribeToHotkeyBindings,
} from './hotkeyRuntime';

type Bindings = ReturnType<
  NonNullable<ReturnType<typeof getHotkeyBindings>>['createHotkeyBindings']
>;

/** Register native TanStack hotkeys with Sentry's input and propagation defaults. */
export function useHotkeys(
  hotkeys: readonly UseHotkeyDefinition[],
  options?: UseHotkeyCommonOptions
): void {
  // TanStack's manager loads on the user's first input. See `hotkeyRuntime`.
  const runtime = useSyncExternalStore(
    subscribeToHotkeyBindings,
    getHotkeyBindings,
    getHotkeyBindings
  );
  const bindingsRef = useRef<Bindings | null>(null);
  const latestRef = useRef({hotkeys, options});

  // Runs on every render, like TanStack's own hook, so callbacks and options
  // never go stale.
  useEffect(() => {
    latestRef.current = {hotkeys, options};
    if (!runtime) {
      return;
    }
    bindingsRef.current ??= runtime.createHotkeyBindings();
    bindingsRef.current.update(hotkeys, withDefaults(options));
  });

  useEffect(() => {
    const unsubscribe = onMissedKeyDown((event, loaded) => {
      const latest = latestRef.current;
      loaded.replayKeyDown(event, latest.hotkeys, withDefaults(latest.options));
    });
    return () => {
      unsubscribe();
      bindingsRef.current?.destroy();
      bindingsRef.current = null;
    };
  }, []);
}

function withDefaults(options?: UseHotkeyCommonOptions): UseHotkeyCommonOptions {
  return {
    ignoreInputs: true,
    stopPropagation: false,
    conflictBehavior: 'allow',
    ...options,
  };
}
