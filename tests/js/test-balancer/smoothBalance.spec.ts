import {smoothBalance} from './smoothBalance.ts';

describe('smoothBalance', () => {
  it('averages durations with the previous balance file', () => {
    expect(smoothBalance({'/a.spec.tsx': 1000}, {'/a.spec.tsx': 3000})).toEqual({
      '/a.spec.tsx': 2000,
    });
  });

  it('keeps the new duration for files without a previous duration', () => {
    expect(smoothBalance({'/new.spec.tsx': 1200}, {})).toEqual({'/new.spec.tsx': 1200});
  });

  it('drops files that were not timed in this run', () => {
    expect(
      smoothBalance(
        {'/a.spec.tsx': 1000},
        {'/a.spec.tsx': 1000, '/deleted.spec.tsx': 500}
      )
    ).toEqual({'/a.spec.tsx': 1000});
  });
});
