import {parseAsString, useQueryState} from 'nuqs';

import type {CursorHandler} from '@sentry/scraps/pagination';

export function useSentryCursorHandler(): CursorHandler {
  const [, setCursor] = useQueryState(
    'cursor',
    parseAsString.withOptions({history: 'push'})
  );
  return cursor => {
    void setCursor(cursor ?? null);
  };
}
