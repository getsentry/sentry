import {useMemo} from 'react';

import {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';
import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import type {FilterKeySection} from 'sentry/components/searchQueryBuilder/types';
import {t} from 'sentry/locale';
import type {TagCollection} from 'sentry/types/group';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {FieldKind} from 'sentry/utils/fields';
import {
  useTraceItemSearchQueryBuilderProps,
  type TraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useTraceItemDatasetAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';

/**
 * Per-user counts: compared against each user's totals in range, as `crashed:>0`.
 */
const USER_NUMBER_KEYS: Array<[string, string]> = [
  ['sessions', t('Sessions')],
  ['unhealthy', t('Unhealthy sessions')],
  ['crashed', t('Crashed sessions')],
  ['errored', t('Sessions with errors')],
  ['errors', t('Error events')],
  ['releases', t('Releases used')],
];

/**
 * Who the user is: error events carry these, and some sessions do.
 */
const IDENTITY_KEYS: Array<[string, string]> = [
  ['user.id', t('User ID')],
  ['user.email', t('Email')],
  ['user.username', t('Username')],
  ['user.ip', t('IP address')],
];

/**
 * Keys only error events have: a filter on one keeps the users with a matching
 * event.
 */
const ERROR_KEYS: Array<[string, string, string[]?]> = [
  ['error.type', t('Error type')],
  ['error.value', t('Error message')],
  ['error.handled', t('Error handled'), ['true', 'false']],
  ['error.mechanism', t('Error mechanism')],
  ['level', t('Level'), ['fatal', 'error', 'warning', 'info', 'debug']],
  ['title', t('Error title')],
  ['culprit', t('Culprit')],
  ['transaction', t('Transaction')],
  ['issue', t('Issue')],
  ['http.url', t('URL')],
];

const SESSION_SECTION_KEYS = [
  'release',
  'environment',
  'user.geo.country_code',
  'os.name',
  'browser.name',
  'device.family',
  'session.status',
  'session.lifecycle',
  'sdk.name',
  'mcp.client.name',
];

function tagCollection(
  keys: Array<[string, string, string[]?]>,
  kind: FieldKind
): TagCollection {
  return Object.fromEntries(
    keys.map(([key, name, values]) => [
      key,
      {key, name, kind, ...(values ? {predefined: true, values} : {})},
    ])
  );
}

const USER_NUMBER_TAGS = tagCollection(USER_NUMBER_KEYS, FieldKind.MEASUREMENT);
const IDENTITY_TAGS = tagCollection(IDENTITY_KEYS, FieldKind.TAG);
const ERROR_TAGS = tagCollection(ERROR_KEYS, FieldKind.TAG);

interface UsersSearchBarProps {
  initialQuery: string;
  onSearch: (query: string) => void;
}

/**
 * The Users search: the standard Explore search bar over every session
 * attribute, with per-user counts, identity and error keys besides. Free text
 * matches a user's id, email, username and the attributes they are recognised
 * by; a whole email or IP finds them exactly.
 */
export function UsersSearchBar({initialQuery, onSearch}: UsersSearchBarProps) {
  const {attributes: sessionStrings, secondaryAliases: stringSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'string');
  const {attributes: sessionNumbers, secondaryAliases: numberSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'number');
  const {attributes: booleanAttributes, secondaryAliases: booleanSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'boolean');

  const stringAttributes = useMemo(
    () => ({...sessionStrings, ...IDENTITY_TAGS, ...ERROR_TAGS}),
    [sessionStrings]
  );
  const numberAttributes = useMemo(
    () => ({...sessionNumbers, ...USER_NUMBER_TAGS}),
    [sessionNumbers]
  );

  const props: TraceItemSearchQueryBuilderProps = {
    itemType: TraceItemDataset.SESSIONS,
    initialQuery,
    onSearch,
    searchSource: 'users',
    placeholder: t(
      'Search users by ID, email, IP, release, country, device, errors, sessions:>5…'
    ),
    stringAttributes,
    stringSecondaryAliases,
    numberAttributes,
    numberSecondaryAliases,
    booleanAttributes,
    booleanSecondaryAliases,
  };
  const providerProps = useTraceItemSearchQueryBuilderProps(props);

  const filterKeySections = useMemo((): FilterKeySection[] => {
    const known = new Set([
      ...Object.keys(USER_NUMBER_TAGS),
      ...Object.keys(IDENTITY_TAGS),
      ...Object.keys(ERROR_TAGS),
      ...SESSION_SECTION_KEYS,
    ]);
    return [
      {value: 'user', label: t('User'), children: [...Object.keys(IDENTITY_TAGS)]},
      {value: 'user_counts', label: t('Counts'), children: Object.keys(USER_NUMBER_TAGS)},
      {
        value: 'session',
        label: t('Sessions'),
        children: SESSION_SECTION_KEYS.filter(key => key in sessionStrings),
      },
      {value: 'errors', label: t('Errors'), children: Object.keys(ERROR_TAGS)},
      {
        value: 'custom_fields',
        label: t('Attributes'),
        children: [...Object.keys(sessionStrings), ...Object.keys(sessionNumbers)].filter(
          key => !known.has(key)
        ),
      },
    ].filter(section => section.children.length > 0);
  }, [sessionStrings, sessionNumbers]);

  // The standard builder, with the Users page's own key sections.
  const builderProps = {...providerProps, filterKeySections};
  return (
    <SearchQueryBuilderProvider {...builderProps}>
      <SearchQueryBuilder {...builderProps} />
    </SearchQueryBuilderProvider>
  );
}
