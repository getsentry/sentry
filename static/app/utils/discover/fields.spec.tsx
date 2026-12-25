import {OrganizationFixture} from 'sentry-fixture/organization';

import type {ColumnValueType} from './fields';
import {
  aggregateMultiPlotType,
  aggregateOutputType,
  explodeField,
  fieldAlignment,
  generateAggregateFields,
  generateEquationFieldAsString,
  generateFieldAsString,
  getAggregateAlias,
  isAggregateEquation,
  isAggregateField,
  isMeasurement,
  measurementType,
  parseFunction,
  prettifyParsedFunction,
} from './fields';

describe('parseFunction', () => {
  it('returns null on non aggregate fields', () => {
    expect(parseFunction('field')).toBeNull();
    expect(parseFunction('under_field')).toBeNull();
    expect(parseFunction('foo.bar.is-Enterprise_42')).toBeNull();
  });

  it('handles saved formulas', () => {
    expect(parseFunction('formula.apdex(span.duration,300)')).toEqual({
      name: 'formula.apdex',
      arguments: ['span.duration', '300'],
    });
    expect(parseFunction('formula.my-apdex v2(span.duration)')).toEqual({
      name: 'formula.my-apdex v2',
      arguments: ['span.duration'],
    });
    expect(parseFunction('other.apdex(span.duration)')).toBeNull();
  });

  it('handles 0 arg functions', () => {
    expect(parseFunction('count()')).toEqual({name: 'count', arguments: []});
    expect(parseFunction('count_unique()')).toEqual({
      name: 'count_unique',
      arguments: [],
    });
  });

  it('handles 1 arg functions', () => {
    expect(parseFunction('count(id)')).toEqual({name: 'count', arguments: ['id']});
    expect(parseFunction('count_unique(user)')).toEqual({
      name: 'count_unique',
      arguments: ['user'],
    });
    expect(parseFunction('count_unique(issue.id)')).toEqual({
      name: 'count_unique',
      arguments: ['issue.id'],
    });
    expect(parseFunction('count(foo.bar.is-Enterprise_42)')).toEqual({
      name: 'count',
      arguments: ['foo.bar.is-Enterprise_42'],
    });
  });

  it('handles 2 arg functions', () => {
    expect(parseFunction('percentile(transaction.duration,0.81)')).toEqual({
      name: 'percentile',
      arguments: ['transaction.duration', '0.81'],
    });
    expect(parseFunction('percentile(transaction.duration,  0.11)')).toEqual({
      name: 'percentile',
      arguments: ['transaction.duration', '0.11'],
    });
  });

  it('handles 3 arg functions', () => {
    expect(parseFunction('count_if(transaction.duration,greater,0.81)')).toEqual({
      name: 'count_if',
      arguments: ['transaction.duration', 'greater', '0.81'],
    });
    expect(parseFunction('count_if(some_tag,greater,"0.81,123,152,()")')).toEqual({
      name: 'count_if',
      arguments: ['some_tag', 'greater', '"0.81,123,152,()"'],
    });
    expect(parseFunction('function(foo, bar, baz)')).toEqual({
      name: 'function',
      arguments: ['foo', 'bar', 'baz'],
    });
  });

  it('handles 4 arg functions', () => {
    expect(parseFunction('to_other(release,"0.81,123,152,()",others,current)')).toEqual({
      name: 'to_other',
      arguments: ['release', '"0.81,123,152,()"', 'others', 'current'],
    });
  });

  it('handles functions with numeric tag arguments', () => {
    expect(parseFunction('count(tags[foo,number])')).toEqual({
      name: 'count',
      arguments: ['tags[foo,number]'],
    });
  });

  it('annotates filter when the first argument is backtick-wrapped', () => {
    expect(parseFunction('avg_if(`span.op:db`,span.duration)')).toEqual({
      name: 'avg_if',
      arguments: ['`span.op:db`', 'span.duration'],
      filter: 'span.op:db',
    });
  });

  it('does not split backtick wrapped search filters on commas', () => {
    expect(parseFunction('avg_if(`span.op:[db,http]`,span.duration)')).toEqual({
      name: 'avg_if',
      arguments: ['`span.op:[db,http]`', 'span.duration'],
      filter: 'span.op:[db,http]',
    });
    expect(
      parseFunction('count_if(`span.description:"GET /foo, /bar"`,span.duration)')
    ).toEqual({
      name: 'count_if',
      arguments: ['`span.description:"GET /foo, /bar"`', 'span.duration'],
      filter: 'span.description:"GET /foo, /bar"',
    });
    expect(parseFunction('avg_if(`tags[Limit,number]:>5`,span.duration)')).toEqual({
      name: 'avg_if',
      arguments: ['`tags[Limit,number]:>5`', 'span.duration'],
      filter: 'tags[Limit,number]:>5',
    });
  });

  it('handles backtick wrapped search filters as the only argument', () => {
    expect(parseFunction('count_if(`span.op:db`)')).toEqual({
      name: 'count_if',
      arguments: ['`span.op:db`'],
      filter: 'span.op:db',
    });
  });

  it('annotates filters containing commas and quotes', () => {
    expect(
      parseFunction('avg_if(`span.op:[db,http] AND span.status:ok`,span.duration)')
    ).toEqual({
      name: 'avg_if',
      arguments: ['`span.op:[db,http] AND span.status:ok`', 'span.duration'],
      filter: 'span.op:[db,http] AND span.status:ok',
    });
  });

  it('leaves Discover style count_if untouched', () => {
    expect(parseFunction('count_if(span.duration,equals,300)')).toEqual({
      name: 'count_if',
      arguments: ['span.duration', 'equals', '300'],
    });
  });

  it('leaves plain aggregates without a filter key', () => {
    expect(parseFunction('avg(span.duration)')).toEqual({
      name: 'avg',
      arguments: ['span.duration'],
    });
  });

  it('does not treat backtick args as filters on non-_if aggregates', () => {
    expect(parseFunction('avg(`span.op:db`,span.duration)')).toEqual({
      name: 'avg',
      arguments: ['`span.op:db`', 'span.duration'],
    });
  });
});

describe('generateFieldAsString', () => {
  it('quotes function arguments that cannot parse raw', () => {
    expect(
      generateFieldAsString({
        kind: 'function',
        function: ['count_if', 'transaction.duration', 'equals', 'foo bar'],
      })
    ).toBe('count_if(transaction.duration,equals,"foo bar")');
  });

  it('preserves already quoted function arguments', () => {
    expect(
      generateFieldAsString({
        kind: 'function',
        function: ['count_if', 'transaction.duration', 'equals', '"foo bar"'],
      })
    ).toBe('count_if(transaction.duration,equals,"foo bar")');
  });

  it('preserves explicit tag function arguments', () => {
    expect(
      generateFieldAsString({
        kind: 'function',
        function: ['count', 'tags[foo,number]', undefined, undefined],
      })
    ).toBe('count(tags[foo,number])');
  });

  it('preserves backtick wrapped search filter arguments', () => {
    expect(
      generateFieldAsString({
        kind: 'function',
        function: ['avg_if', '`span.op:[db,http]`', 'span.duration', undefined],
      })
    ).toBe('avg_if(`span.op:[db,http]`,span.duration)');
  });

  it('round-trips quoted function arguments through field parsing', () => {
    expect(
      explodeField({field: 'count_if(transaction.duration,equals,"foo bar")'})
    ).toEqual({
      kind: 'function',
      function: ['count_if', 'transaction.duration', 'equals', 'foo bar'],
    });
  });
});

describe('generateEquationFieldAsString', () => {
  it('uses function-safe field serialization', () => {
    expect(
      generateEquationFieldAsString({
        kind: 'function',
        function: ['count_if', 'transaction.duration', 'equals', 'foo bar'],
      })
    ).toBe('count_if(transaction.duration,equals,"foo bar")');
  });
});

describe('getAggregateAlias', () => {
  it('no-ops simple fields', () => {
    expect(getAggregateAlias('field')).toBe('field');
    expect(getAggregateAlias('under_field')).toBe('under_field');
    expect(getAggregateAlias('foo.bar.is-Enterprise_42')).toBe(
      'foo.bar.is-Enterprise_42'
    );
  });

  it('handles 0 arg functions', () => {
    expect(getAggregateAlias('count()')).toBe('count');
    expect(getAggregateAlias('count_unique()')).toBe('count_unique');
  });

  it('handles 1 arg functions', () => {
    expect(getAggregateAlias('count(id)')).toBe('count_id');
    expect(getAggregateAlias('count_unique(user)')).toBe('count_unique_user');
    expect(getAggregateAlias('count_unique(issue.id)')).toBe('count_unique_issue_id');
    expect(getAggregateAlias('count(foo.bar.is-Enterprise_42)')).toBe(
      'count_foo_bar_is_Enterprise_42'
    );
  });

  it('handles 2 arg functions', () => {
    expect(getAggregateAlias('percentile(transaction.duration,0.81)')).toBe(
      'percentile_transaction_duration_0_81'
    );
    expect(getAggregateAlias('percentile(transaction.duration,  0.11)')).toBe(
      'percentile_transaction_duration_0_11'
    );
  });

  it('handles to_other with symbols', () => {
    expect(
      getAggregateAlias('to_other(release,"release:beta@1.1.1 (2)",others,current)')
    ).toBe('to_other_release__release_beta_1_1_1__2___others_current');
  });

  it('keeps the search filter in EAP conditional aggregate aliases', () => {
    expect(getAggregateAlias('avg_if(`span.op:db`,span.duration)')).toBe(
      'avg_if__span_op_db__span_duration'
    );
    expect(getAggregateAlias('count_if(`span.op:db`,span.duration)')).toBe(
      'count_if__span_op_db__span_duration'
    );
    expect(getAggregateAlias('count_if(`span.op:http`,span.duration)')).toBe(
      'count_if__span_op_http__span_duration'
    );
    expect(getAggregateAlias('count(span.duration)')).toBe('count_span_duration');
  });
});

describe('isAggregateField', () => {
  it('detects aliases', () => {
    expect(isAggregateField('p888')).toBe(false);
    expect(isAggregateField('other_field')).toBe(false);
    expect(isAggregateField('foo.bar.is-Enterprise_42')).toBe(false);
  });

  it('detects functions', () => {
    expect(isAggregateField('count()')).toBe(true);
    expect(isAggregateField('p75()')).toBe(true);
    expect(isAggregateField('percentile(transaction.duration, 0.55)')).toBe(true);
    expect(isAggregateField('last_seen()')).toBe(true);
    expect(isAggregateField('thing(')).toBe(false);
    expect(isAggregateField('unique_count(user)')).toBe(true);
    expect(isAggregateField('unique_count(foo.bar.is-Enterprise_42)')).toBe(true);
  });
});

describe('isAggregateEquation', () => {
  it('detects functions', () => {
    expect(isAggregateEquation('equation|5 + count()')).toBe(true);
    expect(
      isAggregateEquation('equation|percentile(transaction.duration, 0.55) / count()')
    ).toBe(true);
    expect(isAggregateEquation('equation|(5 + 5) + (count() - 2)')).toBe(true);
  });

  it('detects lack of functions', () => {
    expect(isAggregateEquation('equation|5 + 5')).toBe(false);
    expect(isAggregateEquation('equation|(5 + 5)')).toBe(false);
    expect(isAggregateEquation('equation|5 + (thing - other_thing)')).toBe(false);
    expect(isAggregateEquation('equation|5+(thing-other_thing)')).toBe(false);
  });
});

describe('measurement', () => {
  it('isMeasurement', () => {
    expect(isMeasurement('measurements.fp')).toBe(true);
    expect(isMeasurement('measurements.fcp')).toBe(true);
    expect(isMeasurement('measurements.lcp')).toBe(true);
    expect(isMeasurement('measurements.fid')).toBe(true);
    expect(isMeasurement('measurements.foo')).toBe(true);
    expect(isMeasurement('measurements.bar')).toBe(true);
    expect(isMeasurement('timestamp')).toBe(false);
    expect(isMeasurement('project.id')).toBe(false);
    expect(isMeasurement('transaction')).toBe(false);
    expect(isMeasurement('max(timestamp)')).toBe(false);
    expect(isMeasurement('percentile(measurements.fcp, 0.5)')).toBe(false);
  });

  it('measurementType', () => {
    expect(measurementType('measurements.fp')).toBe('duration');
    expect(measurementType('measurements.fcp')).toBe('duration');
    expect(measurementType('measurements.lcp')).toBe('duration');
    expect(measurementType('measurements.fid')).toBe('duration');
    expect(measurementType('measurements.foo')).toBe('number');
    expect(measurementType('measurements.bar')).toBe('number');
  });
});

describe('explodeField', () => {
  it('explodes fields', () => {
    expect(explodeField({field: 'foobar'})).toEqual({kind: 'field', field: 'foobar'});

    // has width
    expect(explodeField({field: 'foobar', width: 123})).toEqual({
      kind: 'field',
      field: 'foobar',
    });

    // has aggregation
    expect(explodeField({field: 'count(foobar)', width: 123})).toEqual({
      kind: 'function',
      function: ['count', 'foobar', undefined, undefined],
    });

    // custom tag
    expect(explodeField({field: 'foo.bar.is-Enterprise_42', width: 123})).toEqual({
      kind: 'field',
      field: 'foo.bar.is-Enterprise_42',
    });

    // custom tag with aggregation
    expect(explodeField({field: 'count(foo.bar.is-Enterprise_42)', width: 123})).toEqual({
      kind: 'function',
      function: ['count', 'foo.bar.is-Enterprise_42', undefined, undefined],
    });
  });

  it('round-trips backtick-wrapped _if filters', () => {
    expect(explodeField({field: 'avg_if(`span.op:db`,span.duration)'})).toEqual({
      kind: 'function',
      function: ['avg_if', '`span.op:db`', 'span.duration'],
    });
    expect(
      generateFieldAsString(explodeField({field: 'avg_if(`span.op:db`,span.duration)'}))
    ).toBe('avg_if(`span.op:db`,span.duration)');
  });
});

describe('aggregateOutputType', () => {
  it('handles unknown fields', () => {
    expect(aggregateOutputType('')).toBe('number');
    expect(aggregateOutputType('blerg')).toBe('number');
  });

  it('handles duration functions', () => {
    expect(aggregateOutputType('p50()')).toBe('duration');
    expect(aggregateOutputType('p75()')).toBe('duration');
    expect(aggregateOutputType('p95()')).toBe('duration');
    expect(aggregateOutputType('p99()')).toBe('duration');
    expect(aggregateOutputType('p100()')).toBe('duration');
    expect(aggregateOutputType('p50(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('p75(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('p95(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('p99(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('p100(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('percentile(transaction.duration, 0.51)')).toBe(
      'duration'
    );
    expect(aggregateOutputType('percentile(transaction.duration,0.99)')).toBe('duration');
  });

  it('handles percentage functions', () => {
    expect(aggregateOutputType('failure_rate()')).toBe('percentage');
  });

  it('handles number functions', () => {
    expect(aggregateOutputType('apdex()')).toBe('number');
    expect(aggregateOutputType('apdex(500)')).toBe('number');
    expect(aggregateOutputType('count_miserable(user, 500)')).toBe('number');
    expect(aggregateOutputType('user_misery(500)')).toBe('number');
    expect(aggregateOutputType('eps()')).toBe('number');
    expect(aggregateOutputType('epm()')).toBe('number');
  });

  it('handles inherit functions', () => {
    expect(aggregateOutputType('sum(transaction.duration)')).toBe('duration');
    expect(aggregateOutputType('sum(stack.colno)')).toBe('number');

    expect(aggregateOutputType('min(stack.colno)')).toBe('number');
    expect(aggregateOutputType('min(timestamp)')).toBe('date');

    expect(aggregateOutputType('max(stack.colno)')).toBe('number');
    expect(aggregateOutputType('max(timestamp)')).toBe('date');
  });

  it('handles measurements', () => {
    expect(aggregateOutputType('sum(measurements.fcp)')).toBe('duration');
    expect(aggregateOutputType('min(measurements.fcp)')).toBe('duration');
    expect(aggregateOutputType('max(measurements.fcp)')).toBe('duration');
    expect(aggregateOutputType('avg(measurements.fcp)')).toBe('duration');
    expect(aggregateOutputType('percentile(measurements.fcp, 0.5)')).toBe('duration');
    expect(aggregateOutputType('sum(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('min(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('max(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('avg(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('percentile(measurements.bar, 0.5)')).toBe('number');
    expect(aggregateOutputType('p50(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('p75(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('p95(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('p99(measurements.bar)')).toBe('number');
    expect(aggregateOutputType('p100(measurements.bar)')).toBe('number');
  });
});

describe('aggregateMultiPlotType', () => {
  it('handles unknown functions', () => {
    expect(aggregateMultiPlotType('blerg')).toBe('area');
    expect(aggregateMultiPlotType('blerg(uhoh)')).toBe('area');
  });
  it('handles known functions', () => {
    expect(aggregateMultiPlotType('sum(transaction.duration)')).toBe('area');
    expect(aggregateMultiPlotType('p95()')).toBe('line');
    expect(aggregateMultiPlotType('equation|sum(transaction.duration) / 2')).toBe('line');
    expect(aggregateMultiPlotType('avg_if(`span.op:db`,span.duration)')).toBe('line');
  });
});

describe('generateAggregateFields', () => {
  const organization = OrganizationFixture();
  it('gets default aggregates', () => {
    expect(generateAggregateFields(organization, [])).toContainEqual({field: 'count()'});
  });

  it('includes fields from eventFields', () => {
    expect(
      generateAggregateFields(organization, [{field: 'not_real_aggregate()'}])
    ).toContainEqual({field: 'not_real_aggregate()'});
  });
});

describe('fieldAlignment()', () => {
  it('works with only field name', () => {
    expect(fieldAlignment('event.type')).toBe('left');

    // Should be right, but we don't have any type data.
    expect(fieldAlignment('transaction.duration')).toBe('left');
  });

  it('works with type parameter', () => {
    expect(fieldAlignment('transaction.duration', 'duration')).toBe('right');
    expect(fieldAlignment('device.battery_level', 'number')).toBe('right');
    expect(fieldAlignment('min(timestamp)', 'date')).toBe('left');
  });

  it('can use table metadata', () => {
    const meta: Record<string, ColumnValueType> = {'transaction.duration': 'duration'};
    expect(fieldAlignment('transaction.duration', 'never', meta)).toBe('right');
    expect(fieldAlignment('transaction.duration', undefined, meta)).toBe('right');

    expect(fieldAlignment('title', undefined, meta)).toBe('left');
  });
});

describe('prettifyParsedFunction', () => {
  it('prettifies typed tag arguments', () => {
    expect(prettifyParsedFunction({name: 'avg', arguments: ['tags[Limit,number]']})).toBe(
      'avg(Limit)'
    );
  });

  it('prettifies typed tag keys inside conditional filter arguments', () => {
    expect(
      prettifyParsedFunction({
        name: 'avg_if',
        arguments: ['`tags[Limit,number]:>5`', 'span.duration'],
        filter: 'tags[Limit,number]:>5',
      })
    ).toBe('avg_if(`Limit:>5`,span.duration)');
  });

  it('does not collapse a filter argument to only the typed tag name', () => {
    expect(
      prettifyParsedFunction({
        name: 'avg_if',
        arguments: ['`tags[Limit,number]:>5`', 'tags[Limit,number]'],
        filter: 'tags[Limit,number]:>5',
      })
    ).toBe('avg_if(`Limit:>5`,Limit)');
  });

  it('prettifies a virtual trace metric aggregate by the virtual metric name', () => {
    expect(
      prettifyParsedFunction({
        name: 'avg',
        arguments: [
          'tags[score.ratio.lcp,percentage]',
          'browser.web_vital.lcp',
          'distribution',
          'millisecond',
        ],
      })
    ).toBe('avg(browser.web_vital.lcp.score)');
  });

  it('prettifies conditional trace metric aggregates by the metric name', () => {
    expect(
      prettifyParsedFunction({
        name: 'avg_if',
        arguments: [
          '`release:1.0`',
          'value',
          'request_duration',
          'distribution',
          'millisecond',
        ],
        filter: 'release:1.0',
      })
    ).toBe('avg_if(`release:1.0`,request_duration)');
    expect(
      prettifyParsedFunction({
        name: 'avg_if',
        arguments: [
          '`release:1.0`',
          'tags[score.ratio.lcp,percentage]',
          'browser.web_vital.lcp',
          'distribution',
          'millisecond',
        ],
        filter: 'release:1.0',
      })
    ).toBe('avg_if(`release:1.0`,browser.web_vital.lcp.score)');
  });
});
