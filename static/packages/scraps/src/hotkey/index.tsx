/** @public */
export {Kbd, type KbdProps} from '@sentry/scraps/hotkey/kbd';
export {Hotkey, type HotkeyProps} from './hotkey';
export {
  matchesKeyboardEvent,
  resolveHotkeys,
  type PlatformHotkeys,
} from '@tanstack/react-hotkeys';
export {useHotkeys} from './useHotkeys';
export {AlwaysAvailableHotkeys} from './scopes';
