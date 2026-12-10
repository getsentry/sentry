import {parseAsString, useQueryState} from 'nuqs';

import {
  PaginationBehaviorContextProvider,
  type CursorHandler,
} from '@sentry/scraps/pagination';

export function useSentryCursorHandler(): CursorHandler {
  const [, setCursor] = useQueryState(
    'cursor',
    parseAsString.withOptions({history: 'push'})
  );
  return cursor => {
    void setCursor(cursor ?? null);
  };
}

export function SentryPaginationProvider({children}: {children: React.ReactNode}) {
  return (
    <PaginationBehaviorContextProvider value={useSentryCursorHandler()}>
      {children}
    </PaginationBehaviorContextProvider>
  );
}
