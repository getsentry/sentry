import {getContextKeys} from 'sentry/components/events/contexts/dataUtils';
import {ReplayContextKey, type ReplayContext} from 'sentry/types/event';
import type {KeyValueListData, KeyValueListDataItem} from 'sentry/types/group';

export function getReplayContextData({
  data,
  meta,
}: {
  data: ReplayContext;
  meta?: Record<string, Record<string, unknown> | undefined>;
}): KeyValueListData {
  const values: Record<string, KeyValueListDataItem['value']> = {...data};

  return getContextKeys({data, hiddenKeys: [ReplayContextKey.REPLAY_ID]}).map(ctxKey => ({
    key: ctxKey,
    subject: ctxKey,
    value: values[ctxKey],
    meta: meta?.[ctxKey]?.[''],
  }));
}
