import {getDuration} from '@sentry/scraps/duration';

import {getContextKeys} from 'sentry/components/events/contexts/dataUtils';
import {t} from 'sentry/locale';
import type {KeyValueListData} from 'sentry/types/group';

enum NonFatalAnrContextKeys {
  DURATION_MS = 'duration_ms',
  SAMPLE_COUNT = 'sample_count',
}

export interface NonFatalAnrContext {
  [key: string]: any;
  [NonFatalAnrContextKeys.DURATION_MS]?: number;
  [NonFatalAnrContextKeys.SAMPLE_COUNT]?: number;
}

export function getNonFatalAnrContextData({
  data,
  meta,
}: {
  data: NonFatalAnrContext;
  meta?: Record<keyof NonFatalAnrContext, any>;
}): KeyValueListData {
  return getContextKeys({data}).map(ctxKey => {
    switch (ctxKey) {
      case NonFatalAnrContextKeys.DURATION_MS: {
        const durationMs = data[NonFatalAnrContextKeys.DURATION_MS];
        return {
          key: ctxKey,
          subject: t('Duration'),
          value:
            typeof durationMs === 'number'
              ? getDuration(durationMs / 1000, {precision: 2, style: 'short'})
              : durationMs,
          meta: meta?.[ctxKey]?.[''],
        };
      }
      case NonFatalAnrContextKeys.SAMPLE_COUNT:
        return {
          key: ctxKey,
          subject: t('Sample Count'),
          value: data[NonFatalAnrContextKeys.SAMPLE_COUNT],
          meta: meta?.[ctxKey]?.[''],
        };
      default:
        return {
          key: ctxKey,
          subject: ctxKey,
          value: data[ctxKey],
          meta: meta?.[ctxKey]?.[''],
        };
    }
  });
}
