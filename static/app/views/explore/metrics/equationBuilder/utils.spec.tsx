import {Expression} from 'sentry/components/arithmeticBuilder/expression';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import type {BaseMetricQuery} from 'sentry/views/explore/metrics/metricQuery';
import {ReadableQueryParams} from 'sentry/views/explore/queryParams/readableQueryParams';
import {
  VisualizeEquation,
  VisualizeFunction,
} from 'sentry/views/explore/queryParams/visualize';

import {resolveExpression, syncEquationMetricQueries, unresolveExpression} from './utils';

describe('unresolveExpression', () => {
  it('replaces function calls with reference labels', () => {
    const result = unresolveExpression(
      'sum(value,metricA,counter,none) + avg(value,metricB,gauge,none)',
      {A: 'sum(value,metricA,counter,none)', B: 'avg(value,metricB,gauge,none)'}
    );
    expect(result).toBe('A + B');
  });

  it('removes extra whitespace from expression', () => {
    const result = unresolveExpression('sum(value,metricA,counter,none)      + 2', {
      A: 'sum(value,metricA,counter,none)',
    });
    expect(result).toBe('A + 2');
    expect(result).not.toMatch(/^\s|\s$/);
  });

  it('returns original text when no references match', () => {
    const result = unresolveExpression('sum(value,metricA,counter,none) + 2', {});
    expect(result).toBe('sum(value,metricA,counter,none) + 2');
  });
});

describe('resolveExpression', () => {
  it('keeps free text when the expression is invalid', () => {
    const expression = new Expression('A + typo', new Set(['A']));

    const result = resolveExpression(expression, {A: 'sum(value,metricA,counter,none)'});

    expect(result.text).toBe('sum(value,metricA,counter,none) + typo');
  });
});

describe('syncEquationMetricQueries', () => {
  it('updates equations when a referenced metric with quoted query filter changes', () => {
    const metricQueries: BaseMetricQuery[] = [
      {
        label: 'A',
        metric: {name: 'agent.invocations.error', type: 'counter', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: 'agent_name:["Agent Run","Assisted Query Agent - Traces"]',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,agent.invocations.error,counter,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'B',
        metric: {name: 'agent.invocations', type: 'counter', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,agent.invocations,counter,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'ƒ1',
        metric: {name: '', type: ''},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.AGGREGATE,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeEquation(
              'equation|sum_if(`agent_name:["Agent Run","Assisted Query Agent - Traces"]`,value,agent.invocations.error,counter,none) / sum(value,agent.invocations,counter,none) * 100'
            ),
          ],
          aggregateSortBys: [],
        }),
      },
    ];

    const updatedQueries = syncEquationMetricQueries(
      metricQueries,
      {
        A: 'sum_if(`agent_name:["Agent Run","Assisted Query Agent - Traces"]`,value,agent.invocations.error,counter,none)',
        B: 'sum(value,agent.invocations,counter,none)',
      },
      {
        A: 'sum_if(`agent_name:"Bug Prediction"`,value,agent.invocations.error,counter,none)',
        B: 'sum(value,agent.invocations,counter,none)',
      }
    );

    expect(updatedQueries[2]!.queryParams.visualizes[0]!.yAxis).toBe(
      'equation|sum_if(`agent_name:"Bug Prediction"`,value,agent.invocations.error,counter,none) / sum(value,agent.invocations,counter,none) * 100'
    );
  });

  it('correctly updates equations when two references resolve to the same value', () => {
    const metricQueries: BaseMetricQuery[] = [
      {
        label: 'A',
        metric: {name: 'metricA', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricA,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'B',
        metric: {name: 'metricA', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricA,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'ƒ1',
        metric: {name: '', type: ''},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.AGGREGATE,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeEquation(
              'equation|sum(value,metricA,distribution,none) + sum(value,metricA,distribution,none)',
              {internalExpression: 'A + B'}
            ),
          ],
          aggregateSortBys: [],
        }),
      },
    ];

    const updatedQueries = syncEquationMetricQueries(
      metricQueries,
      {
        A: 'sum(value,metricA,distribution,none)',
        B: 'sum(value,metricA,distribution,none)',
      },
      {
        A: 'sum(value,metricA,distribution,none)',
        B: 'avg(value,metricA,distribution,none)',
      }
    );

    expect(updatedQueries[2]!.queryParams.visualizes[0]!.yAxis).toBe(
      'equation|sum(value,metricA,distribution,none) + avg(value,metricA,distribution,none)'
    );
  });

  it('correctly updates equations with non-alphabetical label order in expression', () => {
    const metricQueries: BaseMetricQuery[] = [
      {
        label: 'A',
        metric: {name: 'metricA', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricA,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'B',
        metric: {name: 'metricA', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricA,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'ƒ1',
        metric: {name: '', type: ''},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.AGGREGATE,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeEquation(
              'equation|sum(value,metricA,distribution,none) + sum(value,metricA,distribution,none)',
              {internalExpression: 'B + A'}
            ),
          ],
          aggregateSortBys: [],
        }),
      },
    ];

    const updatedQueries = syncEquationMetricQueries(
      metricQueries,
      {
        A: 'sum(value,metricA,distribution,none)',
        B: 'sum(value,metricA,distribution,none)',
      },
      {
        A: 'sum(value,metricA,distribution,none)',
        B: 'avg(value,metricA,distribution,none)',
      }
    );

    expect(updatedQueries[2]!.queryParams.visualizes[0]!.yAxis).toBe(
      'equation|avg(value,metricA,distribution,none) + sum(value,metricA,distribution,none)'
    );
  });

  it('updates every equation when a referenced metric changes', () => {
    const metricQueries: BaseMetricQuery[] = [
      {
        label: 'A',
        metric: {name: 'metricA', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricA,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'B',
        metric: {name: 'metricB', type: 'distribution', unit: 'none'},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.SAMPLES,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeFunction('sum(value,metricB,distribution,none)'),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'ƒ1',
        metric: {name: '', type: ''},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.AGGREGATE,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeEquation(
              'equation|sum(value,metricA,distribution,none) + sum(value,metricB,distribution,none)'
            ),
          ],
          aggregateSortBys: [],
        }),
      },
      {
        label: 'ƒ2',
        metric: {name: '', type: ''},
        queryParams: new ReadableQueryParams({
          extrapolate: true,
          mode: Mode.AGGREGATE,
          query: '',
          cursor: '',
          fields: ['id', 'timestamp'],
          sortBys: [],
          aggregateCursor: '',
          aggregateFields: [
            new VisualizeEquation(
              'equation|sum(value,metricA,distribution,none) - sum(value,metricB,distribution,none)'
            ),
          ],
          aggregateSortBys: [],
        }),
      },
    ];

    const updatedQueries = syncEquationMetricQueries(
      metricQueries,
      {
        A: 'sum(value,metricA,distribution,none)',
        B: 'sum(value,metricB,distribution,none)',
      },
      {
        A: 'avg(value,metricA,distribution,none)',
        B: 'sum(value,metricB,distribution,none)',
      }
    );

    expect(updatedQueries[2]!.queryParams.visualizes[0]!.yAxis).toBe(
      'equation|avg(value,metricA,distribution,none) + sum(value,metricB,distribution,none)'
    );
    expect(updatedQueries[3]!.queryParams.visualizes[0]!.yAxis).toBe(
      'equation|avg(value,metricA,distribution,none) - sum(value,metricB,distribution,none)'
    );
  });
});
