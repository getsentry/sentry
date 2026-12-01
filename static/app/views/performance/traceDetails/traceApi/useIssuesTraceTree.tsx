import {useEffect, useState} from 'react';
import type {QueryStatus, UseQueryResult} from '@tanstack/react-query';

import {useOrganization} from 'sentry/utils/useOrganization';
import type {HydratedReplayRecord} from 'sentry/views/explore/replays/types';
import {IssuesTraceTree} from 'sentry/views/performance/traceDetails/traceModels/issuesTraceTree';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {useTraceState} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

type UseTraceTreeParams = {
  replay: HydratedReplayRecord | null;
  trace: Pick<UseQueryResult<TraceTree.EAPTrace | undefined>, 'status' | 'data'>;
};

function getTraceViewQueryStatus(traceQueryStatus: QueryStatus): QueryStatus {
  if (traceQueryStatus === 'error') {
    return 'error';
  }

  if (traceQueryStatus === 'pending') {
    return 'pending';
  }

  return 'success';
}

export function useIssuesTraceTree({trace, replay}: UseTraceTreeParams): IssuesTraceTree {
  const traceState = useTraceState();
  const organization = useOrganization();

  // oxlint-disable-next-line react/capitalized-calls
  const [tree, setTree] = useState(IssuesTraceTree.Empty());

  useEffect(() => {
    const status = getTraceViewQueryStatus(trace.status);

    if (status === 'error') {
      // oxlint-disable-next-line react/set-state-in-effect
      setTree(t => (t.type === 'error' ? t : IssuesTraceTree.ErrorState(organization)));
      return;
    }

    if (trace.data?.length === 0) {
      setTree(t => (t.type === 'empty' ? t : IssuesTraceTree.Empty()));
      return;
    }

    if (status === 'pending') {
      setTree(t => (t.type === 'loading' ? t : IssuesTraceTree.Loading(organization)));
      return;
    }

    if (trace.data) {
      const newTree = IssuesTraceTree.FromTrace(trace.data, {
        replay,
        preferences: traceState.preferences,
        organization,
      });

      setTree(newTree);
      newTree.build();
      return;
    }

    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [organization, replay, trace.status, trace.data]);

  return tree;
}
