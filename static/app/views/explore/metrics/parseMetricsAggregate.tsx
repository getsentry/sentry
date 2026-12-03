import {parseFunction} from 'sentry/utils/discover/fields';

import {NONE_UNIT} from './constants';
import type {TraceMetric} from './metricQuery';
import {findVirtualTraceMetricByAttribute} from './virtualMetrics';

export function parseMetricAggregate(aggregate: string): {
  aggregation: string;
  traceMetric: TraceMetric;
} {
  const parsed = parseFunction(aggregate);
  if (!parsed) {
    return {aggregation: 'count', traceMetric: {name: '', type: ''}};
  }

  // Format is: aggregate(value,metric_name,metric_type,unit) or aggregate_if(`query`,value,metric_name,metric_type,unit)
  const args = parsed.arguments ?? [];
  const offset = parsed.name.endsWith('_if') ? 1 : 0;
  const metricName = args[1 + offset] ?? '';
  const metricType = args[2 + offset] ?? '';
  const metricUnit = args[3 + offset] === '-' ? NONE_UNIT : args[3 + offset];

  // An aggregate that reads an attribute stands for that attribute's virtual metric.
  const virtual = findVirtualTraceMetricByAttribute(args[offset] ?? '', {
    name: metricName,
    type: metricType,
  });

  return {
    aggregation: parsed.name,
    traceMetric: virtual
      ? {name: virtual.name, type: virtual.type, unit: virtual.unit}
      : {name: metricName, type: metricType, unit: metricUnit},
  };
}
