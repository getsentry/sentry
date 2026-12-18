import {useEffect, useMemo, useState} from 'react';
import type {Location} from 'history';

import type {HydratedReplayRecord} from 'sentry/types/replay';
import {getTimeStampFromTableDateField, getUtcDateString} from 'sentry/utils/dates';
import type {TableData} from 'sentry/utils/discover/discoverQuery';
import {EventView} from 'sentry/utils/discover/eventView';
import {doDiscoverQuery} from 'sentry/utils/discover/genericDiscoverQuery';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import type {ParsedHeader} from 'sentry/utils/parseLinkHeader';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getReplayTraceSearchQuery} from 'sentry/views/performance/traceDetails/traceApi/replayTraceSearch';

export type ReplayTrace = {timestamp: number | undefined; traceSlug: string};

type ReplayTraceDataResults = {
  eventView: EventView | undefined;
  indexComplete: boolean;
  indexError: undefined | Error;
  replayTraces: ReplayTrace[] | undefined;
};

type ReplayTraceIndex = Omit<ReplayTraceDataResults, 'eventView'>;

const INITIAL_INDEX: ReplayTraceIndex = {
  indexComplete: false,
  indexError: undefined,
  replayTraces: undefined,
};

// This hook fetches the traceIds and the min(timestamp) associated with each id, for a replay record.
export function useReplayTraces({
  replayRecord,
}: {
  replayRecord: HydratedReplayRecord | undefined;
}) {
  const api = useApi();
  const organization = useOrganization();

  const [state, setState] = useState<ReplayTraceIndex>(INITIAL_INDEX);

  const orgSlug = organization.slug;

  // The replay timestamps have seconds precision, while the trace timestamps have milliseconds precision.
  // We fetch the traces with a 1 second buffer on either side of the replay timestamps to ensure we capture all
  // associated traces.
  const start = replayRecord
    ? getUtcDateString(replayRecord?.started_at.getTime() - 1000)
    : undefined;
  const end = replayRecord
    ? getUtcDateString(replayRecord?.finished_at.getTime() + 1000)
    : undefined;

  const replayId = replayRecord?.id;
  const projectId = replayRecord?.project_id;

  const listEventView = useMemo(() => {
    if (!replayId || !start || !end) {
      return null;
    }
    const query = getReplayTraceSearchQuery(replayId);

    return EventView.fromSavedQuery({
      id: undefined,
      name: `Traces in replay ${replayId}`,
      fields: ['trace', 'min(precise.start_ts)'],
      orderby: 'min_precise_start_ts',
      query,
      projects: [Number(projectId)],
      version: 2,
      start,
      end,
    });
  }, [replayId, projectId, start, end]);

  const [prevListEventView, setPrevListEventView] = useState(listEventView);
  if (prevListEventView !== listEventView) {
    setPrevListEventView(listEventView);
    setState(INITIAL_INDEX);
  }

  useEffect(() => {
    if (!listEventView || !start || !end) {
      return;
    }

    let ignore = false;

    async function fetchAllPages(eventView: EventView, startTs: string, endTs: string) {
      let cursor = {cursor: '0:0:0', results: true, href: ''} as ParsedHeader;
      while (cursor.results) {
        const payload = {
          ...eventView.getEventsAPIPayload({
            start: startTs,
            end: endTs,
            limit: 10,
          } as unknown as Location),
          dataset: DiscoverDatasets.SPANS,
          referrer: 'api.replays.replay-traces',
          cursor: cursor.cursor,
        };

        try {
          const [{data}, , listResp] = await doDiscoverQuery<TableData>(
            api,
            `/organizations/${orgSlug}/events/`,
            payload
          );
          if (ignore) {
            return;
          }

          const parsedData = data
            .filter(row => row.trace) // Filter out items where trace is not truthy
            .sort((a, b) => {
              const aMinTimestamp = getTimeStampFromTableDateField(
                a['min(precise.start_ts)']
              );
              const bMinTimestamp = getTimeStampFromTableDateField(
                b['min(precise.start_ts)']
              );

              if (!aMinTimestamp || !bMinTimestamp) {
                return 0;
              }

              return aMinTimestamp - bMinTimestamp;
            })
            .map(row => ({
              traceSlug: row.trace!.toString(),
              timestamp: getTimeStampFromTableDateField(row['min(precise.start_ts)']),
            }));

          const pageLinks = listResp?.getResponseHeader('Link') ?? null;
          cursor = parseLinkHeader(pageLinks)?.next!;
          const indexComplete = !cursor.results;
          setState(prev => ({
            ...prev,
            replayTraces: prev.replayTraces
              ? [...prev.replayTraces, ...parsedData]
              : parsedData,
            indexComplete,
          }));
        } catch (indexError) {
          if (ignore) {
            return;
          }
          setState(prev => ({
            ...prev,
            indexError: indexError as Error,
            indexComplete: true,
          }));
          cursor = {cursor: '', results: false, href: ''};
        }
      }
    }

    fetchAllPages(listEventView, start, end);

    return () => {
      ignore = true;
    };
  }, [api, listEventView, orgSlug, start, end]);

  return {...state, eventView: listEventView ?? undefined};
}
