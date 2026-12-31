import {useEffect, useEffectEvent} from 'react';

/**
 * Calls `track` once, after the component first renders, however often it
 * re-renders. Use it for "viewed" events on UI that is not a route.
 */
export function useTrackViewOnce(track: () => void) {
  const onView = useEffectEvent(track);

  useEffect(() => {
    onView();
  }, []);
}
