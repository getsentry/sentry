import {useCallback, useEffect, useMemo, useState} from 'react';
import * as Sentry from '@sentry/react';
import type {Location} from 'history';

import {DEFAULT_REPLAY_LIST_SORT} from 'sentry/components/replays/table/useReplayTableSort';
import type {Organization} from 'sentry/types/organization';
import type {ReplayListLocationQuery} from 'sentry/types/replay';
import {REPLAY_LIST_FIELDS} from 'sentry/types/replay';
import {EventView} from 'sentry/utils/discover/eventView';
import {doDiscoverQuery} from 'sentry/utils/discover/genericDiscoverQuery';
import {decodeScalar} from 'sentry/utils/queryString';
import {useApi} from 'sentry/utils/useApi';

type Options = {
  location: Location;
  organization: Organization;
  replayIdsEventView: EventView;
};

type SegmentSpanRow = {
  'count()': number;
  replayId: string;
  'span.duration': number;
  'spans.browser': null | number;
  'spans.db': null | number;
  'spans.http': null | number;
  'spans.resource': null | number;
  'spans.ui': null | number;
  timestamp: string;
  trace: string;
};

// The replay table's slowest transaction column renders `transaction.duration`.
export type EventSpanData = Omit<SegmentSpanRow, 'span.duration'> & {
  'transaction.duration': number;
};

type Return = {
  data: null | {events: EventSpanData[]; replayRecordsEventView: EventView};
  fetchError: any;
  isFetching: boolean;
  pageLinks: null | string;
};

export function useReplaysFromTransaction({
  location,
  organization,
  replayIdsEventView,
}: Options): Return {
  const api = useApi();

  const [response, setResponse] = useState<{
    events: EventSpanData[];
    pageLinks: null | string;
    replayIds: undefined | string[];
  }>({events: [], pageLinks: null, replayIds: undefined});

  const [fetchError, setFetchError] = useState<any>();

  const {cursor} = location.query;
  const fetchReplayIds = useCallback(async () => {
    try {
      const [{data}, _textStatus, resp] = await doDiscoverQuery<{data: SegmentSpanRow[]}>(
        api,
        `/organizations/${organization.slug}/events/`,
        replayIdsEventView.getEventsAPIPayload({
          query: {cursor},
        } as Location<ReplayListLocationQuery>)
      );

      setResponse({
        pageLinks: resp?.getResponseHeader('Link') ?? '',
        replayIds: data.map(record => String(record.replayId)),
        events: (data || []).map(({'span.duration': duration, ...rest}) => ({
          ...rest,
          'transaction.duration': duration,
        })),
      });
    } catch (err) {
      Sentry.captureException(err);
      setFetchError(err);
    }
  }, [api, cursor, organization.slug, replayIdsEventView]);

  const replayRecordsEventView = useMemo(() => {
    if (!response.replayIds) {
      return null;
    }

    return EventView.fromSavedQuery({
      id: '',
      name: '',
      version: 2,
      fields: REPLAY_LIST_FIELDS,
      projects: [],
      query: response.replayIds.length ? `id:[${String(response.replayIds)}]` : undefined,
      orderby: decodeScalar(location.query.sort, DEFAULT_REPLAY_LIST_SORT),
    });
  }, [location.query.sort, response.replayIds]);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    fetchReplayIds();
  }, [fetchReplayIds]);

  return {
    data: replayRecordsEventView
      ? {events: response.events, replayRecordsEventView}
      : null,
    fetchError,
    isFetching: !fetchError && !response.replayIds,
    pageLinks: response.pageLinks,
  };
}
