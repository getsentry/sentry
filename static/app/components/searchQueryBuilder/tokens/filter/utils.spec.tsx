import type {TokenResult} from 'sentry/components/searchSyntax/parser';
import {parseSearch, TermOperator, Token} from 'sentry/components/searchSyntax/parser';
import {FieldKind, FieldValueType, type FieldDefinition} from 'sentry/utils/fields';

import {
  areWildcardOperatorsAllowed,
  escapeTagValueForSearch,
  formatFilterValue,
  getValidOpsForFilter,
  regexPatternToSearchValue,
  searchValueToRegexPattern,
  unescapeAsteriskSearchValue,
  unescapeTagValue,
} from './utils';

function parseFilterToken(query: string): TokenResult<Token.FILTER> {
  const token = parseSearch(query)?.find(
    (result): result is TokenResult<Token.FILTER> => result.type === Token.FILTER
  );

  expect(token).toBeDefined();

  return token!;
}

describe('areWildcardOperatorsAllowed', () => {
  it('returns false when fieldDefinition is null', () => {
    expect(areWildcardOperatorsAllowed(null)).toBe(false);
  });

  it('returns false when allowWildcard is explicitly false', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      allowWildcard: false,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(false);
  });

  it('returns true when allowWildcard is true, even if disallowWildcardOperators is true', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      allowWildcard: true,
      disallowWildcardOperators: true,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(false);
  });

  it('returns false when allowWildcard is undefined and disallowWildcardOperators is true', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      disallowWildcardOperators: true,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(false);
  });

  it('returns true when allowWildcard is undefined and disallowWildcardOperators is false', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      disallowWildcardOperators: false,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(true);
  });

  it('returns true when allowWildcard is undefined and disallowWildcardOperators is undefined', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(true);
  });

  it('returns false when valueType is not string', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.DATE,
    };

    expect(areWildcardOperatorsAllowed(fieldDefinition)).toBe(false);
  });
});

describe('getValidOpsForFilter', () => {
  it('allows wildcard operators for fields with a null valueType', () => {
    const fieldDefinition: FieldDefinition = {kind: FieldKind.FIELD, valueType: null};

    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('message:hello'),
        fieldDefinition,
      })
    ).toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('allows wildcard operators when the field definition is missing', () => {
    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('custom_tag_name:hello'),
        fieldDefinition: null,
      })
    ).toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('does not allow wildcard operators when allowWildcard is false', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      allowWildcard: false,
    };

    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('message:hello'),
        fieldDefinition,
      })
    ).not.toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('does not allow wildcard operators when disallowWildcardOperators is true', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      disallowWildcardOperators: true,
    };

    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('message:hello'),
        fieldDefinition,
      })
    ).not.toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('does not allow wildcard operators for non-string effective value types', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.NUMBER,
    };

    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('timesSeen:10'),
        fieldDefinition,
      })
    ).not.toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('leaves out the operators the field definition disallows', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      disallowedOperators: [TermOperator.NOT_EQUAL],
    };

    const ops = getValidOpsForFilter({
      filterToken: parseFilterToken('message:hello'),
      fieldDefinition,
    });

    expect(ops).not.toContain(TermOperator.NOT_EQUAL);
    expect(ops).toEqual(
      expect.arrayContaining([TermOperator.DEFAULT, TermOperator.DOES_NOT_CONTAIN])
    );
  });
});

describe('getValidOpsForFilter comparison operators first', () => {
  it('lists the comparison operators right after the basic ones', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      allowComparisonOperators: true,
      comparisonOperatorsFirst: true,
    };

    const ops = getValidOpsForFilter({
      filterToken: parseFilterToken('release:1.0'),
      fieldDefinition,
    });

    expect(ops.slice(0, 7)).toEqual([
      TermOperator.DEFAULT,
      TermOperator.NOT_EQUAL,
      TermOperator.GREATER_THAN_EQUAL,
      TermOperator.LESS_THAN_EQUAL,
      TermOperator.GREATER_THAN,
      TermOperator.LESS_THAN,
      TermOperator.EQUAL,
    ]);
    expect(ops).toEqual(expect.arrayContaining([TermOperator.CONTAINS]));
  });

  it('keeps the default order without the flag', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
      allowComparisonOperators: true,
    };

    const ops = getValidOpsForFilter({
      filterToken: parseFilterToken('release:1.0'),
      fieldDefinition,
    });

    expect(ops.slice(0, 3)).toEqual([
      TermOperator.DEFAULT,
      TermOperator.NOT_EQUAL,
      TermOperator.CONTAINS,
    ]);
  });
});

describe('getValidOpsForFilter regex operators', () => {
  it('allows regex operators for string fields only when allowRegexOperators is true', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.STRING,
    };
    const filterToken = parseFilterToken('message:hello');

    const allowed = getValidOpsForFilter({
      filterToken,
      fieldDefinition,
      allowRegexOperators: true,
    });
    const notAllowed = getValidOpsForFilter({filterToken, fieldDefinition});

    expect(allowed).toEqual(
      expect.arrayContaining([TermOperator.MATCHES, TermOperator.DOES_NOT_MATCH])
    );
    expect(notAllowed).not.toEqual(expect.arrayContaining([TermOperator.MATCHES]));
  });

  it('does not allow regex operators for non-string effective value types', () => {
    const fieldDefinition: FieldDefinition = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.NUMBER,
    };

    expect(
      getValidOpsForFilter({
        filterToken: parseFilterToken('timesSeen:10'),
        fieldDefinition,
        allowRegexOperators: true,
      })
    ).not.toEqual(expect.arrayContaining([TermOperator.MATCHES]));
  });
});

describe('escapeTagValueForSearch', () => {
  it('quotes a value that starts with the regex delimiter', () => {
    expect(escapeTagValueForSearch('//a//')).toBe('"//a//"');
  });

  it('escapes unescaped asterisks', () => {
    expect(escapeTagValueForSearch('foo*bar')).toBe('foo\\*bar');
  });

  it('does not double escape escaped asterisks', () => {
    expect(escapeTagValueForSearch('foo\\*bar')).toBe('foo\\*bar');
  });

  it('preserves representable backslashes before escaped asterisks', () => {
    expect(escapeTagValueForSearch('foo\\\\*bar')).toBe('foo\\\\\\*bar');
  });

  it('respects allowArrayValue when disabled by the caller', () => {
    expect(escapeTagValueForSearch('[foo*bar]', {allowArrayValue: false})).toBe(
      '[foo\\*bar]'
    );
  });
});

describe('unescapeTagValue', () => {
  it('only unescapes quotes', () => {
    expect(unescapeTagValue('foo\\*bar')).toBe('foo\\*bar');
  });
});

describe('unescapeAsteriskSearchValue', () => {
  it('unescapes escaped asterisks for display', () => {
    expect(unescapeAsteriskSearchValue('foo\\*bar')).toBe('foo*bar');
  });

  it('preserves representable backslashes before escaped asterisks', () => {
    expect(unescapeAsteriskSearchValue('foo\\\\\\*bar')).toBe('foo\\\\*bar');
  });
});

describe('formatFilterValue', () => {
  it('preserves escaped asterisks for unquoted values', () => {
    expect(
      formatFilterValue({
        token: {
          type: Token.VALUE_TEXT,
          text: '\\*\\*\\*\\*',
          value: '\\*\\*\\*\\*',
          quoted: false,
        } as any,
      })
    ).toBe('\\*\\*\\*\\*');
  });

  it('preserves escaped asterisks for quoted values', () => {
    expect(
      formatFilterValue({
        token: {
          type: Token.VALUE_TEXT,
          text: '"foo\\*bar"',
          value: 'foo\\*bar',
          quoted: true,
        } as any,
      })
    ).toBe('foo\\*bar');
  });

  it('renders an escaped asterisk differently from a wildcard asterisk', () => {
    const escaped = formatFilterValue({
      token: {
        type: Token.VALUE_TEXT,
        text: 'foo\\*bar',
        value: 'foo\\*bar',
        quoted: false,
      } as any,
    });
    const wildcard = formatFilterValue({
      token: {
        type: Token.VALUE_TEXT,
        text: 'foo*bar',
        value: 'foo*bar',
        quoted: false,
      } as any,
    });

    expect(escaped).toBe('foo\\*bar');
    expect(wildcard).toBe('foo*bar');
    expect(escaped).not.toBe(wildcard);
  });

  it('preserves a literal backslash before a wildcard asterisk', () => {
    expect(
      formatFilterValue({
        token: {
          type: Token.VALUE_TEXT,
          text: 'foo\\\\*bar',
          value: 'foo\\\\*bar',
          quoted: false,
        } as any,
      })
    ).toBe('foo\\\\*bar');
  });
});

describe('searchValueToRegexPattern', () => {
  it('escapes regex metacharacters and anchors the pattern for each operator', () => {
    expect([
      searchValueToRegexPattern('abc.123(hello)', TermOperator.CONTAINS),
      searchValueToRegexPattern('abc.', TermOperator.STARTS_WITH),
      searchValueToRegexPattern('.log', TermOperator.ENDS_WITH),
      searchValueToRegexPattern('firefox', TermOperator.DEFAULT),
      searchValueToRegexPattern('a+b?c|d[e]{f}^$', TermOperator.CONTAINS),
    ]).toEqual([
      'abc\\.123\\(hello\\)',
      '^abc\\.',
      '\\.log$',
      '^firefox$',
      'a\\+b\\?c\\|d\\[e\\]\\{f\\}\\^\\$',
    ]);
  });

  it('treats asterisks as literal when the operator is contains', () => {
    expect([
      searchValueToRegexPattern('foo*bar', TermOperator.CONTAINS),
      searchValueToRegexPattern('foo\\*bar', TermOperator.CONTAINS),
    ]).toEqual(['foo\\*bar', 'foo\\*bar']);
  });

  it('turns each run of wildcards into one regex wildcard when the operator is is', () => {
    expect([
      searchValueToRegexPattern('*foo*bar*', TermOperator.DEFAULT),
      searchValueToRegexPattern('foo**bar', TermOperator.DEFAULT),
      searchValueToRegexPattern('foo*', TermOperator.DEFAULT),
      searchValueToRegexPattern('*', TermOperator.DEFAULT),
      searchValueToRegexPattern('**', TermOperator.DEFAULT),
    ]).toEqual(['foo.*bar', '^foo.*bar$', '^foo', '.*', '.*']);
  });

  it('keeps an empty value empty', () => {
    expect([
      searchValueToRegexPattern('', TermOperator.CONTAINS),
      searchValueToRegexPattern('', TermOperator.DEFAULT),
    ]).toEqual(['', '']);
  });

  it('unescapes quotes when the value has escaped quotes', () => {
    expect(searchValueToRegexPattern('say \\"hi\\"', TermOperator.DEFAULT)).toBe(
      '^say "hi"$'
    );
  });

  it('escapes literal backslashes when the backend reads them literally', () => {
    expect([
      searchValueToRegexPattern('foo\\nbar', TermOperator.CONTAINS),
      searchValueToRegexPattern('C:\\Users\\x.txt', TermOperator.CONTAINS),
      searchValueToRegexPattern('a\\*b', TermOperator.DEFAULT),
      searchValueToRegexPattern('C:\\Users', TermOperator.DEFAULT),
    ]).toEqual(['foo\\\\nbar', 'C:\\\\Users\\\\x\\.txt', '^a\\*b$', '^C:\\\\Users$']);
  });

  it('returns null when the backend gives a backslash no single meaning', () => {
    expect([
      searchValueToRegexPattern('a\\\\b', TermOperator.CONTAINS),
      searchValueToRegexPattern('a\\%', TermOperator.STARTS_WITH),
      searchValueToRegexPattern('a\\_', TermOperator.ENDS_WITH),
      searchValueToRegexPattern('a\\', TermOperator.CONTAINS),
      searchValueToRegexPattern('*a\\b*', TermOperator.DEFAULT),
    ]).toEqual([null, null, null, null, null]);
  });

  it('returns null when the operator is not a text operator', () => {
    expect(searchValueToRegexPattern('5', TermOperator.GREATER_THAN)).toBeNull();
  });
});

describe('regexPatternToSearchValue', () => {
  it('converts a converted value back under its own operator', () => {
    const values: Array<[string, TermOperator]> = [
      ['abc.123(hello)', TermOperator.CONTAINS],
      ['abc.', TermOperator.STARTS_WITH],
      ['.log', TermOperator.ENDS_WITH],
      ['firefox', TermOperator.DEFAULT],
      ['foo*bar', TermOperator.CONTAINS],
      ['foo\\nbar', TermOperator.CONTAINS],
      ['*foo*bar*', TermOperator.DEFAULT],
      ['foo*', TermOperator.DEFAULT],
      ['*', TermOperator.DEFAULT],
      ['a\\*b', TermOperator.DEFAULT],
      ['C:\\Users', TermOperator.DEFAULT],
    ];

    const results = values.map(([value, operator]) =>
      regexPatternToSearchValue(searchValueToRegexPattern(value, operator)!, operator)
    );

    expect(results).toEqual([
      'abc.123(hello)',
      'abc.',
      '.log',
      'firefox',
      'foo\\*bar',
      'foo\\nbar',
      '*foo*bar*',
      'foo*',
      '*',
      'a\\*b',
      'C:\\Users',
    ]);
  });

  it('strips anchors when the target operator implies them', () => {
    expect([
      regexPatternToSearchValue('^abc\\.', TermOperator.STARTS_WITH),
      regexPatternToSearchValue('^abcd', TermOperator.STARTS_WITH),
      regexPatternToSearchValue('^firefox$', TermOperator.DEFAULT),
    ]).toEqual(['abc.', 'abcd', 'firefox']);
  });

  it('unescapes metacharacters when the target operator is contains', () => {
    expect([
      regexPatternToSearchValue('a\\.b', TermOperator.CONTAINS),
      regexPatternToSearchValue('a', TermOperator.CONTAINS),
    ]).toEqual(['a.b', 'a']);
  });

  it('adds wildcards for missing anchors when the target operator is is', () => {
    expect([
      regexPatternToSearchValue('a', TermOperator.DEFAULT),
      regexPatternToSearchValue('^a.*b', TermOperator.DEFAULT),
      regexPatternToSearchValue('.*', TermOperator.DEFAULT),
    ]).toEqual(['*a*', 'a*b*', '*']);
  });

  it('returns null when the target operator cannot express the pattern', () => {
    expect([
      regexPatternToSearchValue('abc$', TermOperator.STARTS_WITH),
      regexPatternToSearchValue('^abc', TermOperator.ENDS_WITH),
      regexPatternToSearchValue('^firefox$', TermOperator.CONTAINS),
      regexPatternToSearchValue('^abc$', TermOperator.STARTS_WITH),
      regexPatternToSearchValue('a.*b', TermOperator.CONTAINS),
      regexPatternToSearchValue('a.*.*b', TermOperator.DEFAULT),
    ]).toEqual([null, null, null, null, null, null]);
  });

  it('returns null when the pattern uses regex syntax beyond escapes and wildcards', () => {
    expect([
      regexPatternToSearchValue('\\d+', TermOperator.CONTAINS),
      regexPatternToSearchValue('[0-9]', TermOperator.DEFAULT),
      regexPatternToSearchValue('a|b', TermOperator.DEFAULT),
    ]).toEqual([null, null, null]);
  });

  it('returns null when the value would end in a backslash', () => {
    expect(regexPatternToSearchValue('^a b\\\\$', TermOperator.DEFAULT)).toBeNull();
  });
});
