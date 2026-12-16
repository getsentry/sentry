import {pick} from './pick';

describe('pick', () => {
  it('returns only the given keys when they are present', () => {
    const object = {a: 1, b: 2, c: 3};

    const result = pick(object, ['a', 'c']);

    expect(result).toEqual({a: 1, c: 3});
  });

  it('leaves out given keys when they are absent', () => {
    const object: Record<string, number | undefined> = {a: 1, b: undefined};

    const result = pick(object, ['a', 'b', 'c']);

    expect(result).toEqual({a: 1, b: undefined});
    expect('c' in result).toBe(false);
  });
});
