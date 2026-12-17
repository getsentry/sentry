import type {ReactNode} from 'react';
import {HotkeysProvider} from '@tanstack/react-hotkeys';

/**
 * Scope of hotkeys registered inside the global modal. While a modal is open,
 * only its hotkeys and those inside `AlwaysAvailableHotkeys` fire.
 */
export const MODAL_HOTKEY_SCOPE = 'modal';

/**
 * Scope of hotkeys registered inside a bottom sheet. It works like the modal
 * scope, with its own name so a sheet can open inside a modal.
 */
export const BOTTOM_SHEET_HOTKEY_SCOPE = 'bottom-sheet';

/** Scope of hotkeys that keep working while a modal is open. */
export const ALWAYS_AVAILABLE_HOTKEY_SCOPE = 'always-available';

/**
 * Hotkeys registered inside keep working while a modal is open, such as the
 * command palette toggle. Every other page hotkey pauses until it closes.
 *
 * A named scope takes precedence over page hotkeys even with no modal open, so
 * a page hotkey on the same key as one in here does not fire.
 */
export function AlwaysAvailableHotkeys({children}: {children: ReactNode}) {
  return (
    <HotkeysProvider scope={ALWAYS_AVAILABLE_HOTKEY_SCOPE}>{children}</HotkeysProvider>
  );
}
