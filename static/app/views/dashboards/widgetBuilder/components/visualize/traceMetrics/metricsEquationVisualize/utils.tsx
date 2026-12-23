import uniqBy from 'lodash/uniqBy';

import {explodeFieldString, type Column} from 'sentry/utils/discover/fields';
import type {DisplayType} from 'sentry/views/dashboards/types';
import {BuilderStateAction} from 'sentry/views/dashboards/widgetBuilder/constants';
import {useWidgetBuilderContext} from 'sentry/views/dashboards/widgetBuilder/contexts/useWidgetBuilderContext';
import {getTraceMetricAggregateActionType} from 'sentry/views/dashboards/widgetBuilder/utils/buildTraceMetricAggregate';
import {FieldValueKind} from 'sentry/views/discover/table/types';
import {
  DEFAULT_YAXIS_BY_TYPE,
  ORDERED_AGGREGATES,
  RATE_AGGREGATES,
} from 'sentry/views/explore/metrics/constants';
import type {BaseMetricQuery} from 'sentry/views/explore/metrics/metricQuery';
import {MAX_METRICS_ALLOWED} from 'sentry/views/explore/metrics/multiMetricsQueryParams';
import {updateVisualizeYAxis} from 'sentry/views/explore/metrics/utils';
import {isGroupBy} from 'sentry/views/explore/queryParams/groupBy';
import {isVisualizeFunction} from 'sentry/views/explore/queryParams/visualize';

/**
 * Prepares series-mode metric queries for use in equation mode by replacing
 * rate and ordered aggregates, which equations don't support, with defaults
 * and removing duplicates that result from the replacement.
 */
export function prepareQueriesForEquationMode(
  queries: BaseMetricQuery[]
): BaseMetricQuery[] {
  // Subtract 1 to account for the equation row that will be added
  const replaced = queries.slice(0, MAX_METRICS_ALLOWED - 1).map(query => {
    const visualizes = query.queryParams.visualizes;
    let changed = false;
    const newVisualizes = visualizes.map(visualize => {
      if (!isVisualizeFunction(visualize)) {
        return visualize;
      }
      const aggName = visualize.parsedFunction?.name;
      if (
        !aggName ||
        (!RATE_AGGREGATES.has(aggName) && !ORDERED_AGGREGATES.has(aggName))
      ) {
        return visualize;
      }
      changed = true;
      const defaultAgg = DEFAULT_YAXIS_BY_TYPE[query.metric.type] ?? 'sum';
      return updateVisualizeYAxis(visualize, defaultAgg, query.metric);
    });

    if (!changed) {
      return query;
    }

    return {
      ...query,
      queryParams: query.queryParams.replace({
        aggregateFields: [
          ...newVisualizes,
          ...query.queryParams.aggregateFields.filter(isGroupBy),
        ],
      }),
    };
  });

  return uniqBy(replaced, query =>
    JSON.stringify(query.queryParams.visualizes.map(v => v.yAxis).sort())
  );
}

// Triggers a y-axis update using the correct action type based on the display type.
export function dispatchYAxisUpdate(
  yAxis: string,
  currentAggregate: string,
  displayType: DisplayType | undefined,
  fields: Column[] | undefined,
  dispatch: ReturnType<typeof useWidgetBuilderContext>['dispatch']
) {
  if (yAxis === currentAggregate) {
    return;
  }
  const actionType = getTraceMetricAggregateActionType(displayType);
  const aggregate = explodeFieldString(yAxis);
  if (actionType === BuilderStateAction.SET_FIELDS) {
    const currentNonAggregates =
      fields?.filter(f => f.kind === FieldValueKind.FIELD) ?? [];
    dispatch({type: actionType, payload: [...currentNonAggregates, aggregate]});
  } else {
    dispatch({type: actionType, payload: [aggregate]});
  }
}
