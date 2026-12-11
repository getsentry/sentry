import {upperFirst} from './upperFirst';

describe('upperFirst', () => {
  it('uppercases the first letter of a string', () => {
    expect(upperFirst('hello')).toBe('Hello');
  });

  it('keeps the case of the rest of the string', () => {
    expect(upperFirst('hELLO')).toBe('HELLO');
  });

  it('returns an empty string when provided an empty string', () => {
    expect(upperFirst('')).toBe('');
  });
});
