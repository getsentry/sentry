import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';

import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  makeEAPError,
  makeEAPOccurrence,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {
  getAttributeFilterSearch,
  getSearchInExploreTarget,
  getTraceAttributesTreeActions,
  getTraceKeyValueActions,
  getTraceIssueSeverityClassName,
  parseJsonWithFix,
  sortAttributes,
  TraceDrawerActionKind,
} from './utils';

describe('sortAttributes', () => {
  const attributes: TraceItemResponseAttribute[] = [
    {name: 'span.op', rawName: 'sentry.op', type: 'str', value: 'http.server'},
    {name: 'middle', type: 'str', value: 'fallback'},
    {name: 'tags[zzz,string]', rawName: 'sentry.custom', type: 'str', value: 'custom'},
    {name: 'span.custom', rawName: 'aaa.custom', type: 'str', value: 'other'},
    {name: 'sentry.fallback', type: 'str', value: 'fallback sentry'},
  ];

  it('prioritizes span aliases by default', () => {
    expect(sortAttributes(attributes).map(attribute => attribute.name)).toEqual([
      'span.custom',
      'span.op',
      'middle',
      'sentry.fallback',
      'tags[zzz,string]',
    ]);
    expect(sortAttributes(attributes)).toEqual(sortAttributes(attributes));
  });

  it('prioritizes sentry raw names and falls back to aliases without mutating the input', () => {
    const original = [...attributes];
    expect(
      sortAttributes(attributes, true).map(
        attribute => attribute.rawName ?? attribute.name
      )
    ).toEqual(['sentry.custom', 'sentry.fallback', 'sentry.op', 'aaa.custom', 'middle']);
    expect(attributes).toEqual(original);
  });
});

describe('getAttributeFilterSearch', () => {
  it('formats an attribute key and value as a search filter', () => {
    expect(getAttributeFilterSearch('http.request.method', 'GET')).toBe(
      'http.request.method:GET'
    );
  });

  it('quotes attribute values that need query escaping', () => {
    expect(getAttributeFilterSearch('span.description', 'GET /api/users')).toBe(
      'span.description:"GET /api/users"'
    );
  });

  it('quotes attribute keys containing colons', () => {
    expect(getAttributeFilterSearch('imaginary.attribute:made_up_key', 'asdf')).toBe(
      '"imaginary.attribute:made_up_key":asdf'
    );
  });

  it('quotes JSON array attribute values as a single literal', () => {
    expect(
      getAttributeFilterSearch(
        'gen_ai.system_instructions',
        '[{"type": "text", "content": "hello"}]'
      )
    ).toBe(
      'gen_ai.system_instructions:"[{\\"type\\": \\"text\\", \\"content\\": \\"hello\\"}]"'
    );
  });
});

const organization = OrganizationFixture({slug: 'org-slug'});
const location = LocationFixture({query: {statsPeriod: '14d'}});

describe('getSearchInExploreTarget', () => {
  it('keeps the trace range and selected filters when searching for an attribute', () => {
    const target = getSearchInExploreTarget(
      organization,
      LocationFixture({
        query: {
          project: ['1', '2'],
          environment: ['test', 'prod'],
          pageStart: '2026-01-01T00:00:00.000',
          pageEnd: '2026-01-02T00:00:00.000',
        },
      }),
      undefined,
      'span.op',
      'http',
      TraceDrawerActionKind.INCLUDE
    );

    expect(target.query).toEqual({
      project: ['1', '2'],
      environment: ['test', 'prod'],
      start: '2026-01-01T00:00:00.000',
      end: '2026-01-02T00:00:00.000',
      query: 'span.op:http',
    });
  });

  it('quotes JSON array values as a single literal in the generated explore query', () => {
    const target = getSearchInExploreTarget(
      organization,
      location,
      '1',
      'gen_ai.system_instructions',
      '[{"type": "text", "content": "hello"}]',
      TraceDrawerActionKind.INCLUDE
    );

    expect(target.query.query).toBe(
      'gen_ai.system_instructions:"[{\\"type\\": \\"text\\", \\"content\\": \\"hello\\"}]"'
    );
  });

  it('escapes already escaped quotes in JSON string values for the query layer', () => {
    const target = getSearchInExploreTarget(
      organization,
      location,
      '1',
      'gen_ai.system_instructions',
      '[{"type": "text", "content": "say \\"backend\\""}]',
      TraceDrawerActionKind.INCLUDE
    );

    expect(target.query.query).toBe(
      'gen_ai.system_instructions:"[{\\"type\\": \\"text\\", \\"content\\": \\"say \\\\"backend\\\\"\\"}]"'
    );
  });

  it('quotes values that are already wrapped in quotes as a single literal', () => {
    const target = getSearchInExploreTarget(
      organization,
      location,
      '1',
      'span.description',
      '"hello"',
      TraceDrawerActionKind.INCLUDE
    );

    expect(target.query.query).toBe('span.description:"\\"hello\\""');
  });

  it('handles null values', () => {
    const target = getSearchInExploreTarget(
      organization,
      location,
      '1',
      'app.device',
      null,
      TraceDrawerActionKind.INCLUDE
    );

    expect(target.query.query).toBe('app.device:""');
  });

  it('quotes negated attribute keys containing colons', () => {
    const target = getSearchInExploreTarget(
      organization,
      location,
      '1',
      'imaginary.attribute:made_up_key',
      'asdf',
      TraceDrawerActionKind.EXCLUDE
    );

    expect(target.query.query).toBe('!"imaginary.attribute:made_up_key":asdf');
  });
});

describe('getTraceAttributesTreeActions', () => {
  beforeEach(() => {
    Object.assign(navigator, {clipboard: {writeText: jest.fn().mockResolvedValue('')}});
  });

  it('copies the attribute as a formatted filter', () => {
    const actions = getTraceAttributesTreeActions({
      location: LocationFixture(),
      organization: OrganizationFixture({features: []}),
    })({
      subtree: new Map(),
      value: 'GET /api/users',
      original: {
        attribute_key: 'description',
        attribute_value: 'GET /api/users',
        original_attribute_key: 'span.description',
        type: 'str',
      },
    });

    expect(actions).toHaveLength(1);
    expect(actions[0]?.label).toBe('Copy attribute for filter');

    actions[0]?.onAction?.();

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
      'span.description:"GET /api/users"'
    );
  });
});

describe('getTraceKeyValueActions', () => {
  it('adds a copy-filter action for attribute values', () => {
    const actions = getTraceKeyValueActions({
      location: LocationFixture(),
      organization: OrganizationFixture({features: []}),
      rowKey: 'span.description',
      rowValue: 'GET /api/users',
    });

    expect(actions).toHaveLength(1);
    expect(actions[0]?.label).toBe('Copy attribute for filter');
  });
});

describe('parseJsonWithFix', () => {
  it('parses valid JSON without fixing', () => {
    const data = '{"name":"test","value":123}';
    const result = parseJsonWithFix(data);

    expect(result.fixedInvalidJson).toBe(false);
    expect(result.parsed).toEqual({name: 'test', value: 123});
  });

  it('fixes JSON truncated due to size limits mid-string', () => {
    const data = '{"message":"This is a very long message that got cut off du';
    const result = parseJsonWithFix(data);

    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toEqual({
      message: 'This is a very long message that got cut off du~~',
    });
  });

  it('fixes JSON truncated due to size limits mid-array', () => {
    const data = '{"items":["item1","item2","item3","this is a very long ite';
    const result = parseJsonWithFix(data);

    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toEqual({
      items: ['item1', 'item2', 'item3', 'this is a very long ite~~'],
    });
  });

  it('fixes truncations with ... marker', () => {
    const data =
      '[{"role":"user","content":"What is the capital?"},{"role":"assistant","content":"Paris is the capital of France. With an estimated population of 2,102,650 residents as of 1 January 2023...';
    const result = parseJsonWithFix(data);

    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toEqual([
      {role: 'user', content: 'What is the capital?'},
      {
        role: 'assistant',
        content:
          'Paris is the capital of France. With an estimated population of 2,102,650 residents as of 1 January 2023...~~',
      },
    ]);
  });

  it('handles JSON with [Filtered] from PII data scrubbing without throwing', () => {
    const data = '[Filtered]';
    const result = parseJsonWithFix(data);
    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toBeNull();
  });

  it('handles JSON array containing [Filtered] values without throwing', () => {
    const data = '[{"role":"user","content":[Filtered]}]';
    const result = parseJsonWithFix(data);
    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toBeNull();
  });

  it('parses valid JSON that contains "[Filtered]" as a quoted string value', () => {
    const data = '[{"role":"user","content":"The [Filtered] tag was applied"}]';
    const result = parseJsonWithFix(data);
    expect(result.fixedInvalidJson).toBe(false);
    expect(result.parsed).toEqual([
      {role: 'user', content: 'The [Filtered] tag was applied'},
    ]);
  });

  it('handles JSON with bad escape sequences without throwing', () => {
    const data = '{"message":"bad escape \\p sequence"}';
    const result = parseJsonWithFix(data);
    expect(result.fixedInvalidJson).toBe(true);
    expect(result.parsed).toBeNull();
  });
});

describe('getTraceIssueSeverityClassName', () => {
  it('returns the level for error event_type', () => {
    const issue = makeEAPError({level: 'warning'});
    expect(getTraceIssueSeverityClassName(issue)).toBe('warning');
  });

  it('returns occurrence for non-error issues with non-error/fatal levels', () => {
    const issue = makeEAPOccurrence({level: 'warning'});
    expect(getTraceIssueSeverityClassName(issue)).toBe('occurrence');
  });

  it('treats undefined event_type as non-error (warning -> occurrence)', () => {
    const issue = {level: 'warning', event_type: undefined} as TraceTree.TraceIssue;
    expect(getTraceIssueSeverityClassName(issue)).toBe('occurrence');
  });

  it('treats undefined event_type as non-error (error -> error)', () => {
    const issue = {level: 'error', event_type: undefined} as TraceTree.TraceIssue;
    expect(getTraceIssueSeverityClassName(issue)).toBe('error');
  });

  it('returns fatal for occurrence issues with fatal level', () => {
    const issue = makeEAPOccurrence({level: 'fatal'});
    expect(getTraceIssueSeverityClassName(issue)).toBe('fatal');
  });

  it('returns occurrence for occurrence issues with info level', () => {
    const issue = makeEAPOccurrence({level: 'info'});
    expect(getTraceIssueSeverityClassName(issue)).toBe('occurrence');
  });
});
