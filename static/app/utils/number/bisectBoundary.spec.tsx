import {bisectBoundary} from './bisectBoundary';

describe('bisectBoundary', () => {
  it('finds the boundary from the low side', () => {
    const boundary = bisectBoundary(0, 10, value => value <= 3, 'low');

    expect(boundary).toBeCloseTo(3, 6);
    expect(boundary).toBeLessThanOrEqual(3);
  });

  it('finds the boundary from the high side', () => {
    const boundary = bisectBoundary(0, 10, value => value >= 3, 'high');

    expect(boundary).toBeCloseTo(3, 6);
    expect(boundary).toBeGreaterThanOrEqual(3);
  });
});
