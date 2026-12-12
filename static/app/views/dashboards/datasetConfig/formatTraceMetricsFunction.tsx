import {parseFunction, type ParsedFunction} from 'sentry/utils/discover/fields';
import {findVirtualTraceMetricName} from 'sentry/views/explore/metrics/virtualMetricNames';

/**
 * The metric an aggregate reads, named after the virtual metric when it reads
 * a virtual metric's attribute.
 */
function metricName(func: ParsedFunction | null | undefined) {
  const [attribute = '', name] = func?.arguments ?? [];
  return name === undefined ? '…' : (findVirtualTraceMetricName(attribute, name) ?? name);
}

export function formatTraceMetricsFunction(valueToParse: string | string[]) {
  if (Array.isArray(valueToParse)) {
    const parsedFunctions = valueToParse.map(v => parseFunction(v));
    const functionNames = parsedFunctions.map(f => f?.name).join(', ');
    return `${functionNames}(${metricName(parsedFunctions[0])})`;
  }

  const parsedFunction = parseFunction(valueToParse);
  if (parsedFunction) {
    return `${parsedFunction.name}(${metricName(parsedFunction)})`;
  }
  return valueToParse;
}
