import {interpolateLinearly} from './interpolateLinearly';

describe('interpolateLinearly', () => {
  const points = [
    [0, 10],
    [10, 30],
    [20, 0],
  ] as const;

  it('returns the y of a point at its x', () => {
    expect(interpolateLinearly(points, 10)).toBe(30);
  });

  it('interpolates between points', () => {
    expect(interpolateLinearly(points, 5)).toBe(20);
    expect(interpolateLinearly(points, 15)).toBe(15);
  });

  it('clamps to the first and last points', () => {
    expect(interpolateLinearly(points, -5)).toBe(10);
    expect(interpolateLinearly(points, 25)).toBe(0);
  });

  it('returns 0 without points', () => {
    expect(interpolateLinearly([], 5)).toBe(0);
  });
});
