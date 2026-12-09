import {useEffect, useRef, useState} from 'react';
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

async function createFuzzySearch<T = string>(
  objects: T[],
  options: IFuseOptions<T>
): Promise<Fuse<T>> {
  if (!options.keys) {
    throw new Error('You need to define `options.keys`');
  }

  const fuseImported = await import('fuse.js/basic');
  const fuse = {Fuse: fuseImported.default};

  return new fuse.Fuse(objects, {...DEFAULT_FUSE_OPTIONS, ...options});
}

// re-export fuse type to make it easier to use
export type {Fuse};

/**
 * Pass `enabled: false` to hold off loading fuse.js and building the index
 * until there is something to search for.
 */
export function useFuzzySearch<T = string>(
  objects: T[],
  options: IFuseOptions<T>,
  enabled = true
): Fuse<T> | null {
  const [fuse, setFuse] = useState<Fuse<T> | null>(null);

  // What the index was last built from, so that toggling `enabled` does not
  // rebuild an index that is still current
  const builtFrom = useRef<{objects: T[]; options: IFuseOptions<T>} | null>(null);

  useEffect(() => {
    if (!enabled) {
      return;
    }
    if (builtFrom.current?.objects === objects && builtFrom.current.options === options) {
      return;
    }
    builtFrom.current = {objects, options};
    createFuzzySearch(objects, options).then(setFuse);
  }, [objects, options, enabled]);

  return fuse;
}
