import {MutableSearch} from 'sentry/components/searchSyntax/mutableSearch';
import {isAggregateField, isEquation} from 'sentry/utils/discover/fields';
import {classifyTagKey, FieldKind, FieldValueType} from 'sentry/utils/fields';
import {getFieldDefinitionForDataset} from 'sentry/views/dashboards/globalFilter/utils';
import {WidgetType} from 'sentry/views/dashboards/types';

// Widget Viewer specific query params so we don't interfere with other params like GSH
export enum WidgetViewerQueryField {
  SORT = 'sort',
  QUERY = 'query',
  LEGEND = 'legend',
  PAGE = 'page',
  CURSOR = 'cursor',
  WIDTH = 'width',
  START = 'viewerStart',
  END = 'viewerEnd',
  TABLE_SEARCH = 'tableSearch',
}

export function isWidgetViewerPath(pathname: string) {
  return pathname.match(/\/widget\/\d+\/$/);
}

/**
 * The group by columns that a free text table search can match with a
 * "contains" filter: string columns that accept wildcards.
 */
export function getTableSearchColumns(
  columns: string[],
  widgetType: WidgetType | undefined
): string[] {
  if (widgetType === WidgetType.ISSUE || widgetType === WidgetType.RELEASE) {
    return [];
  }

  return columns.filter(column => {
    if (!column || isAggregateField(column) || isEquation(column)) {
      return false;
    }
    // Typed number and boolean attributes, such as `tags[foo,number]`
    if (classifyTagKey(column) !== FieldKind.TAG) {
      return false;
    }
    const definition = getFieldDefinitionForDataset(
      {key: column, name: column},
      widgetType ?? WidgetType.ERRORS
    );
    if (definition?.allowWildcard === false) {
      return false;
    }
    return (definition?.valueType ?? FieldValueType.STRING) === FieldValueType.STRING;
  });
}

/**
 * Builds a condition that keeps rows where any of the columns contains the
 * search text, so the backend filters every page and not only the loaded one.
 */
export function getTableSearchConditions(columns: string[], search: string): string {
  // A trailing backslash would escape the closing quote or wildcard of the filter.
  const text = search.trim().replace(/\\+$/, '');
  if (!text || columns.length === 0) {
    return '';
  }

  const filters = columns.map(column =>
    new MutableSearch('').addContainsFilterValue(column, text).formatString()
  );

  return filters.length === 1 ? filters[0]! : `(${filters.join(' OR ')})`;
}
