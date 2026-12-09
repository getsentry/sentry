import {loadDropdownMenuContent} from './dropdownMenu/content';
import {loadHotkeyBindings} from './hotkey/hotkeyRuntime';

/**
 * Loads the code that scraps components otherwise fetch on the user's first
 * interaction: the dropdown menu list and the hotkey manager. Test setups await
 * this so that menus open and hotkeys fire synchronously.
 */
export function loadInteractionRuntimes(): Promise<unknown> {
  return Promise.all([loadDropdownMenuContent(), loadHotkeyBindings()]);
}
