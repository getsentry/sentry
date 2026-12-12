import {getContextKeys} from 'sentry/components/events/contexts/dataUtils';
import {t} from 'sentry/locale';
import type {KeyValueListData} from 'sentry/types/group';

enum AndroidNavigationContextKeys {
  BACK_STACK = 'back_stack',
}

export interface AndroidNavigationContext {
  [key: string]: any;
  // A list of `{entry, entry_arguments}` objects. The card renders nested data, but
  // KeyValueListDataItem's value type only allows flat records.
  [AndroidNavigationContextKeys.BACK_STACK]?: any;
}

export function getAndroidNavigationContextData({
  data,
  meta,
}: {
  data: AndroidNavigationContext;
  meta?: Record<keyof AndroidNavigationContext, any>;
}): KeyValueListData {
  return getContextKeys({data}).map(ctxKey => {
    switch (ctxKey) {
      case AndroidNavigationContextKeys.BACK_STACK:
        return {key: ctxKey, subject: t('Back Stack'), value: data.back_stack};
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
