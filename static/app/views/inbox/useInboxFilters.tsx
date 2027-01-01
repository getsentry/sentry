import {useMemo} from 'react';
import {useLocation} from 'react-router';
import {
  createLoader,
  createMultiParser,
  createSerializer,
  parseAsBoolean,
  parseAsNativeArrayOf,
  parseAsStringLiteral,
  useQueryStates,
  type inferParserType,
  type SetValues,
} from 'nuqs';

import {useOrganization} from 'sentry/utils/useOrganization';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';
import {useUser} from 'sentry/utils/useUser';

import {
  DEFAULT_INBOX_RECIPIENT,
  INBOX_EVENT_TYPES,
  INBOX_RECIPIENTS,
  INBOX_SUBJECT_TYPES,
} from './types';
import {hasInboxFilters} from './utils';

function parseAsSelection<T extends string>(choices: readonly T[]) {
  const parser = parseAsNativeArrayOf(parseAsStringLiteral(choices));
  return createMultiParser<T[]>({
    parse: values => {
      const selected = parser.parse(values);
      return selected && choices.filter(choice => selected.includes(choice));
    },
    // An explicitly empty parameter selects nothing.
    serialize: values => (values.length ? values : ['']),
    eq: parser.eq,
  }).withDefault([...choices]);
}

const recipientSelection = parseAsSelection(INBOX_RECIPIENTS);

const inboxFilterParsers = {
  archived: parseAsBoolean.withDefault(false),
  subjectType: parseAsSelection(INBOX_SUBJECT_TYPES),
  eventType: parseAsSelection(INBOX_EVENT_TYPES),
  recipient: createMultiParser({
    // Accept both recipient=all and older links listing each recipient.
    parse: values =>
      values.includes('all') ? [...INBOX_RECIPIENTS] : recipientSelection.parse(values),
    serialize: values =>
      values.length === INBOX_RECIPIENTS.length
        ? ['all']
        : recipientSelection.serialize(values),
    eq: recipientSelection.eq,
  }).withDefault([DEFAULT_INBOX_RECIPIENT]),
  status: parseAsStringLiteral(['all', 'unread']).withDefault('all'),
};

const loadFilters = createLoader(inboxFilterParsers);
const serializeInboxFilters = createSerializer(inboxFilterParsers);

export type InboxFilters = inferParserType<typeof inboxFilterParsers>;
export type SetInboxFilters = SetValues<typeof inboxFilterParsers>;

// If a link contains both filters, Archived takes precedence over Unread.
function normalizeFilters(filters: InboxFilters): InboxFilters {
  return filters.archived && filters.status === 'unread'
    ? {...filters, status: 'all'}
    : filters;
}

export function useInboxFilterSearch(filters: InboxFilters) {
  const {search} = useLocation();
  const filterSearch = serializeInboxFilters(filters);
  // An explicit default on a shared link still takes precedence over saved filters.
  if (!filterSearch && new URLSearchParams(search).has('recipient')) {
    return `?recipient=${DEFAULT_INBOX_RECIPIENT}`;
  }
  return filterSearch;
}

export function useSavedInboxFilters() {
  const organization = useOrganization();
  const user = useUser();
  const [savedSearch, setSavedSearch] = useSyncedLocalStorageState(
    `universal-inbox-filters:${organization.id}:${user.id}`,
    ''
  );
  const savedFilters = useMemo(() => loadFilters(savedSearch), [savedSearch]);
  return {savedFilters, setSavedSearch};
}

export function useInboxFilters() {
  const {savedFilters, setSavedSearch} = useSavedInboxFilters();
  const location = useLocation();
  const [filters, setQueryFilters] = useQueryStates(inboxFilterParsers);

  const restoreLocation = useMemo(() => {
    // nuqs can already have a filter edit queued before the URL updates.
    if (!hasInboxFilters(savedFilters) || hasInboxFilters(filters)) {
      return null;
    }
    const search = new URLSearchParams(location.search);
    if (Object.keys(inboxFilterParsers).some(key => search.has(key))) {
      return null;
    }
    return {...location, search: serializeInboxFilters(search, savedFilters)};
  }, [location, filters, savedFilters]);

  // Only an edit to the filters should change the preference. Opening a shared
  // link can temporarily show a different set of filters.
  const setFilters: SetInboxFilters = (update, options) =>
    setQueryFilters(queryFilters => {
      const previous = normalizeFilters(queryFilters);
      const changes = typeof update === 'function' ? update(previous) : update;
      const next = changes ? {...previous, ...changes} : null;
      // Filters in Archived are temporary and shouldn't overwrite inbox preferences.
      if (!next?.archived) {
        setSavedSearch(next ? serializeInboxFilters(next) : '');
      }
      return changes;
    }, options);

  return {filters: normalizeFilters(filters), setFilters, restoreLocation};
}
