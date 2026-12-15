import type {Location} from 'history';

import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {t} from 'sentry/locale';
import type {EventTransaction, Level} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {FieldValueType, getFieldDefinition} from 'sentry/utils/fields';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import type {AttributesTreeContent} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {fixJson} from 'sentry/views/explore/replays/detail/network/truncateJson/fixJson';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {makeTracesPathname} from 'sentry/views/traces/pathnames';

export function getProfileMeta(event: EventTransaction | null) {
  const profileId = event?.contexts?.profile?.profile_id;
  if (profileId) {
    return profileId;
  }
  const profilerId = event?.contexts?.profile?.profiler_id;
  if (profilerId) {
    const start = new Date(event.startTimestamp * 1000);
    const end = new Date(event.endTimestamp * 1000);
    return {profiler_id: profilerId, start: start.toISOString(), end: end.toISOString()};
  }
  return null;
}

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

function formatSearchFilterValue(value: string | null) {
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
  const {start, end, statsPeriod, utc} = normalizeDateTimeParams(location.query, {
    allowAbsolutePageDatetime: true,
  });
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
      utc,
      query: search.formatString(),
      project: projectIds ?? location.query.project ?? ALL_ACCESS_PROJECTS,
      environment: location.query.environment,
    },
  };
}

// Sort attributes alphabetically, prioritizing sentry.* in raw mode and span.* otherwise.
export function sortAttributes(
  attributes: TraceItemResponseAttribute[],
  useRawAttributeNames = false
) {
  const priorityPrefix = useRawAttributeNames ? 'sentry.' : 'span.';
  return attributes.toSorted((a, b) => {
    const aName = useRawAttributeNames ? (a.rawName ?? a.name) : a.name;
    const bName = useRawAttributeNames ? (b.rawName ?? b.name) : b.name;
    const aIsPriority = aName.startsWith(priorityPrefix);
    const bIsPriority = bName.startsWith(priorityPrefix);

    if (aIsPriority !== bIsPriority) {
      return aIsPriority ? -1 : 1;
    }
    return aName.localeCompare(bName);
  });
}

export function getAttributeFilterSearch(rowKey: string, rowValue: string | number) {
  const search = new MutableSearch('');
  search.addFilterValue(
    rowKey,
    typeof rowValue === 'number' ? rowValue.toString() : formatSearchFilterValue(rowValue)
  );
  return search.formatString();
}

export type KeyValueActionParams = {
  location: Location;
  organization: Organization;
  rowKey: string;
  rowValue: React.ReactNode;
  projectIds?: string | string[];
};

export function getTraceKeyValueActions(params: KeyValueActionParams): MenuItemProps[] {
  const {rowKey, rowValue, projectIds, location, organization} = params;
  const hasExploreEnabled = organization.features.includes('visibility-explore-view');

  if (
    !defined(rowValue) ||
    !defined(rowKey) ||
    (typeof rowValue !== 'string' && typeof rowValue !== 'number')
  ) {
    return [];
  }

  const copyAttributeFilterAction: MenuItemProps = {
    key: 'copy-attribute-filter',
    label: t('Copy attribute for filter'),
    onAction: () =>
      copyToClipboard(getAttributeFilterSearch(rowKey, rowValue), {
        successMessage: t('Attribute filter copied to clipboard'),
      }),
  };

  if (!hasExploreEnabled) {
    return [copyAttributeFilterAction];
  }

  const dropdownOptions = [
    {
      key: 'include',
      label: t('Find more samples with this value'),
      to: getSearchInExploreTarget(
        organization,
        location,
        projectIds,
        rowKey,
        rowValue.toString(),
        TraceDrawerActionKind.INCLUDE
      ),
    },
    {
      key: 'exclude',
      label: t('Find samples excluding this value'),
      to: getSearchInExploreTarget(
        organization,
        location,
        projectIds,
        rowKey,
        rowValue.toLocaleString(),
        TraceDrawerActionKind.EXCLUDE
      ),
    },
  ];

  const valueType = getFieldDefinition(rowKey, 'span')?.valueType;
  const isNumeric =
    typeof rowValue === 'number' ||
    (valueType &&
      [
        FieldValueType.DURATION,
        FieldValueType.NUMBER,
        FieldValueType.INTEGER,
        FieldValueType.PERCENTAGE,
        FieldValueType.DATE,
        FieldValueType.RATE,
        FieldValueType.PERCENT_CHANGE,
      ].includes(valueType));

  if (isNumeric) {
    dropdownOptions.push(
      {
        key: 'includeGreaterThan',
        label: t('Find samples with values greater than'),
        to: getSearchInExploreTarget(
          organization,
          location,
          projectIds,
          rowKey,
          rowValue.toString(),
          TraceDrawerActionKind.GREATER_THAN
        ),
      },
      {
        key: 'includeLessThan',
        label: t('Find samples with values less than'),
        to: getSearchInExploreTarget(
          organization,
          location,
          projectIds,
          rowKey,
          rowValue.toString(),
          TraceDrawerActionKind.LESS_THAN
        ),
      }
    );
  }

  return [...dropdownOptions, copyAttributeFilterAction];
}

export function getTraceAttributesTreeActions(
  params: Pick<KeyValueActionParams, 'location' | 'organization' | 'projectIds'>
): (content: AttributesTreeContent) => MenuItemProps[] {
  return (content: AttributesTreeContent) => {
    const rowKey = content.original?.original_attribute_key;
    const rowValue = content.value;
    if (!rowKey || !defined(rowValue)) {
      return [];
    }

    return getTraceKeyValueActions({
      rowKey,
      rowValue,
      projectIds: params.projectIds,
      location: params.location,
      organization: params.organization,
    });
  };
}

/**
 * Attempts to parse a JSON string, recursively unwrapping double-stringified arrays.
 */
export function tryParseJsonRecursive(value: unknown): unknown {
  if (typeof value !== 'string') {
    return value;
  }
  try {
    const parsedValue = JSON.parse(value);
    if (!Array.isArray(parsedValue)) {
      return parsedValue;
    }
    return parsedValue.map((item: unknown): unknown => tryParseJsonRecursive(item));
  } catch {
    return value;
  }
}

function containsFilteredPlaceholder(value: string): boolean {
  return value.includes('[Filtered]');
}
export function parseJsonWithFix(value: string): {
  fixedInvalidJson: boolean;
  parsed: any;
} {
  try {
    const parsed = JSON.parse(value);
    return {parsed, fixedInvalidJson: false};
  } catch {
    // Only treat [Filtered] as unfixable when JSON.parse actually fails.
    // Valid JSON that happens to contain "[Filtered]" in a quoted string
    // will have been parsed successfully above.
    if (containsFilteredPlaceholder(value)) {
      return {parsed: null, fixedInvalidJson: true};
    }

    try {
      const fixed = fixJson(value);
      const parsed = JSON.parse(fixed);
      return {parsed, fixedInvalidJson: true};
    } catch {
      // fixJson could not repair the string (e.g. bad escape sequences).
      // Return a graceful result so the caller can fall back to the raw string.
      return {parsed: null, fixedInvalidJson: true};
    }
  }
}

export type TraceIssueSeverityClassName = Level | 'occurrence' | 'default';

export function getTraceIssueSeverityClassName(
  issue: TraceTree.TraceIssue
): TraceIssueSeverityClassName {
  const level = issue.level;

  if (issue.event_type === 'error') {
    return level;
  }

  // Only consider error and fatal levels for non-error issues,
  // otherwise return 'occurrence'
  return ['error', 'fatal'].includes(level) ? level : 'occurrence';
}
