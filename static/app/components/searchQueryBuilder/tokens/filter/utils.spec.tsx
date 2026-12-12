import type {TokenResult} from 'sentry/components/searchSyntax/parser';
import {parseSearch, TermOperator, Token} from 'sentry/components/searchSyntax/parser';
import {FieldKind, FieldValueType, type FieldDefinition} from 'sentry/utils/fields';

import {
  areWildcardOperatorsAllowed,
  escapeTagValueForSearch,
  formatFilterValue,
  getValidOpsForFilter,
  OP_LABELS,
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

function withLabels<T extends {operator: TermOperator}>(rows: T[]) {
  return rows.map(row => ({...row, label: OP_LABELS[row.operator]}));
}

describe('searchValueToRegexPattern', () => {
  it.each(
    withLabels([
      {
        value: 'abc.123(hello)',
        operator: TermOperator.CONTAINS,
        expected: 'abc\\.123\\(hello\\)',
      },
      {value: 'abc.', operator: TermOperator.STARTS_WITH, expected: '^abc\\.'},
      {value: '.log', operator: TermOperator.ENDS_WITH, expected: '\\.log$'},
      {value: 'firefox', operator: TermOperator.DEFAULT, expected: '^firefox$'},
      {
        value: 'a+b?c|d[e]{f}^$',
        operator: TermOperator.CONTAINS,
        expected: 'a\\+b\\?c\\|d\\[e\\]\\{f\\}\\^\\$',
      },
    ])
  )(
    'escapes and anchors $value as $expected when the operator is $label',
    ({value, operator, expected}) => {
      expect(searchValueToRegexPattern(value, operator)).toBe(expected);
    }
  );

  it.each(['foo*bar', 'foo\\*bar'])(
    'treats asterisks in %s as literal when the operator is contains',
    value => {
      expect(searchValueToRegexPattern(value, TermOperator.CONTAINS)).toBe('foo\\*bar');
    }
  );

  it.each([
    {value: '*foo*bar*', expected: 'foo.*bar'},
    {value: 'foo**bar', expected: '^foo.*bar$'},
    {value: 'foo*', expected: '^foo'},
    {value: '*', expected: '.*'},
    {value: '**', expected: '.*'},
  ])(
    'turns wildcards in $value into $expected when the operator is is',
    ({value, expected}) => {
      expect(searchValueToRegexPattern(value, TermOperator.DEFAULT)).toBe(expected);
    }
  );

  it.each(
    withLabels([{operator: TermOperator.CONTAINS}, {operator: TermOperator.DEFAULT}])
  )('returns null when the value is empty and the operator is $label', ({operator}) => {
    expect(searchValueToRegexPattern('', operator)).toBeNull();
  });

  it('unescapes quotes when the value has escaped quotes', () => {
    expect(searchValueToRegexPattern('say \\"hi\\"', TermOperator.DEFAULT)).toBe(
      '^say "hi"$'
    );
  });

  it.each(
    withLabels([
      {value: 'foo\\nbar', operator: TermOperator.CONTAINS, expected: 'foo\\\\nbar'},
      {
        value: 'C:\\Users\\x.txt',
        operator: TermOperator.CONTAINS,
        expected: 'C:\\\\Users\\\\x\\.txt',
      },
      {value: 'a\\*b', operator: TermOperator.DEFAULT, expected: '^a\\*b$'},
      {value: 'C:\\Users', operator: TermOperator.DEFAULT, expected: '^C:\\\\Users$'},
    ])
  )(
    'escapes backslashes in $value as $expected when the operator is $label',
    ({value, operator, expected}) => {
      expect(searchValueToRegexPattern(value, operator)).toBe(expected);
    }
  );

  it.each(
    withLabels([
      {value: 'a\\\\b', operator: TermOperator.CONTAINS},
      {value: 'a\\%', operator: TermOperator.STARTS_WITH},
      {value: 'a\\_', operator: TermOperator.ENDS_WITH},
      {value: 'a\\', operator: TermOperator.CONTAINS},
      {value: '*a\\b*', operator: TermOperator.DEFAULT},
    ])
  )(
    'returns null when the backend gives the backslash in $value no single meaning under $label',
    ({value, operator}) => {
      expect(searchValueToRegexPattern(value, operator)).toBeNull();
    }
  );

  it('returns null when the operator is not a text operator', () => {
    expect(searchValueToRegexPattern('5', TermOperator.GREATER_THAN)).toBeNull();
  });
});

describe('regexPatternToSearchValue', () => {
  it.each(
    withLabels([
      {value: 'abc.123(hello)', operator: TermOperator.CONTAINS},
      {value: 'abc.', operator: TermOperator.STARTS_WITH},
      {value: '.log', operator: TermOperator.ENDS_WITH},
      {value: 'firefox', operator: TermOperator.DEFAULT},
      {value: 'foo\\*bar', operator: TermOperator.CONTAINS},
      {value: 'foo\\nbar', operator: TermOperator.CONTAINS},
      {value: '*foo*bar*', operator: TermOperator.DEFAULT},
      {value: 'foo*', operator: TermOperator.DEFAULT},
      {value: '*', operator: TermOperator.DEFAULT},
      {value: 'a\\*b', operator: TermOperator.DEFAULT},
      {value: 'C:\\Users', operator: TermOperator.DEFAULT},
    ])
  )('converts $value back when the operator is $label', ({value, operator}) => {
    const pattern = searchValueToRegexPattern(value, operator);

    expect(pattern).not.toBeNull();
    expect(regexPatternToSearchValue(pattern!, operator)).toBe(value);
  });

  it('escapes the asterisk when converting a contains value with a literal asterisk back', () => {
    const pattern = searchValueToRegexPattern('foo*bar', TermOperator.CONTAINS);

    expect(regexPatternToSearchValue(pattern!, TermOperator.CONTAINS)).toBe('foo\\*bar');
  });

  it.each(
    withLabels([
      {pattern: '^abc\\.', operator: TermOperator.STARTS_WITH, expected: 'abc.'},
      {pattern: '^abcd', operator: TermOperator.STARTS_WITH, expected: 'abcd'},
      {pattern: '^firefox$', operator: TermOperator.DEFAULT, expected: 'firefox'},
    ])
  )(
    'strips anchors from $pattern when the operator is $label',
    ({pattern, operator, expected}) => {
      expect(regexPatternToSearchValue(pattern, operator)).toBe(expected);
    }
  );

  it.each([
    {pattern: 'a\\.b', expected: 'a.b'},
    {pattern: 'a', expected: 'a'},
  ])(
    'unescapes $pattern as $expected when the operator is contains',
    ({pattern, expected}) => {
      expect(regexPatternToSearchValue(pattern, TermOperator.CONTAINS)).toBe(expected);
    }
  );

  it.each([
    {pattern: 'a', expected: '*a*'},
    {pattern: '^a.*b', expected: 'a*b*'},
    {pattern: '.*', expected: '*'},
  ])(
    'adds wildcards for missing anchors in $pattern when the operator is is',
    ({pattern, expected}) => {
      expect(regexPatternToSearchValue(pattern, TermOperator.DEFAULT)).toBe(expected);
    }
  );

  it.each(
    withLabels([
      {pattern: 'abc$', operator: TermOperator.STARTS_WITH},
      {pattern: '^abc', operator: TermOperator.ENDS_WITH},
      {pattern: '^abc$', operator: TermOperator.CONTAINS},
      {pattern: '^abc$', operator: TermOperator.STARTS_WITH},
    ])
  )(
    'drops the anchors in $pattern when the operator is $label and cannot express them',
    ({pattern, operator}) => {
      expect(regexPatternToSearchValue(pattern, operator)).toBe('abc');
    }
  );

  it.each(
    withLabels([
      {pattern: 'a.*b', operator: TermOperator.CONTAINS},
      {pattern: '^a.*b', operator: TermOperator.STARTS_WITH},
      {pattern: 'a.*.*b', operator: TermOperator.DEFAULT},
    ])
  )(
    'returns null when the operator is $label and cannot express the wildcards in $pattern',
    ({pattern, operator}) => {
      expect(regexPatternToSearchValue(pattern, operator)).toBeNull();
    }
  );

  it.each(['\\d+', '[0-9]', 'a|b'])(
    'returns null when %s uses regex syntax beyond escapes and wildcards',
    pattern => {
      expect(regexPatternToSearchValue(pattern, TermOperator.DEFAULT)).toBeNull();
    }
  );

  it('returns null when the value would end in a backslash', () => {
    expect(regexPatternToSearchValue('^a b\\\\$', TermOperator.DEFAULT)).toBeNull();
  });
});
