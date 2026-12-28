import {SearchQueryBuilderProvider} from 'sentry/components/searchQueryBuilder/context';
import {t} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {
  TraceItemSearchQueryBuilder,
  useTraceItemSearchQueryBuilderProps,
  type TraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useTraceItemDatasetAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';

interface SessionsSearchBarProps {
  initialQuery: string;
  onSearch: (query: string) => void;
  searchSource: string;
  autoFocus?: boolean;
  onChange?: (query: string) => void;
  placeholder?: string;
  portalTarget?: HTMLElement | null;
}

/**
 * A search bar over the sessions dataset's attributes: `session.status`,
 * `user.id`, `os.name`, `flags.*`, and whatever else the session rows carry.
 */
export function SessionsSearchBar({
  initialQuery,
  onSearch,
  onChange,
  searchSource,
  autoFocus,
  placeholder,
  portalTarget,
}: SessionsSearchBarProps) {
  const {attributes: stringAttributes, secondaryAliases: stringSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'string');
  const {attributes: numberAttributes, secondaryAliases: numberSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'number');
  const {attributes: booleanAttributes, secondaryAliases: booleanSecondaryAliases} =
    useTraceItemDatasetAttributes(TraceItemDataset.SESSIONS, {}, 'boolean');

  const props: TraceItemSearchQueryBuilderProps = {
    itemType: TraceItemDataset.SESSIONS,
    initialQuery,
    onSearch,
    onChange,
    searchSource,
    autoFocus,
    portalTarget,
    placeholder:
      placeholder ?? t('Search sessions by status, user, release, OS, flags, and more'),
    stringAttributes,
    stringSecondaryAliases,
    numberAttributes,
    numberSecondaryAliases,
    booleanAttributes,
    booleanSecondaryAliases,
  };
  const providerProps = useTraceItemSearchQueryBuilderProps(props);

  return (
    <SearchQueryBuilderProvider {...providerProps}>
      <TraceItemSearchQueryBuilder {...props} />
    </SearchQueryBuilderProvider>
  );
}
