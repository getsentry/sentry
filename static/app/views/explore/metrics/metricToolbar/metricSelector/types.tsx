import type {SelectOption} from '@sentry/scraps/compactSelect';

import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import type {TraceMetricTypeValue} from 'sentry/views/explore/metrics/types';

export interface MetricSelectorOption extends SelectOption<string> {
  kind: 'metric';
  metricName: string;
  metricType: TraceMetricTypeValue;
  count?: number;
  lastSeen?: number;
  metricUnit?: string | null;
  /**
   * For a virtual metric, the stored metric its attribute lives on. Details
   * such as attributes are looked up on it.
   */
  sourceMetric?: TraceMetric;
  tooltip?: string;
}

interface FieldSelectorOption extends SelectOption<string> {
  kind: 'field';
  textValue: string;
  tooltip?: string;
}

interface FreeformSelectorOption extends SelectOption<string> {
  kind: 'freeform';
  metricName: string;
  textValue: string;
  /**
   * Metrics can only have letters, numbers, underscores or periods.
   */
  isInvalid?: boolean;
  tooltip?: string;
}

interface FreeformMetricTypeSelectorOption extends SelectOption<string> {
  kind: 'freeformMetricType';
  metricType: TraceMetricTypeValue;
  textValue: string;
  tooltip?: string;
}

interface FreeformMetricUnitSelectorOption extends SelectOption<string> {
  kind: 'freeformMetricUnit';
  metricUnit: string;
  textValue: string;
  tooltip?: string;
}

export type MetricSelectorItem =
  | MetricSelectorOption
  | FieldSelectorOption
  | FreeformSelectorOption
  | FreeformMetricTypeSelectorOption
  | FreeformMetricUnitSelectorOption;

export function isMetricSelectorOption(
  option: MetricSelectorItem
): option is MetricSelectorOption {
  return option.kind === 'metric';
}
