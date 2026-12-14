import {useMemo, useState} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';

import type {TagCollection} from 'sentry/types/group';
import type {TraceItemDataset} from 'sentry/types/traceItem';

import {
  useTraceItemDatasetAttributes,
  type TraceItemAttributeConfig,
} from './useTraceItemAttributes';

type AttributeType = 'string' | 'number' | 'boolean' | 'array';

const DEFAULT_TYPES: readonly AttributeType[] = ['string', 'number', 'boolean'];
const DEFAULT_DEBOUNCE_MS = 250;
const NO_ATTRIBUTES: TagCollection = {};

interface UseTraceItemAttributeSearchProps extends Partial<
  Omit<TraceItemAttributeConfig, 'traceItemType' | 'search'>
> {
  traceItemType: TraceItemDataset;
  debounceMs?: number;
  /**
   * Also fetch while nothing is typed, for a select whose options are the
   * attributes themselves. By default nothing is fetched until the user
   * searches, for a select that merges search results into options it already
   * has (see `mergeSearchedOptions`).
   */
  fetchWithoutSearch?: boolean;
  hiddenKeys?: string[];
  /**
   * The attribute types to return. Others come back empty. Built-in attributes
   * are returned even before anything is fetched.
   */
  types?: readonly AttributeType[];
}

/**
 * Searches trace item attributes on the server as the user types into a
 * select. The `/attributes` endpoint only returns a capped first page, so a
 * select of attributes needs this to find the rest.
 *
 * Wire `setSearch` to the select's search input, and clear it when the select
 * closes.
 */
export function useTraceItemAttributeSearch({
  traceItemType,
  enabled = true,
  debounceMs = DEFAULT_DEBOUNCE_MS,
  fetchWithoutSearch = false,
  hiddenKeys,
  types = DEFAULT_TYPES,
  ...attributeOptions
}: UseTraceItemAttributeSearchProps) {
  const [search, setSearch] = useState('');
  const [debouncedSearch] = useDebouncedValue(search, {wait: debounceMs});
  // Require both the immediate and debounced values: the debounced value gates
  // fetching while typing, and the immediate value drops the results the
  // moment the search is cleared (e.g. on close) instead of lingering for the
  // debounce window.
  const hasSearch = search.length > 0 && debouncedSearch.length > 0;
  const isFetching = enabled && (fetchWithoutSearch || hasSearch);

  // All types come from one request. Enable them together, even ones that
  // aren't returned: an observer disabled on a query that others fetch changes
  // how that shared query behaves.
  const queryOptions = {
    ...attributeOptions,
    search: debouncedSearch,
    enabled: isFetching && types.length > 0,
  };
  const string = useTraceItemDatasetAttributes(
    traceItemType,
    queryOptions,
    'string',
    hiddenKeys
  );
  const number = useTraceItemDatasetAttributes(
    traceItemType,
    queryOptions,
    'number',
    hiddenKeys
  );
  const boolean = useTraceItemDatasetAttributes(
    traceItemType,
    queryOptions,
    'boolean',
    hiddenKeys
  );
  const array = useTraceItemDatasetAttributes(
    traceItemType,
    queryOptions,
    'array',
    hiddenKeys
  );

  // One request, so any type's loading state is the request's
  const isLoading = queryOptions.enabled && string.isLoading;

  const attributes = useMemo(
    () => ({
      string: types.includes('string') ? string.attributes : NO_ATTRIBUTES,
      number: types.includes('number') ? number.attributes : NO_ATTRIBUTES,
      boolean: types.includes('boolean') ? boolean.attributes : NO_ATTRIBUTES,
      array: types.includes('array') ? array.attributes : NO_ATTRIBUTES,
    }),
    [types, string.attributes, number.attributes, boolean.attributes, array.attributes]
  );

  return {
    attributes,
    isLoading,
    search,
    setSearch,
    /**
     * Whether the attributes are the results for the current search: something
     * is typed, the debounce has caught up, and the fetch is done.
     */
    isSearchSettled: hasSearch && !isLoading && search === debouncedSearch,
    /**
     * Whether `attributes` are search results, to merge into existing options.
     */
    hasSearchResults: enabled && hasSearch,
  };
}

/**
 * Adds searched options that `baseOptions` doesn't already have. Keeping the
 * base options lets the select filter them synchronously while typing, and
 * returning them unchanged when nothing is new keeps their identity stable.
 */
export function mergeSearchedOptions<T extends {value: unknown}>(
  baseOptions: T[],
  searchedOptions: T[]
): T[] {
  if (searchedOptions.length === 0) {
    return baseOptions;
  }
  const baseValues = new Set(baseOptions.map(option => option.value));
  const additions = searchedOptions.filter(option => !baseValues.has(option.value));
  return additions.length === 0 ? baseOptions : [...baseOptions, ...additions];
}
