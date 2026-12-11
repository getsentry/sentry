import {omit} from './omit';

describe('omit', () => {
  it('returns a copy without the given keys when they are present', () => {
    const object = {a: 1, b: 2, c: 3};

    const result = omit(object, ['a', 'c']);

    expect(result).toEqual({b: 2});
    expect(object).toEqual({a: 1, b: 2, c: 3});
  });

  it('returns an equal copy when no given keys are present', () => {
    const object: Record<string, number> = {a: 1};

    const result = omit(object, ['b']);

    expect(result).toEqual({a: 1});
    expect(result).not.toBe(object);
  });
});
