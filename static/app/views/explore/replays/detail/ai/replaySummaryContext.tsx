import {createContext, useContext} from 'react';

import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {useEmitTimestampChanges} from 'sentry/utils/replays/playback/hooks/useEmitTimestampChanges';
import type {ReplayReader} from 'sentry/utils/replays/replayReader';

import {useReplaySummary, type UseReplaySummaryResult} from './useReplaySummary';

const ReplaySummaryContext = createContext<UseReplaySummaryResult>({
  summaryData: undefined,
  isError: false,
  isPending: false,
  isTimedOut: false,
  startSummaryRequest: () => {},
});

export function useReplaySummaryContext() {
  return useContext(ReplaySummaryContext);
}

export function ReplaySummaryContextProvider({
  children,
  replay,
  projectSlug,
}: {
  children: React.ReactNode;
  projectSlug: string | null;
  replay: ReplayReader;
}) {
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();
  const hasAiSummary = areAiFeaturesAllowed;

  const summaryResult = useReplaySummary(replay, {
    staleTime: 0,
    enabled: Boolean(replay.getReplay().id && projectSlug && hasAiSummary),
  });
  useEmitTimestampChanges();

  return (
    <ReplaySummaryContext.Provider value={summaryResult}>
      {children}
    </ReplaySummaryContext.Provider>
  );
}
