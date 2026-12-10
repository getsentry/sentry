import {WidgetType} from 'sentry/views/dashboards/types';
import {parseAsTransformations} from 'sentry/views/dashboards/utils/transformations';
import {
  WIDGET_BUILDER_SESSION_STORAGE_KEY_MAP,
  type WidgetBuilderState,
  type WidgetBuilderStateQueryParams,
} from 'sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderState';

import {
  serializeFields,
  serializeLinkedDashboards,
  serializeSorts,
  serializeThresholds,
} from './serialization.ts';

export function convertBuilderStateToStateQueryParams(
  state: WidgetBuilderState
): WidgetBuilderStateQueryParams {
  const {fields, yAxis, sort, thresholds, linkedDashboards, transformations, ...rest} =
    state;
  const allowedRemainingParams = Object.fromEntries(
    Object.entries(rest).filter(
      // all state params that use session storage instead of url query params
      ([key]) => !Object.keys(WIDGET_BUILDER_SESSION_STORAGE_KEY_MAP).includes(key)
    )
  );
  return {
    ...allowedRemainingParams,
    field: serializeFields(fields ?? []),
    yAxis: serializeFields(yAxis ?? []),
    ...(transformations && {
      transformations: parseAsTransformations.serialize(transformations),
    }),
    sort: serializeSorts(WidgetType.SPANS)(sort ?? []),
    thresholds: thresholds ? serializeThresholds(thresholds) : undefined,
    linkedDashboards: linkedDashboards
      ? serializeLinkedDashboards(linkedDashboards)
      : undefined,
  };
}
