import {interpolateLinearly} from './interpolateLinearly';

describe('interpolateLinearly', () => {
  it('returns the y of an endpoint at its x', () => {
    expect(interpolateLinearly([0, 10], [10, 30], 0)).toBe(10);
    expect(interpolateLinearly([0, 10], [10, 30], 10)).toBe(30);
  });

  it('interpolates between the points', () => {
    expect(interpolateLinearly([0, 10], [10, 30], 5)).toBe(20);
    expect(interpolateLinearly([10, 30], [20, 0], 15)).toBe(15);
  });

  it('returns the first y when both points share an x', () => {
    expect(interpolateLinearly([5, 10], [5, 30], 5)).toBe(10);
  });
});
