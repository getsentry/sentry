import type {ReactNode} from 'react';
import {useCallback, useMemo} from 'react';
import type {NavigateOptions} from 'react-router';
import isEqual from 'lodash/isEqual';
import {useQueryStates, type Nullable, type ParserMap, type Values} from 'nuqs';

import {QueryParamsContextProvider} from './queryParams/context';
import type {
  ReadableQueryParams,
  ReadableQueryParamsOptions,
} from './queryParams/readableQueryParams';
import type {WritableQueryParams} from './queryParams/writableQueryParams';

interface ExploreQueryParamsProviderProps<Parsers extends ParserMap> {
  children: ReactNode;
  getQueryParamsUpdates: (
    writableQueryParams: WritableQueryParams,
    current: Values<Parsers>
  ) => Partial<Nullable<Values<Parsers>>>;
  getReadableQueryParams: (values: Values<Parsers>) => ReadableQueryParams;
  isDefaultFields: (values: Values<Parsers>) => boolean;
  parsers: Parsers;
  frozenParams?: Partial<ReadableQueryParamsOptions>;
  // Runs before navigation, e.g. to persist params to local storage.
  onSetWritableQueryParams?: (writableQueryParams: WritableQueryParams) => void;
}

export function ExploreQueryParamsProvider<Parsers extends ParserMap>({
  children,
  getQueryParamsUpdates,
  getReadableQueryParams,
  isDefaultFields,
  parsers,
  frozenParams,
  onSetWritableQueryParams,
}: ExploreQueryParamsProviderProps<Parsers>) {
  const [values, setUrlParams] = useQueryStates(parsers);

  const readableQueryParams = useMemo(() => {
    const readable = getReadableQueryParams(values);
    return frozenParams ? readable.replace(frozenParams) : readable;
  }, [getReadableQueryParams, values, frozenParams]);

  const setWritableQueryParams = useCallback(
    (writableQueryParams: WritableQueryParams, options?: NavigateOptions) => {
      onSetWritableQueryParams?.(writableQueryParams);

      setUrlParams(
        current => {
          const updates = getQueryParamsUpdates(writableQueryParams, current);
          const changed = Object.entries(updates).some(([key, value]) => {
            if (value === undefined) {
              return false;
            }
            const parser = parsers[key];
            const next: unknown = value ?? parser?.defaultValue ?? null;
            return !isEqual(current[key], next);
          });
          return changed ? updates : {};
        },
        {history: options?.replace ? 'replace' : 'push'}
      );
    },
    [getQueryParamsUpdates, onSetWritableQueryParams, parsers, setUrlParams]
  );

  return (
    <QueryParamsContextProvider
      isUsingDefaultFields={isDefaultFields(values)}
      queryParams={readableQueryParams}
      setQueryParams={setWritableQueryParams}
      shouldManageFields
    >
      {children}
    </QueryParamsContextProvider>
  );
}
