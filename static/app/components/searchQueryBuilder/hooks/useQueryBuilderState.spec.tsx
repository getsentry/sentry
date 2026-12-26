import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import type {FocusOverride} from 'sentry/components/searchQueryBuilder/types';
import {parseQueryBuilderValue} from 'sentry/components/searchQueryBuilder/utils';
import {
  TermOperator,
  Token,
  WildcardOperators,
  type ParseResult,
} from 'sentry/components/searchSyntax/parser';
import {FieldKind, FieldValueType, type FieldDefinition} from 'sentry/utils/fields';

import {
  modifyFilterOperatorQuery,
  modifyFilterValue,
  multiSelectTokenValue,
  replaceFreeTextTokens,
  useQueryBuilderState,
} from './useQueryBuilderState';

function getFirstFilterToken(
  query: string,
  getFieldDefinition: Parameters<typeof parseQueryBuilderValue>[1] = () => null,
  options?: Parameters<typeof parseQueryBuilderValue>[2]
) {
  const parsed = parseQueryBuilderValue(query, getFieldDefinition, options);
  const token = parsed?.find(t => t.type === Token.FILTER);
  if (!token) {
    throw new Error(`No filter token found in query: ${query}`);
  }
  return token;
}

describe('replaceFreeTextTokens', () => {
  describe('when there are free text tokens', () => {
    type TestCase = {
      description: string;
      expected: {focusOverride: FocusOverride | undefined; query: string | undefined};
      input: {currentQuery: string; rawSearchReplacement: string[]};
    };

    const testCases: TestCase[] = [
      {
        description: 'when there are no tokens',
        input: {rawSearchReplacement: ['span.description'], currentQuery: ''},
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when the replace raw search keys is empty',
        input: {rawSearchReplacement: [], currentQuery: ''},
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when the replace raw search keys is an empty string',
        input: {rawSearchReplacement: [''], currentQuery: ''},
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when there is no raw search replacement',
        input: {
          rawSearchReplacement: [],
          currentQuery: `browser.name:${WildcardOperators.CONTAINS}"firefox"`,
        },
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when there are no free text tokens',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: `browser.name:${WildcardOperators.CONTAINS}"firefox"`,
        },
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when there only valid action tokens',
        input: {rawSearchReplacement: ['span.description'], currentQuery: 'span.op:eq'},
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when there only space free text tokens in the action',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: 'span.op:eq    ',
        },
        expected: {query: undefined, focusOverride: undefined},
      },
      {
        description: 'when there is one free text token',
        input: {rawSearchReplacement: ['span.description'], currentQuery: 'test'},
        expected: {
          query: `span.description:${WildcardOperators.CONTAINS}test`,
          focusOverride: {itemKey: 'freeText:1'},
        },
      },
      {
        description: 'when there is one free text token that has a space',
        input: {rawSearchReplacement: ['span.description'], currentQuery: 'test test'},
        expected: {
          query: 'span.description:"*test*test*"',
          focusOverride: {itemKey: 'freeText:1'},
        },
      },
      {
        description: 'when there is already a token present',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: 'span.op:eq test',
        },
        expected: {
          query: `span.op:eq span.description:${WildcardOperators.CONTAINS}test`,
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
      {
        description: 'when there is already a replace token present',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: `span.description:${WildcardOperators.CONTAINS}test test2`,
        },
        expected: {
          query: `span.description:${WildcardOperators.CONTAINS}test span.description:${WildcardOperators.CONTAINS}test2`,
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
      {
        description: 'when there is already a replace token present with a space',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: `span.description:${WildcardOperators.CONTAINS}test other value`,
        },
        expected: {
          query: `span.description:${WildcardOperators.CONTAINS}test span.description:"*other*value*"`,
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
      {
        description:
          'when there is already a replace token present with a different operator',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: 'span.description:test other value',
        },
        expected: {
          query: 'span.description:test span.description:"*other*value*"',
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
      {
        description: 'when the value contains an asterisks, it sets to is',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: 'span.description:test te*st',
        },
        expected: {
          query: 'span.description:test span.description:te*st',
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
      {
        description: 'when the value contains a space and asterisks, it sets to is',
        input: {rawSearchReplacement: ['span.description'], currentQuery: 'te*st test'},
        expected: {
          query: 'span.description:"te*st test"',
          focusOverride: {itemKey: 'freeText:1'},
        },
      },
      {
        description:
          'when the value contains multiple spaces, it removes them and will replace them with a single space, and apply fuzzy matching',
        input: {rawSearchReplacement: ['span.description'], currentQuery: 'test  test'},
        expected: {
          query: 'span.description:"*test*test*"',
          focusOverride: {itemKey: 'freeText:1'},
        },
      },
      {
        description: 'when the value is an aggregate filter token, it ignores it',
        input: {
          rawSearchReplacement: ['span.description'],
          currentQuery: 'p75(span.duration):>300ms test',
        },
        expected: {
          query: `p75(span.duration):>300ms span.description:${WildcardOperators.CONTAINS}test`,
          focusOverride: {itemKey: 'freeText:2'},
        },
      },
    ];

    it.each(testCases)('$description', ({input, expected}) => {
      const result = replaceFreeTextTokens(
        input.currentQuery,
        (query: string) =>
          parseQueryBuilderValue(
            query,
            (key: string) => {
              if (key === 'span.duration') {
                return {
                  desc: 'The total time taken by the span',
                  kind: 'metric',
                  valueType: 'duration',
                } as FieldDefinition;
              }
              return null;
            },
            {
              disallowUnsupportedFilters: true,
              filterKeys: {
                'span.duration': {
                  key: 'span.duration',
                  name: 'span.duration',
                  kind: FieldKind.MEASUREMENT,
                },
              },
            }
          ),
        input.rawSearchReplacement,
        'test'
      );

      expect(result?.newQuery).toBe(expected.query);
      expect(result?.focusOverride).toStrictEqual(expected.focusOverride);
    });
  });
});

describe('multiSelectTokenValue', () => {
  const filterKeys = {
    'browser.name': {key: 'browser.name', name: 'browser.name', kind: FieldKind.FIELD},
    release: {key: 'release', name: 'release', kind: FieldKind.FIELD},
  };

  function runToggle(query: string, value: string) {
    const token = getFirstFilterToken(query, () => null, {filterKeys});

    const state = {
      query,
      committedQuery: query,
      committedQueryFromInitialQuery: false,
      focusOverride: null,
      clearAskSeerFeedback: false,
    };
    return multiSelectTokenValue(state, {type: 'TOGGLE_FILTER_VALUE', token, value});
  }

  it('removes a manually-typed wildcard value when toggled off with its escaped form (list)', () => {
    // User typed `browser.name:[test*,foo]` (wildcard). Suggestion checkbox
    // dispatches the escaped `test\*` to toggle off.
    const result = runToggle('browser.name:[test*,foo]', 'test\\*');
    expect(result.query).toBe('browser.name:foo');
  });

  it('removes a manually-typed wildcard single value when toggled off with its escaped form', () => {
    const result = runToggle('browser.name:test*', 'test\\*');
    expect(result.query).toBe('browser.name:""');
  });

  it('appends a new value that does not match the existing raw value', () => {
    const result = runToggle('browser.name:[test*,foo]', 'bar');
    expect(result.query).toBe('browser.name:[test*,foo,bar]');
  });

  it('removes an already-escaped list value when toggled off with the same escaped form', () => {
    const result = runToggle('browser.name:[test\\*,foo]', 'test\\*');
    expect(result.query).toBe('browser.name:foo');
  });

  it('removes an existing release value from a list when toggled off', () => {
    const result = runToggle('release:[1.0.0,2.0.0]', '1.0.0');
    expect(result.query).toBe('release:2.0.0');
  });

  it('removes a quoted release value when toggled off with its escaped form', () => {
    const result = runToggle('release:["1.0.0+build 1",2.0.0]', '"1.0.0+build 1"');
    expect(result.query).toBe('release:2.0.0');
  });

  it.each([
    ['release:["org/repo@1.0.0",2.0.0]', 'org/repo@1.0.0'],
    ['release:["1.0.0+build 1",2.0.0]', '"1.0.0+build 1"'],
    ['release:["1.0.0 (build 1)",2.0.0]', '"1.0.0 (build 1)"'],
    ['release:["1.0.0,build1",2.0.0]', '"1.0.0,build1"'],
    ['release:[1.0.0\\*,2.0.0]', '1.0.0\\*'],
  ])('removes special-character value %s', (query, value) => {
    const result = runToggle(query, value);
    expect(result.query).toBe('release:2.0.0');
  });

  it('keeps repeated checkbox clicks from duplicating equivalent quoted values', () => {
    const firstToggle = runToggle('release:2.0.0', '"1.0.0+build 1"');
    expect(firstToggle.query).toBe('release:[2.0.0,"1.0.0+build 1"]');

    const secondToggle = runToggle(firstToggle.query, '"1.0.0+build 1"');
    expect(secondToggle.query).toBe('release:2.0.0');

    const thirdToggle = runToggle(secondToggle.query, '"1.0.0+build 1"');
    expect(thirdToggle.query).toBe('release:[2.0.0,"1.0.0+build 1"]');
  });
});

describe('typed filter keys containing colons', () => {
  const filterKey = 'imaginary.attribute:made_up_key';
  const fieldDefinition: FieldDefinition = {
    kind: FieldKind.FIELD,
    valueType: FieldValueType.STRING,
  };
  const filterKeys = {
    [filterKey]: {key: filterKey, name: filterKey, kind: FieldKind.TAG},
  };

  it('preserves quoted key syntax when updating a value', () => {
    const query = `"${filterKey}":foo`;

    expect(
      modifyFilterValue(
        query,
        getFirstFilterToken(query, () => fieldDefinition, {filterKeys}),
        'bar'
      )
    ).toBe(`"${filterKey}":bar`);
  });

  it('preserves quoted key syntax when updating an operator', () => {
    const query = `"${filterKey}":foo`;

    expect(
      modifyFilterOperatorQuery(
        query,
        getFirstFilterToken(query, () => fieldDefinition, {filterKeys}),
        TermOperator.NOT_EQUAL
      )
    ).toBe(`!"${filterKey}":foo`);
  });

  it('preserves quoted key syntax when toggling a multi-select value', () => {
    const query = `"${filterKey}":foo`;
    const state = {
      query,
      committedQuery: query,
      committedQueryFromInitialQuery: false,
      focusOverride: null,
      clearAskSeerFeedback: false,
    };

    expect(
      multiSelectTokenValue(state, {
        type: 'TOGGLE_FILTER_VALUE',
        token: getFirstFilterToken(query, () => fieldDefinition, {filterKeys}),
        value: 'bar',
      }).query
    ).toBe(`"${filterKey}":[foo,bar]`);
  });
});

describe('array membership filters', () => {
  it('negates an array membership filter instead of emitting an operator sentinel', () => {
    const query = 'csv_headers[*]:foo';

    expect(
      modifyFilterOperatorQuery(query, getFirstFilterToken(query), TermOperator.NOT_EQUAL)
    ).toBe('!csv_headers[*]:foo');
  });

  it('un-negates an array membership filter back to includes', () => {
    const query = '!csv_headers[*]:foo';

    expect(
      modifyFilterOperatorQuery(query, getFirstFilterToken(query), TermOperator.DEFAULT)
    ).toBe('csv_headers[*]:foo');
  });
});

describe('regex filters', () => {
  const getRegexFilterToken = (query: string) =>
    getFirstFilterToken(query, () => null, {filterKeys: {}, allowRegexOperators: true});

  it('wraps the value in slashes when switching to matches regex', () => {
    const query = 'message:"GET /api"';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('message://^GET /api$//');
  });

  it('unescapes quotes when switching a quoted value to matches regex', () => {
    const query = 'message:"say \\"hi\\""';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('message://^say "hi"$//');
  });

  it('escapes an inner slash pair when switching to matches regex', () => {
    const query = 'message:"a// b"';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('message://^a\\/\\/ b$//');
  });

  it('restores an escaped slash pair when switching away from matches regex', () => {
    const query = 'message://a\\/\\/ b//';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.DEFAULT)
    ).toBe('message:"*a// b*"');
  });

  it('quotes a character class pattern when switching away from matches regex', () => {
    const query = 'message://[0-9]//';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.DEFAULT)
    ).toBe('message:"[0-9]"');
  });

  it('leaves a pattern ending in a backslash unquoted when switching away from matches regex', () => {
    const query = 'message://a\\//';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.DEFAULT)
    ).toBe('message:a\\');
  });

  it('negates the filter when switching to does not match regex', () => {
    const query = 'message:foo';

    expect(
      modifyFilterOperatorQuery(
        query,
        getRegexFilterToken(query),
        TermOperator.DOES_NOT_MATCH
      )
    ).toBe('!message://^foo$//');
  });

  it('quotes a pattern with spaces when switching away from matches regex', () => {
    const query = 'message://GET /api "v2"//';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.DEFAULT)
    ).toBe('message:"*GET /api \\"v2\\"*"');
  });

  it('escapes regex metacharacters when switching contains to matches regex', () => {
    const query = `message:${WildcardOperators.CONTAINS}"abc.123(hello)"`;

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('message://abc\\.123\\(hello\\)//');
  });

  it('keeps the raw value when switching a value with an escaped backslash to matches regex', () => {
    const query = `message:${WildcardOperators.CONTAINS}a\\\\b`;

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('message://a\\\\b//');
  });

  it('keeps the negation when switching does not contain to does not match regex', () => {
    const query = `!message:${WildcardOperators.CONTAINS}a.b`;

    expect(
      modifyFilterOperatorQuery(
        query,
        getRegexFilterToken(query),
        TermOperator.DOES_NOT_MATCH
      )
    ).toBe('!message://a\\.b//');
  });

  it('strips the anchor when switching an anchored pattern to starts with', () => {
    const query = 'message://^abc//';

    expect(
      modifyFilterOperatorQuery(
        query,
        getRegexFilterToken(query),
        TermOperator.STARTS_WITH
      )
    ).toBe(`message:${WildcardOperators.STARTS_WITH}"abc"`);
  });

  it('drops the anchors when switching a converted is value from matches regex to contains', () => {
    const isQuery = 'message:foo';
    const query = modifyFilterOperatorQuery(
      isQuery,
      getRegexFilterToken(isQuery),
      TermOperator.MATCHES
    );

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.CONTAINS)
    ).toBe(`message:${WildcardOperators.CONTAINS}"foo"`);
  });

  it('replaces only the pattern when updating a regex value', () => {
    const query = 'message://^foo$// level:error';

    expect(modifyFilterValue(query, getRegexFilterToken(query), '^a[**] b$')).toBe(
      'message://^a[**] b$// level:error'
    );
  });

  it('wraps the value in slashes when the value update switches to matches regex', () => {
    const query = 'message:foo';

    expect(
      modifyFilterValue(query, getRegexFilterToken(query), 'a.*b', TermOperator.MATCHES)
    ).toBe('message://a.*b//');
  });

  it('escapes an inner slash pair when the value update switches to matches regex', () => {
    const query = 'message:foo';

    expect(
      modifyFilterValue(query, getRegexFilterToken(query), 'a// b', TermOperator.MATCHES)
    ).toBe('message://a\\/\\/ b//');
  });

  it('wraps the value in slashes when an array membership filter switches to matches regex', () => {
    const query = 'csv_headers[*]:foo';

    expect(
      modifyFilterOperatorQuery(query, getRegexFilterToken(query), TermOperator.MATCHES)
    ).toBe('csv_headers[*]://^foo$//');
  });
});

describe('syntax-bearing filter keys', () => {
  it('preserves an aggregate key when updating its value', () => {
    const query = 'count():>100';

    expect(modifyFilterValue(query, getFirstFilterToken(query), '200')).toBe(
      'count():>200'
    );
  });

  it('preserves an aggregate key and arguments when updating its operator', () => {
    const query = 'count_if(imaginary_field,equals,fictional_value):>100';

    expect(
      modifyFilterOperatorQuery(query, getFirstFilterToken(query), TermOperator.LESS_THAN)
    ).toBe('count_if(imaginary_field,equals,fictional_value):<100');
  });

  it('preserves untyped explicit tag syntax when updating a value', () => {
    const query = 'tags[imaginary_tag]:fictional_value';

    expect(
      modifyFilterValue(query, getFirstFilterToken(query), 'alternate_fictional_value')
    ).toBe('tags[imaginary_tag]:alternate_fictional_value');
  });

  it('preserves untyped explicit tag syntax when toggling a multi-select value', () => {
    const query = 'tags[imaginary_tag]:fictional_value';
    const state = {
      query,
      committedQuery: query,
      committedQueryFromInitialQuery: false,
      focusOverride: null,
      clearAskSeerFeedback: false,
    };

    expect(
      multiSelectTokenValue(state, {
        type: 'TOGGLE_FILTER_VALUE',
        token: getFirstFilterToken(query),
        value: 'alternate_fictional_value',
      }).query
    ).toBe('tags[imaginary_tag]:[fictional_value,alternate_fictional_value]');
  });
});

describe('useQueryBuilderState', () => {
  function useTestQueryBuilderState() {
    return useQueryBuilderState({
      disabled: false,
      displayAskSeerFeedback: false,
      getFieldDefinition: () => null,
      initialQuery: 'a',
      parseQuery: query => parseQueryBuilderValue(query, () => null),
      searchSource: 'test',
      setDisplayAskSeerFeedback: jest.fn(),
    });
  }

  it('marks the committed query as from initialQuery when initialQuery commits it', () => {
    const {result} = renderHookWithProviders(useTestQueryBuilderState);

    act(() => {
      result.current.dispatch({type: 'UPDATE_QUERY', query: 'b', fromInitialQuery: true});
    });

    expect(result.current.state.committedQuery).toBe('b');
    expect(result.current.state.committedQueryFromInitialQuery).toBe(true);
  });

  it('does not mark the committed query as from initialQuery when the user commits an earlier synced query', () => {
    const {result} = renderHookWithProviders(useTestQueryBuilderState);

    act(() => {
      result.current.dispatch({type: 'UPDATE_QUERY', query: 'b', fromInitialQuery: true});
      result.current.dispatch({type: 'UPDATE_QUERY', query: 'c', fromInitialQuery: true});
      result.current.dispatch({type: 'UPDATE_QUERY', query: 'b'});
    });

    expect(result.current.state.committedQuery).toBe('b');
    expect(result.current.state.committedQueryFromInitialQuery).toBe(false);
  });
});

describe('replacing tokens with text', () => {
  const parseQuery = (query: string) => parseQueryBuilderValue(query, () => null);

  function setup(initialQuery: string) {
    const parsedQuery = parseQuery(initialQuery) ?? [];
    const token = parsedQuery.find(
      t => t.type === Token.FILTER && t.text.startsWith('custom_tag_name')
    );
    if (token?.type !== Token.FILTER) {
      throw new Error(`No custom_tag_name filter in query: ${initialQuery}`);
    }
    const {result} = renderHookWithProviders(() =>
      useQueryBuilderState({
        disabled: false,
        displayAskSeerFeedback: false,
        getFieldDefinition: () => null,
        initialQuery,
        parseQuery,
        searchSource: 'test',
        setDisplayAskSeerFeedback: jest.fn(),
      })
    );
    return {parsedQuery, result, token};
  }

  function getParens(parsedQuery: ParseResult, type: Token.L_PAREN | Token.R_PAREN) {
    return parsedQuery.filter(token => token.type === type);
  }

  it.each([
    [
      'browser.name:firefox (custom_tag_name:123) browser.name:chrome',
      'browser.name:firefox browser.name:chrome',
    ],
    ['browser.name:firefox (custom_tag_name:123)', 'browser.name:firefox'],
    ['browser.name:firefox ( ( custom_tag_name:123 ) )', 'browser.name:firefox'],
    ['browser.name:firefox custom_tag_name:123', 'browser.name:firefox'],
    [
      'browser.name:firefox   custom_tag_name:123   browser.name:chrome',
      'browser.name:firefox browser.name:chrome',
    ],
  ])(
    'focuses the free text where the filter was when deleting it from %s',
    (initialQuery, expectedQuery) => {
      const {result, token} = setup(initialQuery);

      act(() => result.current.dispatch({type: 'DELETE_TOKEN', token}));

      expect(result.current.state).toEqual(
        expect.objectContaining({
          query: expectedQuery,
          focusOverride: {itemKey: 'freeText:1'},
        })
      );
    }
  );

  it('focuses the free text after pasted text when it replaces a filter after extra spaces', () => {
    const {result, token} = setup(
      'browser.name:firefox   custom_tag_name:123 browser.name:chrome'
    );

    act(() =>
      result.current.dispatch({
        type: 'REPLACE_TOKENS_WITH_TEXT_ON_PASTE',
        tokens: [token],
        text: 'os.name:linux',
      })
    );

    expect(result.current.state).toEqual(
      expect.objectContaining({
        query: 'browser.name:firefox os.name:linux browser.name:chrome',
        focusOverride: {itemKey: 'freeText:2'},
      })
    );
  });

  it.each([
    [
      'browser.name:firefox (custom_tag_name:123)',
      Token.L_PAREN,
      0,
      'browser.name:firefox custom_tag_name:123',
    ],
    [
      '((browser.name:firefox) custom_tag_name:123)',
      Token.R_PAREN,
      0,
      '( browser.name:firefox custom_tag_name:123)',
    ],
    [
      '((browser.name:firefox) custom_tag_name:123)',
      Token.L_PAREN,
      0,
      '(browser.name:firefox) custom_tag_name:123',
    ],
    [
      'browser.name:firefox (( custom_tag_name:123 ) )',
      Token.R_PAREN,
      1,
      'browser.name:firefox ( custom_tag_name:123 )',
    ],
    [
      'browser.name:firefox) (custom_tag_name:123)',
      Token.R_PAREN,
      0,
      'browser.name:firefox (custom_tag_name:123)',
    ],
    [
      '(browser.name:firefox)) custom_tag_name:123',
      Token.R_PAREN,
      0,
      '(browser.name:firefox ) custom_tag_name:123',
    ],
    [
      '(browser.name:firefox (custom_tag_name:123)',
      Token.L_PAREN,
      1,
      '(browser.name:firefox custom_tag_name:123)',
    ],
  ] as const)(
    'balances the parens of %s when deleting %s #%i',
    (initialQuery, parenType, parenIndex, expectedQuery) => {
      const {parsedQuery, result} = setup(initialQuery);
      const paren = getParens(parsedQuery, parenType)[parenIndex]!;

      act(() => result.current.dispatch({type: 'DELETE_TOKEN', token: paren}));

      expect(result.current.state.query).toBe(expectedQuery);
    }
  );

  it.each([
    ['browser.name:firefox (custom_tag_name:123) browser.name:chrome', 0],
    ['browser.name:firefox ((custom_tag_name:123)) browser.name:chrome', 1],
    ['browser.name:firefox ((custom_tag_name:123)) browser.name:chrome', 0],
  ])(
    'removes the matching parens when deleting a selection from %s through closing paren #%i',
    (initialQuery, parenIndex) => {
      const {parsedQuery, result, token} = setup(initialQuery);
      const closingParen = getParens(parsedQuery, Token.R_PAREN)[parenIndex]!;

      act(() =>
        result.current.dispatch({
          type: 'REPLACE_TOKENS_WITH_TEXT_ON_DELETE',
          tokens: [token, closingParen],
          text: '',
        })
      );

      expect(result.current.state.query).toBe('browser.name:firefox browser.name:chrome');
    }
  );

  it.each([
    {
      selection: 'the closing paren',
      text: 'a',
      expectedQuery: 'browser.name:firefox custom_tag_name:123 a',
    },
    {
      selection: 'the filter and closing paren',
      text: 'os.name:linux)',
      expectedQuery: 'browser.name:firefox ( os.name:linux)',
    },
    {
      selection: 'the filter',
      text: 'os.name:linux',
      expectedQuery: 'browser.name:firefox ( os.name:linux )',
    },
  ] as const)(
    'keeps the parens balanced when replacing $selection with $text',
    ({selection, text, expectedQuery}) => {
      const {parsedQuery, result, token} = setup(
        'browser.name:firefox (custom_tag_name:123)'
      );
      const closingParen = getParens(parsedQuery, Token.R_PAREN)[0]!;
      const tokens = {
        'the closing paren': [closingParen],
        'the filter and closing paren': [token, closingParen],
        'the filter': [token],
      }[selection];

      act(() =>
        result.current.dispatch({type: 'REPLACE_TOKENS_WITH_TEXT_ON_PASTE', tokens, text})
      );

      expect(result.current.state.query).toBe(expectedQuery);
    }
  );

  it.each([
    [')', Token.R_PAREN],
    ['(', Token.L_PAREN],
  ] as const)(
    'removes only the matching parens left unmatched when pasting one %s over two',
    (text, parenType) => {
      const {parsedQuery, result} = setup('browser.name:firefox ((custom_tag_name:123))');

      act(() =>
        result.current.dispatch({
          type: 'REPLACE_TOKENS_WITH_TEXT_ON_PASTE',
          tokens: getParens(parsedQuery, parenType),
          text,
        })
      );

      expect(result.current.state.query).toBe(
        'browser.name:firefox ( custom_tag_name:123 )'
      );
    }
  );

  it('keeps the outer group when pasting one closing paren over a filter and two', () => {
    const {parsedQuery, result, token} = setup(
      'browser.name:firefox (os.name:linux (custom_tag_name:123))'
    );

    act(() =>
      result.current.dispatch({
        type: 'REPLACE_TOKENS_WITH_TEXT_ON_PASTE',
        tokens: [token, getParens(parsedQuery, Token.R_PAREN)[1]!],
        text: ')',
      })
    );

    expect(result.current.state.query).toBe('browser.name:firefox (os.name:linux )');
  });

  it('merges two groups when deleting the parens and operator between them', () => {
    const {parsedQuery, result} = setup(
      '(browser.name:firefox OR browser.name:chrome) AND (custom_tag_name:123 OR custom_tag_name:456)'
    );

    act(() =>
      result.current.dispatch({
        type: 'REPLACE_TOKENS_WITH_TEXT_ON_DELETE',
        tokens: [
          getParens(parsedQuery, Token.R_PAREN)[0]!,
          getParens(parsedQuery, Token.L_PAREN)[1]!,
        ],
        text: '',
      })
    );

    expect(result.current.state.query).toBe(
      '(browser.name:firefox OR browser.name:chrome custom_tag_name:123 OR custom_tag_name:456)'
    );
  });
});
