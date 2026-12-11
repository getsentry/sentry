import {useMemo} from 'react';
import {useLocation} from 'react-router';
import {
  createLoader,
  createSerializer,
  parseAsNativeArrayOf,
  parseAsStringLiteral,
  useQueryStates,
  type SetValues,
} from 'nuqs';

import {useOrganization} from 'sentry/utils/useOrganization';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';
import {useUser} from 'sentry/utils/useUser';

import {INBOX_EVENT_TYPES, INBOX_RECIPIENTS, INBOX_SUBJECT_TYPES} from './types';
import {hasInboxFilters} from './utils';

const inboxFilterParsers = {
  subjectType: parseAsNativeArrayOf(parseAsStringLiteral(INBOX_SUBJECT_TYPES)),
  eventType: parseAsNativeArrayOf(parseAsStringLiteral(INBOX_EVENT_TYPES)),
  recipient: parseAsNativeArrayOf(parseAsStringLiteral(INBOX_RECIPIENTS)),
};

const loadFilters = createLoader(inboxFilterParsers);
const serializeFilters = createSerializer(inboxFilterParsers);

export type SetInboxFilters = SetValues<typeof inboxFilterParsers>;

export function useInboxFilters() {
  const organization = useOrganization();
  const user = useUser();
  const [savedSearch, setSavedSearch] = useSyncedLocalStorageState(
    `universal-inbox-filters:${organization.id}:${user.id}`,
    ''
  );
  const location = useLocation();
  const [filters, setQueryFilters] = useQueryStates(inboxFilterParsers);

  const restoreLocation = useMemo(() => {
    // nuqs can already have a filter edit queued before the URL updates.
    if (!savedSearch || hasInboxFilters(filters)) {
      return null;
    }
    const search = new URLSearchParams(location.search);
    if (Object.keys(inboxFilterParsers).some(key => search.has(key))) {
      return null;
    }
    const savedFilters = loadFilters(savedSearch);
    return hasInboxFilters(savedFilters)
      ? {...location, search: serializeFilters(search, savedFilters)}
      : null;
  }, [location, filters, savedSearch]);

  // Only an edit to the filters should change the preference. Opening a shared
  // link can temporarily show a different set of filters.
  const setFilters: SetInboxFilters = (update, options) =>
    setQueryFilters(previous => {
      const changes = typeof update === 'function' ? update(previous) : update;
      setSavedSearch(changes ? serializeFilters({...previous, ...changes}) : '');
      return changes;
    }, options);

  return {filters, setFilters, restoreLocation};
}
