import {makeSeriesNamesUnique} from './makeSeriesNamesUnique';

describe('makeSeriesNamesUnique', () => {
  it('keeps names that are already unique', () => {
    expect(makeSeriesNamesUnique(['count() : browser : Chrome', 'count()'])).toEqual([
      'count() : browser : Chrome',
      'count()',
    ]);
  });

  it('numbers repeated names after the first', () => {
    expect(makeSeriesNamesUnique(['count()', 'count()', 'p50()', 'count()'])).toEqual([
      'count()',
      'count() (2)',
      'p50()',
      'count() (3)',
    ]);
  });

  it('skips numbered names that another series already uses', () => {
    expect(makeSeriesNamesUnique(['count()', 'count()', 'count() (2)'])).toEqual([
      'count()',
      'count() (3)',
      'count() (2)',
    ]);
  });
});
