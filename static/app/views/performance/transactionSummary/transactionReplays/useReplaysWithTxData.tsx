import type {ReplayListRecord} from 'sentry/views/explore/replays/types';

import type {EventSpanData} from './useReplaysFromTransaction';

type Opts = {events: EventSpanData[]; replays: undefined | ReplayListRecord[]};

export type ReplayListRecordWithTx = ReplayListRecord & {txEvent: Record<string, any>};

type Return = undefined | ReplayListRecordWithTx[];

export function useReplaysWithTxData({events, replays}: Opts): Return {
  const replaysWithTx = replays?.map<ReplayListRecordWithTx>(replay => {
    const slowestEvent = events.reduce<Partial<EventSpanData>>((slowest, event) => {
      if (event.replayId !== replay.id) {
        return slowest;
      }
      if (!slowest['transaction.duration']) {
        return event;
      }
      return event['transaction.duration'] > slowest['transaction.duration']
        ? event
        : slowest;
    }, {});

    return {...replay, txEvent: slowestEvent ?? {}};
  });

  return replaysWithTx;
}
