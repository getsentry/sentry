import type {Location} from 'history';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import type {Organization} from 'sentry/types/organization';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {makeTracesPathname} from 'sentry/views/traces/pathnames';

export enum TraceDrawerActionKind {
  INCLUDE = 'include',
  EXCLUDE = 'exclude',
  GREATER_THAN = 'greater_than',
  LESS_THAN = 'less_than',
}

// TODO(constantinius): Hoist literal-value handling into MutableSearch so UI-added
// filter values cannot be interpreted as search syntax by default.
function escapeSearchQuotedValue(value: string) {
  return value.replace(/"/g, '\\"');
}

export function formatSearchFilterValue(value: string | null) {
  if (value === null) {
    return '';
  }

  if (
    (value.startsWith('[') && value.endsWith(']')) ||
    (value.startsWith('"') && value.endsWith('"'))
  ) {
    return `"${escapeSearchQuotedValue(value)}"`;
  }
  return value;
}

export function getSearchInExploreTarget(
  organization: Organization,
  location: Location,
  projectIds: string | string[] | undefined,
  key: string,
  value: string | null,
  kind: TraceDrawerActionKind
) {
  const {start, end, statsPeriod} = normalizeDateTimeParams(location.query);
  const search = new MutableSearch('');
  const filterValue = formatSearchFilterValue(value);

  if (kind === TraceDrawerActionKind.INCLUDE) {
    search.setFilterValues(key, [filterValue]);
  } else if (kind === TraceDrawerActionKind.EXCLUDE) {
    search.setFilterValues(`!${key}`, [filterValue]);
  } else if (kind === TraceDrawerActionKind.GREATER_THAN) {
    search.setFilterValues(key, [`>${value}`]);
  } else {
    search.setFilterValues(key, [`<${value}`]);
  }

  return {
    pathname: makeTracesPathname({organization, path: '/'}),
    query: {
      start,
      end,
      statsPeriod,
      query: search.formatString(),
      project: projectIds ? projectIds : ALL_ACCESS_PROJECTS,
    },
  };
}
