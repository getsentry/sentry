import type {PlatformHotkeys} from '@sentry/scraps/hotkey';

/**
 * The hotkey that toggles Seer Explorer. `Mod+/` matches the key that types
 * `/`, such as Shift+7 on German or Shift+: on French AZERTY. Some Macs report
 * another character with Cmd held, such as `6` on Hungarian, and miss it.
 */
export const SEER_EXPLORER_HOTKEY = {
  default: 'Mod+/',
  alternates: [
    'Mod+.', // macOS-friendly alternative
    // QWERTZ, Nordic, Spanish and Portuguese Macs: / is Shift+7, and with Cmd
    // held macOS reports `7` instead of `/`.
    {default: null, mac: 'Mod+Shift+7'},
  ],
} as const satisfies PlatformHotkeys;
