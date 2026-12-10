import {DiscoverSavedQueryFixture} from 'sentry-fixture/discover';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import type {QuerySpeed} from 'sentry/components/querySpeedMenu';
import type {TagCollection} from 'sentry/types/group';
import {FieldKind} from 'sentry/utils/fields';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import * as qs from 'sentry/utils/url/qs';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';

import {Mode} from './contexts/pageParamsContext/mode';
import type {DiscoverSavedQuery, ReadableSavedQuery} from './hooks/useGetSavedQueries';
import {SavedQuery, SavedQueryType} from './hooks/useGetSavedQueries';
import {VisualizeFunction} from './queryParams/visualize';
import {getReadableQueryParamsFromLocation} from './spans/spansQueryParams';
import {
  findSuggestedColumns,
  getFirstSamplingWarning,
  getSamplingWarningReason,
  getSavedQueryTraceItemUrl,
  getYAxisDiscoverSavedQuery,
  isSamplingSensitiveAggregate,
  prettifyAggregation,
  removeHiddenKeys,
  shouldWarnSamplingSensitive,
  viewSamplesTarget,
} from './utils';

describe('viewSamplesTarget', () => {
  const project = ProjectFixture();
  const projects = [project];
  const visualize = new VisualizeFunction('count(span.duration)');
  const sort = {field: 'count(span.duration)', kind: 'desc' as const};

  it('simple drill down with no group bys', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: [],
      visualizes: [visualize],
      sorts: [sort],
      row: {},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '',
        sort: ['-span.duration'],
      },
    });
  });

  it('does not add a filter for an empty group by', () => {
    const location = LocationFixture({
      query: {
        aggregateField: [
          JSON.stringify({groupBy: ''}),
          JSON.stringify({yAxes: ['count(span.duration)']}),
        ],
        aggregateSort: '-count(span.duration)',
        groupBy: '',
        visualize: JSON.stringify({yAxes: ['count(span.duration)']}),
      },
    });
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: [''],
      visualizes: [visualize],
      sorts: [sort],
      row: {},
      projects,
    });

    expect(target.query.aggregateField).toEqual(location.query.aggregateField);
    expect(target.query.aggregateSort).toBe('-count(span.duration)');
    expect(target.query.groupBy).toBe('');
    expect(target.query.visualize).toBe(location.query.visualize);
    expect(target.query.query).toBe('');
  });

  it('simple drill down with single group by', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['bar'],
      visualizes: [visualize],
      sorts: [sort],
      row: {bar: 'bar', 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'bar:bar',
        sort: ['-span.duration'],
      },
    });
  });

  it('simple drill down with multiple group bys', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['bar', 'baz'],
      visualizes: [visualize],
      sorts: [sort],
      row: {bar: 'bar', baz: 'baz', 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'bar:bar baz:baz',
        sort: ['-span.duration'],
      },
    });
  });

  it('simple drill down with on environment', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['environment'],
      visualizes: [visualize],
      sorts: [sort],
      row: {environment: 'prod', 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '',
        environment: 'prod',
        sort: ['-span.duration'],
      },
    });
  });

  it('simple drill down with on project id', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['project.id'],
      visualizes: [visualize],
      sorts: [sort],
      row: {'project.id': 1, 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '',
        project: '1',
        sort: ['-span.duration'],
      },
    });
  });

  it('simple drill down with on project slug', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['project'],
      visualizes: [visualize],
      sorts: [sort],
      row: {project: project.slug, 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '',
        project: String(project.id),
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down with boolean group by value', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['tags[api_token_is_sentry_app,boolean]'],
      visualizes: [visualize],
      sorts: [sort],
      row: {'tags[api_token_is_sentry_app,boolean]': false, 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'tags[api_token_is_sentry_app,boolean]:false',
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down with numeric group by value', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['org_id'],
      visualizes: [visualize],
      sorts: [sort],
      row: {org_id: 123, 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'org_id:123',
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down replaces existing filter for the same key', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: 'bar:old_value',
      fields: ['foo'],
      groupBys: ['bar'],
      visualizes: [visualize],
      sorts: [sort],
      row: {bar: 'new_value', 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'bar:new_value',
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down preserves existing filters for different keys', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: 'existing_key:existing_value',
      fields: ['foo'],
      groupBys: ['bar'],
      visualizes: [visualize],
      sorts: [sort],
      row: {bar: 'bar', 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'existing_key:existing_value bar:bar',
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down with no value group by uses !has filter', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['user.id'],
      visualizes: [visualize],
      sorts: [sort],
      row: {'user.id': undefined, 'count(span.duration)': 10},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '!has:user.id',
        sort: ['-span.duration'],
      },
    });
  });

  it('clears table param so it lands on span samples tab', () => {
    const location = LocationFixture({query: {table: 'attribute_breakdowns'}});
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: ['bar'],
      visualizes: [visualize],
      sorts: [sort],
      row: {bar: 'bar_value', 'count(span.duration)': 10},
      projects,
    });
    expect(target.query.table).toBeUndefined();
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: 'bar:bar_value',
        sort: ['-span.duration'],
      },
    });
  });

  it('drill down on a conditional aggregate ignores the filter argument', () => {
    const location = LocationFixture();
    const target = viewSamplesTarget({
      location,
      query: '',
      fields: ['foo'],
      groupBys: [],
      visualizes: [new VisualizeFunction('count_if(`span.op:db`,span.duration)')],
      sorts: [{field: 'count_if(`span.op:db`,span.duration)', kind: 'desc' as const}],
      row: {},
      projects,
    });
    expect(target).toMatchObject({
      query: {
        field: ['foo', 'span.duration'],
        mode: 'samples',
        query: '',
        sort: ['-span.duration'],
      },
    });
  });
});

describe('findSuggestedColumns', () => {
  it.each([
    {cols: [], oldQuery: '', newQuery: ''},
    {cols: [], oldQuery: '', newQuery: 'key:value'},
    {cols: ['key'], oldQuery: 'key:value1', newQuery: 'key:[value1,value2]'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:[value1,value2]'},
    {cols: ['key'], oldQuery: '', newQuery: '!key:value'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:*'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:v*'},
    {cols: [], oldQuery: '', newQuery: 'key:\\*'},
    {cols: [], oldQuery: '', newQuery: 'key:v\\*'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:\\\\*'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:v\\\\*'},
    {cols: [], oldQuery: '', newQuery: 'key:\\\\\\*'},
    {cols: [], oldQuery: '', newQuery: 'key:v\\\\\\*'},
    {cols: ['key'], oldQuery: '', newQuery: 'has:key'},
    {cols: [], oldQuery: 'key:value', newQuery: 'has:key'},
    {cols: [], oldQuery: '', newQuery: 'key:value has:key'},
    {cols: ['key'], oldQuery: '', newQuery: 'key:[value1,value2] has:key'},
    {cols: [], oldQuery: '', newQuery: '!has:a'},
    {cols: ['num'], oldQuery: '', newQuery: 'num:>0'},
    {cols: [], oldQuery: '', newQuery: 'foo:[a,b]'},
    {cols: [], oldQuery: '', newQuery: 'count():>0'},
    {cols: [], oldQuery: '', newQuery: 'boolean:true'},
  ])(
    'should inject $cols when changing from `$oldQuery` to `$newQuery`',
    ({cols, oldQuery, newQuery}) => {
      const oldSearch = new MutableSearch(oldQuery);
      const newSearch = new MutableSearch(newQuery);
      const suggestion = findSuggestedColumns(newSearch, oldSearch, {
        booleanAttributes: {boolean: {key: 'boolean', name: 'boolean'}},
        numberAttributes: {num: {key: 'num', name: 'num'}},
        stringAttributes: {key: {key: 'key', name: 'key'}},
      });
      expect(new Set(suggestion)).toEqual(new Set(cols));
    }
  );
});

describe('removeHiddenKeys', () => {
  it('removes keys that match the hidden list', () => {
    const tags: TagCollection = {
      'log.field': {key: 'log.field', name: 'log.field', kind: FieldKind.TAG},
      project_id: {key: 'project_id', name: 'project_id', kind: FieldKind.TAG},
    };

    expect(removeHiddenKeys(tags, new Set(['project_id']))).toEqual({
      'log.field': {key: 'log.field', name: 'log.field', kind: FieldKind.TAG},
    });
  });

  it('removes explicitly-typed keys by their display name', () => {
    const tags: TagCollection = {
      'log.duration': {
        key: 'log.duration',
        name: 'log.duration',
        kind: FieldKind.MEASUREMENT,
      },
      // Number attributes are keyed by their explicit form but display the
      // base name, which is what the hidden lists contain.
      'tags[project_id,number]': {
        key: 'tags[project_id,number]',
        name: 'project_id',
        kind: FieldKind.MEASUREMENT,
      },
    };

    expect(removeHiddenKeys(tags, new Set(['project_id']))).toEqual({
      'log.duration': {
        key: 'log.duration',
        name: 'log.duration',
        kind: FieldKind.MEASUREMENT,
      },
    });
  });

  it('keeps attributes whose name only partially matches a hidden key', () => {
    const tags: TagCollection = {
      prev_project_id: {
        key: 'prev_project_id',
        name: 'prev_project_id',
        kind: FieldKind.MEASUREMENT,
      },
      'tags[message.parameter.project_id,number]': {
        key: 'tags[message.parameter.project_id,number]',
        name: 'message.parameter.project_id',
        kind: FieldKind.MEASUREMENT,
      },
    };

    expect(removeHiddenKeys(tags, new Set(['project_id']))).toEqual(tags);
  });

  it('keeps user-sent attributes whose name collides with a hidden key', () => {
    const tags: TagCollection = {
      'organization.id': {
        key: 'organization.id',
        name: 'organization.id',
        kind: FieldKind.TAG,
        attributeSource: 'user',
      },
    };

    expect(removeHiddenKeys(tags, new Set(['organization.id']))).toEqual(tags);
  });

  it('still hides Sentry-sourced attributes that match a hidden key', () => {
    const tags: TagCollection = {
      'organization.id': {
        key: 'organization.id',
        name: 'organization.id',
        kind: FieldKind.TAG,
        attributeSource: 'sentry',
      },
    };

    expect(removeHiddenKeys(tags, new Set(['organization.id']))).toEqual({});
  });
});

function seriesWithSampleRates(sampleRates: Array<number | null>): TimeSeries[] {
  return [
    TimeSeriesFixture({
      values: sampleRates.map((sampleRate, index) => ({
        value: 1,
        timestamp: 1729796400000 + index,
        sampleRate,
      })),
    }),
  ];
}

describe('isSamplingSensitiveAggregate', () => {
  it.each([
    'count_unique(user)',
    'min(span.duration)',
    'max(span.duration)',
    'count_unique_if(`span.op:db`,user)',
    'max_if(`span.op:db`,span.duration)',
  ])('returns true for sampling-sensitive aggregate %s', aggregate => {
    expect(isSamplingSensitiveAggregate(aggregate)).toBe(true);
  });

  it.each([
    'count()',
    'avg(span.duration)',
    'p50(span.duration)',
    'failure_count()',
    'failure_rate()',
    'count_if(`span.op:db`,span.duration)',
  ])('returns false for non-sensitive aggregate %s', aggregate => {
    expect(isSamplingSensitiveAggregate(aggregate)).toBe(false);
  });
});

describe('shouldWarnSamplingSensitive', () => {
  it('returns true when there is a sensitive aggregate and the average sample rate is below the threshold', () => {
    expect(
      shouldWarnSamplingSensitive(
        'count_unique(user)',
        seriesWithSampleRates([0.05, 0.05])
      )
    ).toBe(true);
  });

  it('returns false when the average sample rate is at or above the threshold', () => {
    expect(
      shouldWarnSamplingSensitive('count_unique(user)', seriesWithSampleRates([1, 1]))
    ).toBe(false);
  });

  it('returns false when there is no sample rate data', () => {
    expect(
      shouldWarnSamplingSensitive(
        'count_unique(user)',
        seriesWithSampleRates([null, null])
      )
    ).toBe(false);
  });

  it('returns false for a non-sensitive aggregate even with a low sample rate', () => {
    expect(
      shouldWarnSamplingSensitive('count()', seriesWithSampleRates([0.05, 0.05]))
    ).toBe(false);
  });
});

describe('getSamplingWarningReason', () => {
  it('returns null for a non-sensitive aggregate even when partially scanned', () => {
    expect(
      getSamplingWarningReason('count()', seriesWithSampleRates([0.05, 0.05]), 'partial')
    ).toBeNull();
  });

  it('returns partialData when sensitive and partially scanned, regardless of sample rate', () => {
    expect(
      getSamplingWarningReason(
        'count_unique(user)',
        seriesWithSampleRates([1, 1]),
        'partial'
      )
    ).toBe('partialData');
  });

  it('returns lowSampleRate when sensitive, fully scanned, and below the threshold', () => {
    expect(
      getSamplingWarningReason(
        'count_unique(user)',
        seriesWithSampleRates([0.05, 0.05]),
        'full'
      )
    ).toBe('lowSampleRate');
  });

  it('returns null when sensitive, fully scanned, and the sample rate is high', () => {
    expect(
      getSamplingWarningReason(
        'count_unique(user)',
        seriesWithSampleRates([1, 1]),
        'full'
      )
    ).toBeNull();
  });

  it('returns null when sensitive, fully scanned, and there is no sample rate data', () => {
    expect(
      getSamplingWarningReason(
        'count_unique(user)',
        seriesWithSampleRates([null, null]),
        'full'
      )
    ).toBeNull();
  });

  it('returns null when partially scanned but the series has no plotted data', () => {
    expect(getSamplingWarningReason('count_unique(user)', [], 'partial')).toBeNull();
  });

  it('returns null when the series only contains empty timeseries', () => {
    expect(
      getSamplingWarningReason('count_unique(user)', seriesWithSampleRates([]), 'partial')
    ).toBeNull();
  });
});

describe('getFirstSamplingWarning', () => {
  it('returns the first sampling-sensitive yAxis that has a warning', () => {
    expect(
      getFirstSamplingWarning(
        ['avg(span.duration)', 'max(span.duration)', 'count_unique(user)'],
        {
          'avg(span.duration)': seriesWithSampleRates([0.05]),
          'max(span.duration)': seriesWithSampleRates([0.05]),
          'count_unique(user)': seriesWithSampleRates([0.05]),
        },
        'full'
      )
    ).toEqual({yAxis: 'max(span.duration)', reason: 'lowSampleRate'});
  });

  it('skips sensitive yAxes without plotted data', () => {
    expect(
      getFirstSamplingWarning(
        ['min(span.duration)', 'count_unique(user)'],
        {'count_unique(user)': seriesWithSampleRates([1])},
        'partial'
      )
    ).toEqual({yAxis: 'count_unique(user)', reason: 'partialData'});
  });

  it('returns null when no yAxis has a warning', () => {
    expect(
      getFirstSamplingWarning(
        ['avg(span.duration)', 'max(span.duration)'],
        {
          'avg(span.duration)': seriesWithSampleRates([0.05]),
          'max(span.duration)': seriesWithSampleRates([1]),
        },
        'full'
      )
    ).toBeNull();
  });
});

describe('prettifyAggregation', () => {
  it('prettifies typed tag keys inside conditional filters', () => {
    expect(prettifyAggregation('avg_if(`tags[Limit,number]:>5`,span.duration)')).toBe(
      'avg_if(`Limit:>5`,span.duration)'
    );
  });

  it('prettifies typed tag keys in equation conditionals used as chart titles', () => {
    expect(
      prettifyAggregation(
        'equation|avg_if(`tags[Limit,number]:>5`,span.duration) / p95(span.duration)'
      )
    ).toBe(' avg_if(`Limit:>5`,span.duration)  /  p95(span.duration) ');
  });
});

describe('getYAxisDiscoverSavedQuery', () => {
  it('falls back to the default y-axis when the query has none saved', () => {
    const savedQuery: DiscoverSavedQuery = {
      ...DiscoverSavedQueryFixture({fields: ['title', 'project']}),
      queryType: SavedQueryType.DISCOVER,
    };

    expect(getYAxisDiscoverSavedQuery(savedQuery)).toEqual([{yAxes: ['count()']}]);
  });

  it('falls back to the first graphable aggregate in fields over count()', () => {
    const savedQuery: DiscoverSavedQuery = {
      ...DiscoverSavedQueryFixture({fields: ['release', 'count_unique(release)']}),
      queryType: SavedQueryType.DISCOVER,
    };

    expect(getYAxisDiscoverSavedQuery(savedQuery)).toEqual([
      {yAxes: ['count_unique(release)']},
    ]);
  });
});

describe('getSavedQueryTraceItemUrl', () => {
  const organization = OrganizationFixture();

  const readableQuery = {
    mode: Mode.SAMPLES,
    query: 'span.op:DB',
    fields: ['id', 'timestamp'],
    orderby: '-timestamp',
    aggregateField: [{yAxes: ['count(span.duration)']}],
  };

  function makeSavedQuery(
    dataset: ReadableSavedQuery['dataset'],
    query: ReadableSavedQuery['query'],
    queryPriority?: QuerySpeed
  ) {
    return new SavedQuery({
      id: 1,
      interval: '5m',
      name: 'test query',
      projects: [],
      dataset,
      dateAdded: '2025-01-01T00:00:00.000000Z',
      dateUpdated: '2025-01-01T00:00:00.000000Z',
      lastVisited: '2025-01-01T00:00:00.000000Z',
      starred: false,
      position: null,
      query,
      queryPriority,
    });
  }

  function parseSavedQueryUrl(savedQuery: SavedQuery) {
    const url = getSavedQueryTraceItemUrl({savedQuery, organization});
    return qs.parse(new URL(url, 'https://sentry.io').search);
  }

  it('puts a saved query priority on the spans url', () => {
    const savedQuery = makeSavedQuery('spans', [readableQuery], 'faster');

    expect(parseSavedQueryUrl(savedQuery).queryPriority).toBe('faster');
  });

  function getCaseInsensitiveParam(savedQuery: SavedQuery) {
    return parseSavedQueryUrl(savedQuery).caseInsensitive;
  }

  it('matches case when a spans query predates the case setting', () => {
    const savedQuery = makeSavedQuery('spans', [readableQuery]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('0');
  });

  it('ignores case when a spans query was saved ignoring case', () => {
    const savedQuery = makeSavedQuery('spans', [
      {...readableQuery, caseInsensitive: true},
    ]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('1');
  });

  it('matches case when a logs query was saved matching case', () => {
    const savedQuery = makeSavedQuery('logs', [
      {...readableQuery, query: 'message:Deleted', caseInsensitive: false},
    ]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('0');
  });

  it('ignores case when a logs query was saved ignoring case', () => {
    const savedQuery = makeSavedQuery('logs', [
      {...readableQuery, query: 'message:Deleted', caseInsensitive: true},
    ]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('1');
  });

  function getAggregateFieldParams(savedQuery: SavedQuery) {
    const {aggregateField} = parseSavedQueryUrl(savedQuery);
    return (aggregateField as string[]).map(field => JSON.parse(field));
  }

  it('opens compare queries in Explore with a filtered chart per query when their filters differ', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{yAxes: ['p95(span.duration)'], chartType: 0}],
      },
    ]);

    const url = getSavedQueryTraceItemUrl({savedQuery, organization});
    const params = parseSavedQueryUrl(savedQuery);

    expect(url).toMatch(/^\/organizations\/org-slug\/explore\/traces\/\?/);
    expect(params.query).toBe('');
    expect(params.mode).toBe(Mode.SAMPLES);
    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {yAxes: ['count_if(`span.op:DB`,span.duration)']},
      {yAxes: ['p95_if(`span.op:http`,span.duration)'], chartType: 0},
    ]);
  });

  it('keeps the page filter unconditional when every compare query shares it', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, aggregateField: [{yAxes: ['p95(span.duration)']}]},
    ]);

    const params = parseSavedQueryUrl(savedQuery);

    expect(params.query).toBe('span.op:DB');
    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {yAxes: ['count(span.duration)']},
      {yAxes: ['p95(span.duration)']},
    ]);
  });

  it('merges a conditional aggregate filter into its chart filter when a compare query saved one', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {
        ...readableQuery,
        query: '',
        aggregateField: [{yAxes: ['avg_if(`span.op:http`,span.duration)']}],
      },
    ]);

    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {yAxes: ['count_if(`span.op:DB`,span.duration)']},
      {yAxes: ['avg_if(`span.op:http`,span.duration)']},
    ]);
  });

  it('plots the default aggregate when a compare query saved none', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, query: 'span.op:http', aggregateField: []},
    ]);

    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {yAxes: ['count_if(`span.op:DB`,span.duration)']},
      {yAxes: ['count_if(`span.op:http`,span.duration)']},
    ]);
  });

  it('groups by every compare query group by when any compare query is grouped', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        aggregateField: [
          {groupBy: 'span.op'},
          {groupBy: 'transaction'},
          ...readableQuery.aggregateField,
        ],
      },
    ]);

    const params = parseSavedQueryUrl(savedQuery);

    expect(params.mode).toBe(Mode.AGGREGATE);
    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {groupBy: 'span.op'},
      {groupBy: 'transaction'},
      {yAxes: ['count(span.duration)']},
      {yAxes: ['count(span.duration)']},
    ]);
  });

  it('sorts grouped compare query charts by each chart descending when their filters differ', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: '-max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        orderby: 'max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-max_if(`span.op:DB`,span.duration)',
      '-max_if(`span.op:http`,span.duration)',
    ]);
  });

  it('keeps an ascending grouped compare query sort when the charts share their filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: 'max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
      {
        ...readableQuery,
        orderby: 'max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toBe('max(span.duration)');
  });

  it('ranks a grouped compare query chart by its first aggregate when it was saved sorting by a sample field', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count_if(`span.op:DB`,span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('ranks a grouped compare query chart by its aggregate when it was saved sorting by its group by and the charts filter differently', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: 'span.op',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        orderby: 'span.op',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count_if(`span.op:DB`,span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('keeps a grouped compare query sort on its group by when the charts share their filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: 'span.op',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        orderby: 'span.op',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toBe('span.op');
  });

  it('ranks an unfiltered grouped compare query chart by its aggregate descending when another chart has a filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        query: '',
        orderby: 'count(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count(span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('ranks an unfiltered grouped compare query chart by its aggregate when it was saved sorting by its group by and another chart has a filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        query: '',
        orderby: 'span.op',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count(span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('sorts grouped compare query charts by each saved sort when the charts share their filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: '-count(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        orderby: '-max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count(span.duration)',
      '-max(span.duration)',
    ]);
  });

  it('sorts grouped compare query charts by their first aggregates when the charts share their filter and were saved sorting by a sample field', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count(span.duration)',
      '-max(span.duration)',
    ]);
  });

  it('ranks grouped compare query charts by their first aggregates when they were saved without a sort', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: '',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        orderby: '',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-count_if(`span.op:DB`,span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('keeps only the first sort on a field when grouped compare query charts sort it both ways', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: 'max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
      {
        ...readableQuery,
        orderby: '-max(span.duration)',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toBe('max(span.duration)');
  });

  it('keeps every grouped compare query chart sort when Explore reads the url', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{groupBy: 'span.op'}, {yAxes: ['max(span.duration)']}],
      },
    ]);
    const url = new URL(
      getSavedQueryTraceItemUrl({savedQuery, organization}),
      'https://sentry.io'
    );

    const queryParams = getReadableQueryParamsFromLocation(
      LocationFixture({pathname: url.pathname, query: qs.parse(url.search)})
    );

    expect(queryParams.aggregateSortBys).toEqual([
      {field: 'max_if(`span.op:DB`,span.duration)', kind: 'desc'},
      {field: 'max_if(`span.op:http`,span.duration)', kind: 'desc'},
    ]);
  });

  it('ranks a grouped compare query chart by the aggregate it was saved sorting by', () => {
    const savedQuery = makeSavedQuery('spans', [
      {
        ...readableQuery,
        orderby: '-max(span.duration)',
        aggregateField: [
          {groupBy: 'span.op'},
          {yAxes: ['count(span.duration)', 'max(span.duration)']},
        ],
      },
      {
        ...readableQuery,
        query: 'span.op:http',
        aggregateField: [{groupBy: 'span.op'}, ...readableQuery.aggregateField],
      },
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toEqual([
      '-max_if(`span.op:DB`,span.duration)',
      '-count_if(`span.op:http`,span.duration)',
    ]);
  });

  it('leaves the aggregate sort off when no compare query is grouped', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, query: 'span.op:http'},
    ]);

    expect(parseSavedQueryUrl(savedQuery).aggregateSort).toBeUndefined();
  });

  it('ignores case when every compare query was saved ignoring case', () => {
    const savedQuery = makeSavedQuery('spans', [
      {...readableQuery, caseInsensitive: true},
      {...readableQuery, caseInsensitive: true},
    ]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('1');
  });

  it('matches case when only some compare queries were saved ignoring case', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, caseInsensitive: true},
    ]);

    expect(getCaseInsensitiveParam(savedQuery)).toBe('0');
  });

  it('puts a saved query priority on the url when opening compare queries in Explore', () => {
    const savedQuery = makeSavedQuery('spans', [readableQuery, readableQuery], 'faster');

    expect(parseSavedQueryUrl(savedQuery).queryPriority).toBe('faster');
  });

  it('opens the compare page when a filter cannot apply to a compare query aggregate', () => {
    const savedQuery = makeSavedQuery(
      'spans',
      [
        readableQuery,
        {...readableQuery, query: 'span.op:http', aggregateField: [{yAxes: ['epm()']}]},
      ],
      'faster'
    );

    const url = getSavedQueryTraceItemUrl({savedQuery, organization});
    const {queries, queryPriority} = parseSavedQueryUrl(savedQuery);

    expect(url).toMatch(/^\/organizations\/org-slug\/explore\/traces\/compare\/\?/);
    expect((queries as string[]).map(query => JSON.parse(query).query)).toEqual([
      'span.op:DB',
      'span.op:http',
    ]);
    expect(queryPriority).toBeUndefined();
  });

  it.each([
    ['an equation', {yAxes: ['equation|count(span.duration) * 2']}, 'span.op:http'],
    ['an aggregate filter', readableQuery.aggregateField[0]!, 'count(span.duration):>10'],
    ['a backtick in the filter', readableQuery.aggregateField[0]!, 'span.op:`http`'],
  ])('opens the compare page when a compare query has %s', (_, visualize, query) => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, query, aggregateField: [visualize]},
    ]);

    const url = getSavedQueryTraceItemUrl({savedQuery, organization});

    expect(url).toMatch(/^\/organizations\/org-slug\/explore\/traces\/compare\/\?/);
  });

  it('opens compare queries in Explore when an aggregate without series filters shares the page filter', () => {
    const savedQuery = makeSavedQuery('spans', [
      readableQuery,
      {...readableQuery, aggregateField: [{yAxes: ['epm()']}]},
    ]);

    const url = getSavedQueryTraceItemUrl({savedQuery, organization});

    expect(url).toMatch(/^\/organizations\/org-slug\/explore\/traces\/\?/);
    expect(getAggregateFieldParams(savedQuery)).toEqual([
      {yAxes: ['count(span.duration)']},
      {yAxes: ['epm()']},
    ]);
  });

  function conversationsSavedQuery(overrides: Partial<ReadableSavedQuery> = {}) {
    return new SavedQuery({
      id: 1,
      name: 'Conversations',
      dataset: 'ai_conversations',
      projects: [1],
      starred: false,
      position: null,
      interval: '',
      lastVisited: '',
      dateAdded: '',
      dateUpdated: '',
      statsPeriod: '24h',
      query: [{fields: [], mode: Mode.SAMPLES, orderby: '', query: ''}],
      ...overrides,
    });
  }

  it('restores the errors only filter for conversations', () => {
    const url = getSavedQueryTraceItemUrl({
      organization,
      savedQuery: conversationsSavedQuery({errorsOnly: true}),
    });
    expect(new URL(url, 'https://sentry.io').searchParams.get('errorsOnly')).toBe('true');
  });

  it('omits the errors only filter when it was not saved', () => {
    const url = getSavedQueryTraceItemUrl({
      organization,
      savedQuery: conversationsSavedQuery(),
    });
    expect(new URL(url, 'https://sentry.io').searchParams.has('errorsOnly')).toBe(false);
  });
});
