import {loadFixtures} from 'sentry-test/loadFixtures';

import type {ParseResult, SearchConfig, TokenResult} from './parser';
import {
  BooleanOperator,
  FilterType,
  InvalidReason,
  parseSearch,
  TermOperator,
  Token,
  WildcardOperators,
} from './parser';
import {getKeyLabel, getKeyName, stringifyToken} from './utils';

type TestCase = {
  /**
   * Additional parser configuration
   */
  additionalConfig: Parameters<typeof parseSearch>[1];
  /**
   * The search query string under parsing test
   */
  query: string;
  /**
   * The expected result for the query
   */
  result: ParseResult;
  /**
   * This is set when the query is expected to completely fail to parse.
   */
  raisesError?: boolean;
};

type TreeTransformerOpts = {
  /**
   * The function used to transform each node
   */
  transform: (token: TokenResult<Token>) => any;
  /**
   * The tree to transform
   */
  tree: Array<TokenResult<Token>>;
};

/**
 * Utility function to visit every Token node within an AST tree and apply
 * a transform to those nodes.
 */
function treeTransformer({tree, transform}: TreeTransformerOpts) {
  const nodeVisitor = (token: TokenResult<Token> | null): any => {
    if (token === null) {
      return null;
    }

    switch (token.type) {
      case Token.FILTER:
        return transform({
          ...token,
          key: nodeVisitor(token.key),
          value: nodeVisitor(token.value),
        });
      case Token.KEY_EXPLICIT_TAG:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.KEY_AGGREGATE:
        return transform({
          ...token,
          name: nodeVisitor(token.name),
          args: token.args ? nodeVisitor(token.args) : token.args,
          argsSpaceBefore: nodeVisitor(token.argsSpaceBefore),
          argsSpaceAfter: nodeVisitor(token.argsSpaceAfter),
        });
      case Token.KEY_EXPLICIT_BOOLEAN_TAG:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.KEY_EXPLICIT_NUMBER_TAG:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.KEY_EXPLICIT_STRING_TAG:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.KEY_EXPLICIT_ARRAY_TAG:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.KEY_ARRAY_INCLUDES:
        return transform({...token, key: nodeVisitor(token.key)});
      case Token.LOGIC_GROUP:
        return transform({...token, inner: token.inner.map(nodeVisitor)});
      case Token.KEY_AGGREGATE_ARGS:
        return transform({
          ...token,
          args: token.args.map(v => ({...v, value: nodeVisitor(v.value)})),
        });
      case Token.VALUE_NUMBER_LIST:
      case Token.VALUE_TEXT_LIST:
        return transform({
          ...token,
          items: token.items.map(v => ({...v, value: nodeVisitor(v.value)})),
        });

      default:
        return transform(token);
    }
  };

  return tree.map(nodeVisitor);
}

/**
 * Normalize results to match the json test cases
 */
const normalizeResult = (tokens: Array<TokenResult<Token>>) =>
  treeTransformer({
    tree: tokens,
    transform: token => {
      // XXX: This attempts to keep the test data simple, only including keys
      // that are really needed to validate functionality.

      const normalized = {...token} as Record<string, unknown>;

      delete normalized.location;
      delete normalized.text;
      delete normalized.config;

      // token warnings only exist in the FE atm
      delete normalized.warning;

      if (token.type === Token.FILTER && token.invalid === null) {
        delete normalized.invalid;
      }

      if (
        token.type === Token.VALUE_ISO_8601_DATE ||
        token.type === Token.VALUE_RELATIVE_DATE
      ) {
        if (token.parsed?.value instanceof Date) {
          normalized.parsed = {...token.parsed, value: token.parsed.value.toISOString()};
        }
      }

      return normalized;
    },
  });

describe('searchSyntax/parser', () => {
  const testData = loadFixtures('search-syntax') as unknown as Record<string, TestCase[]>;

  const registerTestCase = (
    testCase: TestCase,
    additionalConfig: Partial<SearchConfig> = {}
  ) =>
    it(`handles ${testCase.query}`, () => {
      const result = parseSearch(testCase.query, {
        ...testCase.additionalConfig,
        ...additionalConfig,
      });
      // Handle errors
      if (testCase.raisesError) {
        expect(result).toBeNull();
        return;
      }

      if (result === null) {
        throw new Error('Parsed result as null without raiseError true');
      }

      expect(normalizeResult(result)).toEqual(testCase.result);
    });

  Object.entries(testData).map(([name, cases]) =>
    // https://github.com/jest-community/eslint-plugin-jest/issues/1940
    // eslint-disable-next-line jest/valid-title
    describe(name, () => {
      cases.map(c => registerTestCase(c, {parse: true}));
    })
  );

  it('handles no-argument aggregate filters after free text', () => {
    const result = parseSearch('TypeError count():>10');

    if (result === null) {
      throw new Error('Parsed result as null');
    }

    expect(result.map(token => token.type)).toEqual([
      Token.SPACES,
      Token.FREE_TEXT,
      Token.SPACES,
      Token.FILTER,
      Token.SPACES,
    ]);

    expect(result[1]).toMatchObject({type: Token.FREE_TEXT, value: 'TypeError '});

    const filter = result[3] as TokenResult<Token.FILTER>;
    expect(filter).toMatchObject({
      type: Token.FILTER,
      filter: 'aggregateNumeric',
      operator: '>',
      key: {
        type: Token.KEY_AGGREGATE,
        name: {type: Token.KEY_SIMPLE, value: 'count'},
        args: null,
      },
      value: {type: Token.VALUE_NUMBER, value: '10'},
    });
  });

  it('parses aggregate size filters only when an argument is a size key', () => {
    const filterOf = (query: string, config?: Partial<SearchConfig>) =>
      parseSearch(query, config)?.find(
        (token): token is TokenResult<Token.FILTER> => token.type === Token.FILTER
      );
    const sizeConfig = {sizeKeys: new Set(['span.size'])};

    expect(filterOf('avg(span.size):>1kb', sizeConfig)?.filter).toBe(
      FilterType.AGGREGATE_SIZE
    );
    // Like a duration value on a non-duration aggregate, a size value on a
    // non-size aggregate is not a typed filter.
    expect(filterOf('avg(span.duration):>1kb', sizeConfig)).toBeUndefined();
    expect(filterOf('avg(span.size):>1kb')).toBeUndefined();
  });

  it('returns the matched text for keys, values, and aggregate params', () => {
    const result = parseSearch(
      'tags[foo:bar]:baz browser.name-1:"Fire \\"fox\\"" device.family: count_if(user.email,equals,"I, got \\"quotes\\""):>100 firstSeen:+7d'
    );

    const filters = result!.filter(
      (token): token is TokenResult<Token.FILTER> => token.type === Token.FILTER
    );
    expect(filters).toHaveLength(5);

    expect(filters[0]).toMatchObject({
      key: {
        type: Token.KEY_EXPLICIT_TAG,
        key: {type: Token.KEY_SIMPLE, value: 'foo:bar', quoted: false},
      },
      value: {type: Token.VALUE_TEXT, value: 'baz', quoted: false},
    });
    expect(filters[1]).toMatchObject({
      key: {type: Token.KEY_SIMPLE, value: 'browser.name-1', quoted: false},
      value: {type: Token.VALUE_TEXT, value: 'Fire \\"fox\\"', quoted: true},
    });
    expect(filters[2]).toMatchObject({
      key: {type: Token.KEY_SIMPLE, value: 'device.family'},
      value: {type: Token.VALUE_TEXT, value: '', quoted: false},
    });
    expect(filters[3]).toMatchObject({
      key: {
        type: Token.KEY_AGGREGATE,
        name: {type: Token.KEY_SIMPLE, value: 'count_if'},
        args: {
          args: [
            {
              value: {
                type: Token.KEY_AGGREGATE_PARAMS,
                value: 'user.email',
                quoted: false,
              },
            },
            {value: {type: Token.KEY_AGGREGATE_PARAMS, value: 'equals', quoted: false}},
            {
              value: {
                type: Token.KEY_AGGREGATE_PARAMS,
                value: '"I, got \\"quotes\\""',
                quoted: true,
              },
            },
          ],
        },
      },
    });
    expect(filters[4]).toMatchObject({
      key: {type: Token.KEY_SIMPLE, value: 'firstSeen'},
      value: {type: Token.VALUE_RELATIVE_DATE, value: '7', sign: '+', unit: 'd'},
    });
  });

  it.each([
    '',
    'span.op:db',
    'x:1 AND (y:2 OR z:3)',
    'span.description:"hello world"',
    'gen_ai.tool.name:["search docs",calculator]',
    'span.description:"say \\"hello\\""',
    'span.description:"a `b` c"',
  ])('parses backtick-delimited `_if` filter argument %s', predicate => {
    const result = parseSearch(`count_if(\`${predicate}\`,span.duration):>0`);

    expect(result).toHaveLength(3);
    expect(result![1]).toMatchObject({
      type: Token.FILTER,
      filter: FilterType.AGGREGATE_NUMERIC,
      key: {
        type: Token.KEY_AGGREGATE,
        name: {value: 'count_if'},
        args: {
          args: [
            {value: {type: Token.KEY_AGGREGATE_PARAMS, value: `\`${predicate}\``}},
            {value: {type: Token.KEY_AGGREGATE_PARAMS, value: 'span.duration'}},
          ],
        },
      },
    });
  });

  it.each(['', ' '])('marks an empty `_if` filter argument %p invalid', predicate => {
    const result = parseSearch(`count_if(\`${predicate}\`,span.duration):>0`);

    expect(result![1]).toMatchObject({
      type: Token.FILTER,
      invalid: {type: InvalidReason.EMPTY_PARAMETER_NOT_ALLOWED},
    });
  });

  it('returns token warnings', () => {
    const result = parseSearch('foo:bar bar:baz tags[foo]:bar tags[bar]:baz', {
      getFilterTokenWarning: key => (key === 'foo' ? 'foo warning' : null),
    });

    // check with error to satisfy type checker
    if (result === null) {
      throw new Error('Parsed result as null');
    }
    expect(result).toHaveLength(9);

    const foo = result[1] as TokenResult<Token.FILTER>;
    const bar = result[3] as TokenResult<Token.FILTER>;
    const fooTag = result[5] as TokenResult<Token.FILTER>;
    const barTag = result[7] as TokenResult<Token.FILTER>;

    expect(foo.warning).toBe('foo warning');
    expect(bar.warning).toBeNull();
    expect(fooTag.warning).toBe('foo warning');
    expect(barTag.warning).toBeNull();
  });

  it('applies disallowFreeText', () => {
    const result = parseSearch('foo:bar test', {
      disallowFreeText: true,
      invalidMessages: {[InvalidReason.FREE_TEXT_NOT_ALLOWED]: 'Custom message'},
    });

    // check with error to satisfy type checker
    if (result === null) {
      throw new Error('Parsed result as null');
    }
    expect(result).toHaveLength(5);

    const foo = result[1] as TokenResult<Token.FILTER>;
    const test = result[3] as TokenResult<Token.FREE_TEXT>;

    expect(foo.invalid).toBeNull();
    expect(test.invalid).toEqual({
      type: InvalidReason.FREE_TEXT_NOT_ALLOWED,
      reason: 'Custom message',
    });
  });

  it('applies disallowLogicalOperators (OR)', () => {
    const result = parseSearch('foo:bar OR AND', {
      disallowedLogicalOperators: new Set([BooleanOperator.OR]),
      invalidMessages: {[InvalidReason.LOGICAL_OR_NOT_ALLOWED]: 'Custom message'},
    });

    // check with error to satisfy type checker
    if (result === null) {
      throw new Error('Parsed result as null');
    }
    expect(result).toHaveLength(7);

    const foo = result[1] as TokenResult<Token.FILTER>;
    const or = result[3] as TokenResult<Token.LOGIC_BOOLEAN>;
    const and = result[5] as TokenResult<Token.LOGIC_BOOLEAN>;

    expect(foo.invalid).toBeNull();
    expect(or.invalid).toEqual({
      type: InvalidReason.LOGICAL_OR_NOT_ALLOWED,
      reason: 'Custom message',
    });
    expect(and.invalid).toBeNull();
  });

  it('applies disallowLogicalOperators (AND)', () => {
    const result = parseSearch('foo:bar OR AND', {
      disallowedLogicalOperators: new Set([BooleanOperator.AND]),
      invalidMessages: {[InvalidReason.LOGICAL_AND_NOT_ALLOWED]: 'Custom message'},
    });

    // check with error to satisfy type checker
    if (result === null) {
      throw new Error('Parsed result as null');
    }
    expect(result).toHaveLength(7);

    const foo = result[1] as TokenResult<Token.FILTER>;
    const or = result[3] as TokenResult<Token.LOGIC_BOOLEAN>;
    const and = result[5] as TokenResult<Token.LOGIC_BOOLEAN>;

    expect(foo.invalid).toBeNull();
    expect(or.invalid).toBeNull();
    expect(and.invalid).toEqual({
      type: InvalidReason.LOGICAL_AND_NOT_ALLOWED,
      reason: 'Custom message',
    });
  });

  it('applies disallowNegation', () => {
    const result = parseSearch('!foo:bar', {
      disallowNegation: true,
      invalidMessages: {[InvalidReason.NEGATION_NOT_ALLOWED]: 'Custom message'},
    });

    // check with error to satisfy type checker
    if (result === null) {
      throw new Error('Parsed result as null');
    }
    expect(result).toHaveLength(3);

    const foo = result[1] as TokenResult<Token.FILTER>;

    expect(foo.negated).toBe(true);
    expect(foo.invalid).toEqual({
      type: InvalidReason.NEGATION_NOT_ALLOWED,
      reason: 'Custom message',
    });
  });

  describe('flattenParenGroups', () => {
    it('tokenizes mismatched parens with flattenParenGroups=true', () => {
      const result = parseSearch('foo(', {flattenParenGroups: true});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      // foo( is parsed as free text a single paren
      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.FREE_TEXT}),
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.L_PAREN, value: '('}),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });

    it('tokenizes matching parens with flattenParenGroups=true', () => {
      const result = parseSearch('(foo)', {flattenParenGroups: true});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      // (foo) is parsed as free text and two parens
      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.L_PAREN, value: '('}),
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.FREE_TEXT}),
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.R_PAREN, value: ')'}),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });

    it('tokenizes mismatched left paren with flattenParenGroups=false', () => {
      const result = parseSearch('foo(', {flattenParenGroups: false});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      // foo( is parsed as free text and a paren
      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.FREE_TEXT}),
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.L_PAREN, value: '('}),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });

    it('tokenizes mismatched right paren with flattenParenGroups=false', () => {
      const result = parseSearch('foo)', {flattenParenGroups: false});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      // foo( is parsed as free text and a paren
      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.FREE_TEXT}),
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.R_PAREN, value: ')'}),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });

    it('parses matching parens as logic group with flattenParenGroups=false', () => {
      const result = parseSearch('(foo)', {flattenParenGroups: false});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      // (foo) is parsed as a logic group
      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({type: Token.LOGIC_GROUP}),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });

    it('tokenizes empty matched parens and flattenParenGroups=false', () => {
      const result = parseSearch('()', {flattenParenGroups: false});

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      expect(result).toEqual([
        expect.objectContaining({type: Token.SPACES}),
        expect.objectContaining({
          type: Token.LOGIC_GROUP,
          inner: [expect.objectContaining({type: Token.SPACES})],
        }),
        expect.objectContaining({type: Token.SPACES}),
      ]);
    });
  });

  describe('array membership filters', () => {
    it('parses an explicit array typed tag with the [*] membership operator', () => {
      const result = parseSearch('tags[csv_headers[*],array]:foo');

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      const filter = result.find(token => token.type === Token.FILTER);
      if (filter?.type !== Token.FILTER) {
        throw new Error('Expected a filter token');
      }

      expect(filter).toEqual(
        expect.objectContaining({
          type: Token.FILTER,
          filter: FilterType.ARRAY_INCLUDES,
          negated: false,
          operator: TermOperator.DEFAULT,
          key: expect.objectContaining({
            type: Token.KEY_ARRAY_INCLUDES,
            index: '*',
            key: expect.objectContaining({
              type: Token.KEY_EXPLICIT_ARRAY_TAG,
              text: 'tags[csv_headers,array]',
              key: expect.objectContaining({
                type: Token.KEY_SIMPLE,
                value: 'csv_headers',
              }),
            }),
          }),
          value: expect.objectContaining({type: Token.VALUE_TEXT, value: 'foo'}),
        })
      );

      // Identity keeps the backend tag form (so the query stays annotated); the
      // label prettifies to the root name; the query text carries the `[*]`.
      expect(getKeyName(filter.key)).toBe('tags[csv_headers,array]');
      expect(getKeyLabel(filter.key)).toBe('csv_headers');
      expect(stringifyToken(filter.key)).toBe('tags[csv_headers[*],array]');
      // The whole filter round-trips without an operator sentinel.
      expect(stringifyToken(filter)).toBe('tags[csv_headers[*],array]:foo');
    });

    it('does not treat the tags[...,array] form without [*] as membership', () => {
      // `[*]` is the required membership operator; without it the key is not an
      // array-includes filter (it falls through to an ordinary text filter).
      const result = parseSearch('tags[csv_headers,array]:foo');

      const filter = result?.find(token => token.type === Token.FILTER);

      expect(filter?.filter).not.toBe(FilterType.ARRAY_INCLUDES);
    });

    it('parses a plain attribute key with the [*] membership suffix', () => {
      const result = parseSearch('csv_headers[*]:foo');

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      const filter = result.find(token => token.type === Token.FILTER);
      if (filter?.type !== Token.FILTER) {
        throw new Error('Expected a filter token');
      }

      expect(filter).toEqual(
        expect.objectContaining({
          type: Token.FILTER,
          filter: FilterType.ARRAY_INCLUDES,
          operator: TermOperator.DEFAULT,
          key: expect.objectContaining({
            type: Token.KEY_ARRAY_INCLUDES,
            index: '*',
            key: expect.objectContaining({type: Token.KEY_SIMPLE, value: 'csv_headers'}),
          }),
          value: expect.objectContaining({type: Token.VALUE_TEXT, value: 'foo'}),
        })
      );

      expect(getKeyName(filter.key)).toBe('csv_headers');
      expect(getKeyLabel(filter.key)).toBe('csv_headers');
      expect(stringifyToken(filter.key)).toBe('csv_headers[*]');
      expect(stringifyToken(filter)).toBe('csv_headers[*]:foo');
    });

    it('marks a negated membership filter as does-not-include', () => {
      const result = parseSearch('!csv_headers[*]:foo');

      if (result === null) {
        throw new Error('Parsed result as null');
      }

      const filter = result.find(token => token.type === Token.FILTER);
      if (filter?.type !== Token.FILTER) {
        throw new Error('Expected a filter token');
      }

      expect(filter).toEqual(
        expect.objectContaining({
          type: Token.FILTER,
          filter: FilterType.ARRAY_INCLUDES,
          negated: true,
          operator: TermOperator.DEFAULT,
        })
      );

      // Negation round-trips as `!…[*]`, not a DoesNotInclude sentinel.
      expect(stringifyToken(filter)).toBe('!csv_headers[*]:foo');
    });
  });

  const parseFilter = (query: string, config: Partial<SearchConfig>) => {
    const filter = parseSearch(query, config)?.find(token => token.type === Token.FILTER);
    if (filter?.type !== Token.FILTER) {
      throw new Error('Expected a filter token');
    }
    return filter;
  };

  describe('regex filters', () => {
    const parseRegexFilter = (query: string, config: Partial<SearchConfig> = {}) =>
      parseFilter(query, {allowRegex: true, ...config});

    const parseRegexFiltersInParens = (
      count: number,
      config: Partial<SearchConfig> = {}
    ) => {
      const filters = Array.from({length: count}, (_, i) => `message://a${i}//`);
      return parseSearch(`(${filters.join(' ')})`, {
        allowRegex: true,
        flattenParenGroups: true,
        ...config,
      })?.filter(token => token.type === Token.FILTER);
    };

    it('parses a pattern with spaces and parens as a regex filter when allowRegex is set', () => {
      const result = parseSearch('message://GET (api) v2// level:error', {
        allowRegex: true,
      });

      expect(result?.filter(token => token.type === Token.FILTER)).toEqual([
        expect.objectContaining({
          filter: FilterType.TEXT,
          negated: false,
          operator: TermOperator.MATCHES,
          value: expect.objectContaining({
            type: Token.VALUE_TEXT,
            value: 'GET (api) v2',
            location: expect.objectContaining({
              start: expect.objectContaining({offset: 10}),
              end: expect.objectContaining({offset: 22}),
            }),
          }),
        }),
        expect.objectContaining({
          key: expect.objectContaining({value: 'level'}),
          value: expect.objectContaining({value: 'error'}),
        }),
      ]);
    });

    it('stringifies a negated regex filter back to its query', () => {
      const filter = parseRegexFilter('!message://^a.*b//');

      expect(filter).toEqual(
        expect.objectContaining({negated: true, operator: TermOperator.MATCHES})
      );
      expect(stringifyToken(filter)).toBe('!message://^a.*b//');
    });

    it('parses a regex filter on an array membership key', () => {
      const filter = parseRegexFilter('tags[csv_headers[*],array]://^a b//');

      expect(filter).toEqual(
        expect.objectContaining({
          filter: FilterType.ARRAY_INCLUDES,
          operator: TermOperator.MATCHES,
          value: expect.objectContaining({value: '^a b'}),
        })
      );
    });

    it('does not flag asterisks or quotes in a pattern when wildcards are disallowed', () => {
      const filter = parseRegexFilter('message://a*"b//', {disallowWildcard: true});

      expect(filter.invalid).toBeNull();
    });

    it('flags an empty pattern as missing a value', () => {
      const filter = parseRegexFilter('message:////');

      expect(filter.invalid).toEqual(
        expect.objectContaining({type: InvalidReason.FILTER_MUST_HAVE_VALUE})
      );
    });

    it('flags an empty pattern on an array membership key as missing a value', () => {
      const filter = parseRegexFilter('tags[csv_headers[*],array]:////');

      expect(filter.invalid).toEqual(
        expect.objectContaining({type: InvalidReason.FILTER_MUST_HAVE_VALUE})
      );
    });

    it('does not flag a pattern on an array membership key when it has a value', () => {
      const filter = parseRegexFilter('tags[csv_headers[*],array]://^a b//');

      expect(filter.invalid).toBeNull();
    });

    it('appends the reason when validateRegexPattern rejects a pattern', () => {
      const filter = parseRegexFilter('message://(?=a)b//', {
        validateRegexPattern: () => 'invalid or unsupported Perl syntax',
      });

      expect(filter.invalid).toEqual({
        type: InvalidReason.INVALID_REGEX,
        reason: 'Invalid regex (RE2 syntax):\ninvalid or unsupported Perl syntax',
      });
    });

    it('passes the pattern to validateRegexPattern without its delimiters', () => {
      const validateRegexPattern = jest.fn(() => null);
      parseRegexFilter('message://^a.*b//', {validateRegexPattern});

      expect(validateRegexPattern).toHaveBeenCalledWith('^a.*b');
    });

    it('does not flag a pattern that validateRegexPattern accepts', () => {
      const filter = parseRegexFilter('message://^a.*b//', {
        validateRegexPattern: () => null,
      });

      expect(filter.invalid).toBeNull();
    });

    it('does not flag a pattern when no validateRegexPattern is configured', () => {
      const filter = parseRegexFilter('message://(?=a)b//');

      expect(filter.invalid).toBeNull();
    });

    it('does not run validateRegexPattern on an empty pattern', () => {
      const validateRegexPattern = jest.fn(() => 'missing closing )');
      const filter = parseRegexFilter('message:////', {validateRegexPattern});

      expect(filter.invalid).toEqual(
        expect.objectContaining({type: InvalidReason.FILTER_MUST_HAVE_VALUE})
      );
      expect(validateRegexPattern).not.toHaveBeenCalled();
    });

    it('does not run validateRegexPattern on a pattern that is too long', () => {
      const validateRegexPattern = jest.fn(() => 'missing closing )');
      const filter = parseRegexFilter(`message://${'a'.repeat(257)}//`, {
        validateRegexPattern,
      });

      expect(filter.invalid).toEqual(
        expect.objectContaining({type: InvalidReason.REGEX_PATTERN_TOO_LONG})
      );
      expect(validateRegexPattern).not.toHaveBeenCalled();
    });

    it('runs validateRegexPattern once per regex filter inside parens', () => {
      const validateRegexPattern = jest.fn(() => null);

      const filters = parseRegexFiltersInParens(9, {validateRegexPattern});

      expect(filters?.map(filter => filter.invalid)).toEqual(
        Array.from({length: 9}, () => null)
      );
      expect(validateRegexPattern).toHaveBeenCalledTimes(9);
    });

    it('flags a regex filter after the 16th with the filter limit', () => {
      const filters = parseRegexFiltersInParens(17);

      expect(filters?.map(filter => filter.invalid)).toEqual([
        ...Array.from({length: 16}, () => null),
        {
          type: InvalidReason.TOO_MANY_REGEX_FILTERS,
          reason: 'Queries are limited to 16 regex filters.',
        },
      ]);
    });
  });

  it('validates keys when only aliases are configured', () => {
    const config = {
      validateKeys: true,
      supportedTagAliases: {alias: {key: 'original', name: 'original'}},
    };

    expect(parseFilter('alias:foo', config).invalid).toBeNull();
    expect(parseFilter('unknown:foo', config).invalid?.type).toBe(
      InvalidReason.INVALID_KEY
    );
  });

  describe('cross-attribute filters', () => {
    const parseCrossAttributeFilter = (
      query: string,
      config: Partial<SearchConfig> = {}
    ) => parseFilter(query, {allowCrossAttribute: true, ...config});

    it('parses * filters inside parens and next to boolean operators', () => {
      const result = parseSearch('(*:foo OR level:error) AND bar', {
        allowCrossAttribute: true,
      });

      expect(result?.map(token => token.type)).toEqual([
        Token.SPACES,
        Token.LOGIC_GROUP,
        Token.SPACES,
        Token.LOGIC_BOOLEAN,
        Token.SPACES,
        Token.FREE_TEXT,
        Token.SPACES,
      ]);
      expect(result?.[1]).toEqual(
        expect.objectContaining({
          inner: [
            expect.objectContaining({type: Token.SPACES}),
            expect.objectContaining({
              type: Token.FILTER,
              key: expect.objectContaining({value: '*'}),
              value: expect.objectContaining({value: 'foo'}),
            }),
            expect.objectContaining({type: Token.SPACES}),
            expect.objectContaining({type: Token.LOGIC_BOOLEAN, value: 'OR'}),
            expect.objectContaining({type: Token.SPACES}),
            expect.objectContaining({
              type: Token.FILTER,
              key: expect.objectContaining({value: 'level'}),
            }),
            expect.objectContaining({type: Token.SPACES}),
          ],
        })
      );
    });

    it('does not flag the * key when validateKeys is set and supportedTags omits it', () => {
      const filter = parseCrossAttributeFilter('*:foo', {
        validateKeys: true,
        supportedTags: {level: {key: 'level', name: 'level'}},
      });

      expect(filter.invalid).toBeNull();
    });

    it.each([
      '*:foo',
      '!*:foo',
      '*:!=foo',
      '*:>5',
      '!*:>5',
      `*:${WildcardOperators.CONTAINS}foo`,
      `*:${WildcardOperators.CONTAINS}>5`,
      '!*:[foo,*bar*]',
      '*://^foo$//',
    ])('stringifies %s back to its query', query => {
      const filter = parseCrossAttributeFilter(query, {allowRegex: true});

      expect(stringifyToken(filter)).toBe(query);
    });
  });
});
