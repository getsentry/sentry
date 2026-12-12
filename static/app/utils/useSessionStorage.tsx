import {useCallback, useEffect, useState, type SetStateAction} from 'react';

import {sessionStorageWrapper} from './sessionStorage';

const isBrowser = typeof window !== 'undefined';

export function readStorageValue<T>(key: string | null, initialValue: T): T {
  if (key === null) {
    return initialValue;
  }

  const value = sessionStorageWrapper.getItem(key);

  // We check for 'undefined' because the value may have
  // previously been serialized as 'undefined'. This should no longer
  // happen, but want to handle it gracefully.
  if (value === null || value === 'undefined') {
    return initialValue;
  }

  // Try parse storage value.
  try {
    return JSON.parse(value);
  } catch {
    // If parsing fails, return initial value.
    return initialValue;
  }
}

export function writeStorageValue(key: string | null, value: unknown): void {
  if (key === null) {
    return;
  }
  try {
    sessionStorageWrapper.setItem(key, JSON.stringify(value));
  } catch {
    // Best effort and just update the in-memory value.
  }
}

export function removeStorageValue(key: string | null): void {
  if (key === null) {
    return;
  }
  try {
    sessionStorageWrapper.removeItem(key);
  } catch {
    // Best effort
  }
}

/**
 * Hook for managing a react state backed by sessionStorage. When `key` is null the storage persistence is disabled.
 */
export function useSessionStorage<T>(
  key: string | null,
  initialValue: T
): [T, (value: SetStateAction<T>) => void, () => void] {
  const [state, setState] = useState<T>(() => readStorageValue(key, initialValue));

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setState(readStorageValue(key, initialValue));
    // We want to re-initialized the storage value only when the key changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [key]);

  const wrappedSetState = useCallback(
    (valueOrUpdater: SetStateAction<T>) => {
      setState(prev => {
        // Cast needed: TS can't narrow SetStateAction<T> via typeof when T
        // could itself be a function type.
        const next =
          typeof valueOrUpdater === 'function'
            ? (valueOrUpdater as (prev: T) => T)(prev)
            : valueOrUpdater;

        writeStorageValue(key, next);
        return next;
      });
    },
    [key]
  );

  const removeItem = useCallback(() => {
    setState(() => {
      removeStorageValue(key);
      return initialValue;
    });
  }, [key, initialValue]);

  if (!isBrowser) {
    return [initialValue, () => {}, () => {}];
  }

  return [state, wrappedSetState, removeItem];
}
