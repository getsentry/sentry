import {
  useHotkeys as useTanStackHotkeys,
  type UseHotkeyCommonOptions,
  type UseHotkeyDefinition,
} from '@tanstack/react-hotkeys';

/**
 * Register native TanStack hotkeys with Sentry's propagation defaults. Text
 * fields follow the library: chords with Ctrl or Cmd fire in them, other keys
 * are left to the field.
 */
export function useHotkeys(
  hotkeys: readonly UseHotkeyDefinition[],
  options?: UseHotkeyCommonOptions
): void {
  useTanStackHotkeys(hotkeys, {
    stopPropagation: false,
    conflictBehavior: 'allow',
    ...options,
  });
}
