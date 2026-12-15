import {useCallback, useRef, useState} from 'react';

/**
 * Keeps a token section from shrinking when its button swaps for an editor.
 * Call `capture` right before entering edit mode, then pass `minWidth` to the
 * editor's wrapper so the token holds its width until the edit grows it.
 */
export function useEditingMinWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [minWidth, setMinWidth] = useState<number | undefined>(undefined);

  const capture = useCallback(() => {
    setMinWidth(ref.current?.getBoundingClientRect().width);
  }, []);

  return {ref, minWidth, capture};
}
