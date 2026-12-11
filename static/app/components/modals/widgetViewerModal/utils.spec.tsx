import {WidgetType} from 'sentry/views/dashboards/types';

import {getTableSearchColumns, getTableSearchConditions} from './utils';

describe('getTableSearchColumns', () => {
  it('keeps string group by columns', () => {
    expect(
      getTableSearchColumns(
        ['company', 'span.description', 'count(span.duration)', 'equation|1 + 1'],
        WidgetType.SPANS
      )
    ).toEqual(['company', 'span.description']);
  });

  it('drops typed number and boolean attributes', () => {
    expect(
      getTableSearchColumns(
        ['tags[pages,number]', 'tags[is_paid,boolean]', 'tags[plan,string]'],
        WidgetType.SPANS
      )
    ).toEqual(['tags[plan,string]']);
  });

  it('drops columns that do not accept wildcards', () => {
    expect(getTableSearchColumns(['project', 'title'], WidgetType.ERRORS)).toEqual([
      'title',
    ]);
  });

  it('does not search issue or release widgets', () => {
    expect(getTableSearchColumns(['title'], WidgetType.ISSUE)).toEqual([]);
    expect(getTableSearchColumns(['release'], WidgetType.RELEASE)).toEqual([]);
  });
});

describe('getTableSearchConditions', () => {
  it('returns nothing for an empty search', () => {
    expect(getTableSearchConditions(['company'], '   ')).toBe('');
    expect(getTableSearchConditions([], 'acme')).toBe('');
  });

  it('matches any column with a contains filter', () => {
    expect(getTableSearchConditions(['company'], ' acme ')).toBe(
      'company:\uF00DContains\uF00Dacme'
    );
    expect(getTableSearchConditions(['company', 'plan'], 'acme')).toBe(
      '(company:\uF00DContains\uF00Dacme OR plan:\uF00DContains\uF00Dacme)'
    );
  });

  it('escapes wildcards, quotes, and spaces in the search text', () => {
    expect(getTableSearchConditions(['company'], 'a*b "c" d')).toBe(
      'company:\uF00DContains\uF00D"a\\*b \\"c\\" d"'
    );
  });

  it('drops a trailing backslash', () => {
    expect(getTableSearchConditions(['company'], 'acme\\')).toBe(
      'company:\uF00DContains\uF00Dacme'
    );
  });
});
