import {useEffect, useState} from 'react';
import type {UseQueryResult} from '@tanstack/react-query';

import {useOrganization} from 'sentry/utils/useOrganization';
import type {HydratedReplayRecord} from 'sentry/views/explore/replays/types';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {useTraceState} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import type {WebVitalMetricRow} from './useTraceWebVitalMetrics';
import {isEmptyTrace} from './utils';

type UseTraceTreeParams = {
  replay: HydratedReplayRecord | null;
  trace: Pick<UseQueryResult<TraceTree.EAPTrace | undefined>, 'status' | 'data'>;
  webVitalMetrics?: {data: WebVitalMetricRow[] | undefined; isPending: boolean};
};

export function useTraceTree({
  trace,
  replay,
  webVitalMetrics,
}: UseTraceTreeParams): TraceTree {
  const organization = useOrganization();
  const traceState = useTraceState();

  // oxlint-disable-next-line react/capitalized-calls
  const [tree, setTree] = useState(TraceTree.Empty());

  useEffect(() => {
    if (trace.status === 'error') {
      // oxlint-disable-next-line react/set-state-in-effect
      setTree(t => (t.type === 'error' ? t : TraceTree.ErrorState(organization)));

      return;
    }

    if (trace.data && isEmptyTrace(trace.data)) {
      setTree(t => (t.type === 'empty' ? t : TraceTree.Empty()));
      return;
    }

    if (trace.status === 'pending' || webVitalMetrics?.isPending) {
      setTree(t => (t.type === 'loading' ? t : TraceTree.Loading(organization)));
      return;
    }

    if (trace.data) {
      const newTree = TraceTree.FromTrace(trace.data, {
        replay,
        preferences: traceState.preferences,
        organization,
        webVitalMetrics: webVitalMetrics?.data,
      });

      setTree(newTree);
      newTree.build();
      return;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies -- Preference updates modify the existing tree; rebuilding it would discard expansion, zoom, and selection state.
  }, [
    organization,
    replay,
    trace.status,
    trace.data,
    webVitalMetrics?.isPending,
    webVitalMetrics?.data,
  ]);

  return tree;
}
