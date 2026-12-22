import {useEffect, useState} from 'react';
import * as Sentry from '@sentry/react';
import type {UseQueryResult} from '@tanstack/react-query';

import type {HydratedReplayRecord} from 'sentry/types/replay';
import {useOrganization} from 'sentry/utils/useOrganization';
import {hasClockDriftCorrectionFeature} from 'sentry/views/performance/traceDetails/traceModels/clockDriftCorrection';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {useTraceState} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import type {WebVitalMetricRow} from './useTraceWebVitalMetrics';
import {isEmptyTrace} from './utils';

type UseTraceTreeParams = {
  replay: HydratedReplayRecord | null;
  trace: Pick<UseQueryResult<TraceTree.EAPTrace | undefined>, 'status' | 'data'>;
  traceSlug: string | undefined;
  webVitalMetrics?: {data: WebVitalMetricRow[] | undefined; isPending: boolean};
};

export function useTraceTree({
  trace,
  traceSlug,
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

      // Without the correction, a trace never has corrected spans, so it can't tell whether the
      // trace needed it
      if (
        traceState.preferences.clock_drift_correction &&
        hasClockDriftCorrectionFeature(organization)
      ) {
        Sentry.metrics.count('ui.trace.clock-drift-correction', 1, {
          attributes: {
            corrected: newTree.clock_drift_correction_count > 0,
            // The metric's own trace is the one of the Sentry UI, not the one being viewed
            viewed_trace_id: traceSlug,
          },
        });
      }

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
    traceSlug,
    webVitalMetrics?.isPending,
    webVitalMetrics?.data,
  ]);

  return tree;
}
