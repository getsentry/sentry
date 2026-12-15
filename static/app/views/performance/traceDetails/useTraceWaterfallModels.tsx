import {useMemo} from 'react';
import {useTheme} from '@emotion/react';

import {useNavigate} from 'sentry/utils/useNavigate';

import {TraceScheduler} from './traceRenderers/traceScheduler';
import {TraceView} from './traceRenderers/traceView';
import {VirtualizedViewManager} from './traceRenderers/virtualizedViewManager';
import {useTraceState} from './traceState/traceStateProvider';

export function useTraceWaterfallModels() {
  const theme = useTheme();
  const navigate = useNavigate();
  const traceState = useTraceState();
  const traceView = useMemo(() => new TraceView(), []);
  const traceScheduler = useMemo(() => new TraceScheduler(), []);

  const viewManager = useMemo(() => {
    return new VirtualizedViewManager(
      {
        list: {width: traceState.preferences.list.width},
        span_list: {width: 1 - traceState.preferences.list.width},
      },
      traceScheduler,
      traceView,
      theme
    );
    // We only care about initial state when we initialize the view manager
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/memo-dependencies
  }, []);

  // oxlint-disable-next-line react/immutability
  viewManager.navigate = navigate;

  return {traceView, traceScheduler, viewManager};
}
