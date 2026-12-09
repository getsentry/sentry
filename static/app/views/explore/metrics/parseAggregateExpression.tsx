import {
  isTokenFunction,
  type TokenFunction,
} from 'sentry/components/arithmeticBuilder/token';
import {tokenizeExpression} from 'sentry/components/arithmeticBuilder/tokenizer';
import {EQUATION_PREFIX, isEquation} from 'sentry/utils/discover/fields';
import {
  VisualizeEquation,
  VisualizeFunction,
} from 'sentry/views/explore/queryParams/visualize';
import {getFunctionLabel} from 'sentry/views/explore/utils/getFunctionLabel';
import {parseConditionalAggregate} from 'sentry/views/explore/utils/parseConditionalAggregate';
import type {ChartType} from 'sentry/views/insights/common/components/chartTypes';

import {DEFAULT_EQUATION_LABEL} from './constants';
import {defaultMetricQuery, type BaseMetricQuery} from './metricQuery';
import {parseMetricAggregate} from './parseMetricsAggregate';

interface ParsedAggregateExpression {
  /**
   * Equation in compact form using reference labels (e.g. "A + B / 2").
   * `null` when the input is a single aggregate rather than an equation.
   */
  compactExpression: string | null;
  /**
   * The equation row itself (a `BaseMetricQuery` whose visualize is an
   * equation). `null` when the input is a single aggregate.
   */
  equationRow: BaseMetricQuery | null;
  metricQueries: BaseMetricQuery[];
}

interface ParsedEquationComponent {
  /**
   * The filter query from the conditional aggregation if applicable.
   */
  filterQuery: string;
  /**
   * Function call in its plain `op(value,metric,type,unit)` form with the
   * conditional argument removed.
   */
  plainAggregate: string;
}

/**
 * Parses function tokens into the format to be represented as individual metric queries.
 *
 * The main normalization that's occurring here is the removal of the `_if` combinator if
 * applicable and extraction of the query from that combinator.
 */
export function normalizeFunctionToken(token: TokenFunction): ParsedEquationComponent {
  const parsed = parseConditionalAggregate(token.text);
  if (!parsed?.filter) {
    return {plainAggregate: token.text, filterQuery: ''};
  }

  return {
    plainAggregate: `${parsed.name}(${parsed.arguments.join(',')})`,
    filterQuery: parsed.filter,
  };
}

function makeMetricQuery(
  token: TokenFunction,
  label: string,
  defaultFilter?: string
): BaseMetricQuery {
  const {plainAggregate, filterQuery} = normalizeFunctionToken(token);
  const {traceMetric} = parseMetricAggregate(plainAggregate);
  const base = defaultMetricQuery();
  return {
    metric: traceMetric,
    label,
    queryParams: base.queryParams.replace({
      aggregateFields: [new VisualizeFunction(plainAggregate)],
      query: filterQuery || defaultFilter,
    }),
  };
}

function makeEquationRow(
  prefixedEquation: string,
  query?: string,
  chartType?: ChartType
): BaseMetricQuery {
  const base = defaultMetricQuery({type: 'equation'});
  return {
    metric: {name: '', type: ''},
    queryParams: base.queryParams.replace({
      aggregateFields: [new VisualizeEquation(prefixedEquation, {chartType})],
      query: query ?? '',
    }),
    label: DEFAULT_EQUATION_LABEL,
  };
}

function defaultRow(label: string): BaseMetricQuery {
  return {...defaultMetricQuery(), label};
}

/**
 * Parses a saved aggregate string (either a single `op(value,metric,type,unit)`
 * call, or an `equation|<expression>` composed of such calls) into metric queries.
 *
 * `_if(<filter>, value, metric, type, unit)` forms are normalized so `_if` is
 * removed and the filter is extracted.
 *
 * Duplicate function calls collapse to a single row so the resulting compact
 * expression may repeat a label (e.g. `A + A` when the user summed a metric
 * with an equivalent version of itself).
 */
export function parseAggregateExpression(
  aggregate: string,
  query?: string,
  chartType?: ChartType
): ParsedAggregateExpression {
  if (!isEquation(aggregate)) {
    const tokens = tokenizeExpression(aggregate);
    const functionToken = tokens.find(isTokenFunction);
    const label = getFunctionLabel(0);
    return {
      metricQueries: [
        functionToken ? makeMetricQuery(functionToken, label, query) : defaultRow(label),
      ],
      compactExpression: null,
      equationRow: null,
    };
  }

  const expressionText = aggregate.slice(EQUATION_PREFIX.length);
  const tokens = tokenizeExpression(expressionText);

  // Tracks a label for each unique function call in the equation. To be used
  // to generate the compact expression after parsing its subcomponents.
  const labelByAggregateString = new Map<string, string>();
  const metricQueries: BaseMetricQuery[] = [];

  // Iterate over the tokens and create a metric query for each unique function call.
  for (const token of tokens) {
    if (!isTokenFunction(token)) {
      continue;
    }
    if (labelByAggregateString.has(token.text)) {
      continue;
    }
    const label = getFunctionLabel(labelByAggregateString.size);
    const metricQuery = makeMetricQuery(token, label);
    // Formulas such as `performance_score()` name no metric, so there is no
    // metric row to make for them. They stay inline in the equation.
    if (!metricQuery.metric.name) {
      continue;
    }
    labelByAggregateString.set(token.text, label);
    metricQueries.push(metricQuery);
  }

  const compactExpression = tokens
    .map(token => labelByAggregateString.get(token.text) ?? token.text)
    .filter(text => text.length > 0)
    .join(' ');

  return {
    metricQueries,
    compactExpression,
    equationRow: makeEquationRow(aggregate, query, chartType),
  };
}
