import {useEffect, useMemo, useState} from 'react';
import type Fuse from 'fuse.js/basic';
import type {IFuseOptions} from 'fuse.js/basic';

// See http://fusejs.io/ for more information
const DEFAULT_FUSE_OPTIONS: IFuseOptions<any> = {
  includeScore: true,
  includeMatches: true,
  threshold: 0.4,
  location: 0,
  distance: 75,
  minMatchCharLength: 2,
};

function loadFuse() {
  return import('fuse.js/basic');
}

// re-export fuse type to make it easier to use
export type {default as Fuse} from 'fuse.js/basic';

/** Pass null to skip loading Fuse and building the index while search is inactive. */
export function useFuzzySearch<T = string>(
  objects: T[] | null,
  options: IFuseOptions<T>
): Fuse<T> | null {
  const [FuseClass, setFuseClass] = useState<typeof Fuse | null>(null);
  const enabled = objects !== null;

  useEffect(() => {
    if (!enabled || FuseClass) {
      return;
    }

    let cancelled = false;
    loadFuse().then(module => {
      if (!cancelled) {
        setFuseClass(() => module.default);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [enabled, FuseClass]);

  // Derive the index from the current items so a previous index is never searched.
  return useMemo(() => {
    if (!objects || !FuseClass) {
      return null;
    }
    if (!options.keys) {
      throw new Error('You need to define `options.keys`');
    }

    return new FuseClass(objects, {...DEFAULT_FUSE_OPTIONS, ...options});
  }, [FuseClass, objects, options]);
}
