import {InvalidReason} from 'sentry/components/searchSyntax/parser';
import {FilterType, Token} from 'sentry/components/searchSyntax/tokens';
import {FieldKind} from 'sentry/utils/fields/types';

import {parseQueryBuilderValue} from './utils';

describe('parseQueryBuilderValue', () => {
  it('resolves only the referenced field once per parse, including quoted keys', () => {
    const getFieldDefinition = jest.fn(() => null);
    const filterKeys = {
      'custom:count': {key: 'custom:count', name: 'Count', kind: FieldKind.MEASUREMENT},
      other: {key: 'other', name: 'Other'},
    };

    const parsed = parseQueryBuilderValue(
      '"custom:count":>1 "custom:count":<5',
      getFieldDefinition,
      {filterKeys, disallowUnsupportedFilters: true}
    );

    expect(parsed?.filter(token => token.type === Token.FILTER)).toMatchObject([
      {filter: FilterType.NUMERIC, invalid: null},
      {filter: FilterType.NUMERIC, invalid: null},
    ]);
    expect(getFieldDefinition).toHaveBeenCalledTimes(1);
    expect(getFieldDefinition).toHaveBeenCalledWith('custom:count');
  });

  it('validates aliases without using them as field definitions', () => {
    const parsed = parseQueryBuilderValue('alias:42 unknown:42', () => null, {
      filterKeys: {},
      filterKeyAliases: {
        alias: {key: 'alias', name: 'Alias', kind: FieldKind.MEASUREMENT},
      },
      disallowUnsupportedFilters: true,
    });

    expect(parsed?.filter(token => token.type === Token.FILTER)).toMatchObject([
      {filter: FilterType.TEXT, invalid: null},
      {invalid: {type: InvalidReason.INVALID_KEY}},
    ]);
  });
});
