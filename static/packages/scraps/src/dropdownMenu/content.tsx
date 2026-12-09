import {useEffect, useSyncExternalStore} from 'react';

type DropdownMenuContent = (typeof import('./list'))['DropdownMenuContent'];

let content: DropdownMenuContent | undefined;
let pending: Promise<void> | undefined;
const listeners = new Set<() => void>();

/**
 * The menu list (items, sections, submenus and their keyboard handling) is only
 * needed once a menu opens, so it is fetched on the first hover, focus or open
 * of any trigger instead of with the trigger.
 */
export function loadDropdownMenuContent(): Promise<void> {
  pending ??= import('./list').then(
    module => {
      content = module.DropdownMenuContent;
      for (const listener of listeners) {
        listener();
      }
    },
    () => {
      // Let the next hover or open retry a failed fetch.
      pending = undefined;
    }
  );
  return pending;
}

export function preloadDropdownMenuContent() {
  void loadDropdownMenuContent();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getContent() {
  return content;
}

/**
 * Returns the menu list component once it has loaded. Pass `isOpen` so an open
 * menu fetches it.
 */
export function useDropdownMenuContent(isOpen: boolean) {
  useEffect(() => {
    if (isOpen) {
      preloadDropdownMenuContent();
    }
  }, [isOpen]);
  return useSyncExternalStore(subscribe, getContent, getContent);
}
