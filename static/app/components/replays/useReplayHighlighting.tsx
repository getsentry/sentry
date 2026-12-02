import type {RefObject} from 'react';
import {useCallback} from 'react';
import type {Replayer} from '@sentry/rrweb';

import {
  clearAllHighlights,
  highlightNode,
  removeHighlightedNode,
} from 'sentry/utils/replays/highlightNode';

import type {VideoReplayerWithInteractions} from './videoReplayerWithInteractions';

interface Props {
  replayerRef: RefObject<Replayer | VideoReplayerWithInteractions | null>;
}

type HighlightParams = Parameters<typeof highlightNode>[1];
type RemoveParams = Parameters<typeof removeHighlightedNode>[1];

export function useReplayHighlighting({replayerRef}: Props) {
  const highlightCallback = useCallback(
    (params: HighlightParams) => {
      const replayer = replayerRef.current;
      if (!replayer || !('getMirror' in replayer)) {
        return;
      }

      highlightNode(replayer, params);
    },
    [replayerRef]
  );

  const clearAllHighlightsCallback = useCallback(() => {
    const replayer = replayerRef.current;
    if (!replayer || !('getMirror' in replayer)) {
      return;
    }

    clearAllHighlights(replayer);
  }, [replayerRef]);

  const removeHighlightCallback = useCallback(
    (params: RemoveParams) => {
      const replayer = replayerRef.current;
      if (!replayer || !('getMirror' in replayer)) {
        return;
      }

      removeHighlightedNode(replayer, params);
    },
    [replayerRef]
  );

  return {
    addHighlight: highlightCallback,
    removeHighlight: removeHighlightCallback,
    clearAllHighlights: clearAllHighlightsCallback,
  };
}
